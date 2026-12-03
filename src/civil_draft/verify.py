"""생성 후 검증: LLM이 쓴 글(초안·수정안·답변)을 코드로 점검한다.

왜 필요한가?
- LLM은 그럴듯하지만 틀린 내용을 쓸 수 있다. 실제로 겪은 예:
  - 없는 조문을 지어냄: '민법 제464조(소비대차)', '민법 제203조'
  - 사용자가 말하지 않은 금액: 원금 3,000만 원에 '약정 수익'을 더해 3,600만 원을 청구
- 프롬프트 규칙만으로는 막을 수 없어서, 만든 뒤에 사실과 근거를 맞춰 보고 사용자에게 알린다.

점검 항목
1. 조문: 법령 DB에 없는 조문 / DB에는 있지만 이번에 찾은 근거 자료에 없던 조문
2. 사실: 금액·날짜·따옴표 인용문이 '사용자가 직접 한 말'에 있는지
   (사건 정리는 LLM이 쓴 것이라 기준으로 삼지 않는다)
"""

import re
from datetime import date, timedelta
from functools import lru_cache

from civil_draft.rag.laws import article_of, law_chunks
from civil_draft.rag.search import SearchResult

# --- 1. 조문 ---------------------------------------------------------------------------------
# 글에 쓰인 이름(띄어쓰기를 뺀 것) → DB에 저장된 법령 이름
LAW_NAMES = {
    "민법": "민법",
    "민사소송법": "민사소송법",
    "소송촉진법": "소송촉진 등에 관한 특례법",
    "소송촉진등에관한특례법": "소송촉진 등에 관한 특례법",
}
CITATION = re.compile(r"(민사소송법|민법|소송촉진\s*등에\s*관한\s*특례법|소송촉진법)\s*제\s*(\d+)\s*조")


@lru_cache(maxsize=1)
def known_articles() -> frozenset[tuple[str, str]]:
    """법령 DB에 들어 있는 조문 (법령명, 조 번호) 목록. 예) ("민법", "379")"""
    return frozenset(a for r in law_chunks() if (a := article_of(r.metadata["section"])))


def cited_articles(text: str) -> list[tuple[str, str]]:
    """글에 인용된 조문을 나온 순서대로(중복 없이) 돌려준다."""
    out = []
    for name, number in CITATION.findall(text):
        article = (LAW_NAMES[re.sub(r"\s+", "", name)], number)
        if article not in out:
            out.append(article)
    return out


def label(article: tuple[str, str]) -> str:
    return f"{article[0]} 제{article[1]}조"


def unverified_citations(text: str) -> list[str]:
    """법령 DB에 없는 조문을 '민법 제464조' 형태로 돌려준다(지어냈을 가능성이 크다)."""
    return [label(a) for a in cited_articles(text) if a not in known_articles()]


def citations_outside_sources(text: str, sources: list[SearchResult]) -> list[str]:
    """DB에는 있지만 이번에 찾은 근거 자료(sources)에 없던 조문. 근거를 보지 않고 인용했다는 뜻이다."""
    in_sources = {a for r in sources if r.metadata.get("doc_type") == "laws" if (a := article_of(r.metadata["section"]))}
    return [label(a) for a in cited_articles(text) if a in known_articles() and a not in in_sources]


# --- 2. 사실: 금액 ------------------------------------------------------------------------------
UNITS = {"억": 10**8, "천만": 10**7, "만": 10**4, "천": 10**3}
# '원' 바로 앞에 붙은 숫자·단위 묶음: "25,000,000원", "2,500만 원", "1억 2,000만 원", "3천만 원"
AMOUNT = re.compile(r"((?:\d[\d,]*\s*(?:억|천만|만|천)?\s*)+)원")
AMOUNT_PART = re.compile(r"(\d[\d,]*)\s*(억|천만|만|천)?")


def amounts(text: str) -> set[int]:
    """글에 나온 금액을 원 단위 정수로 모은다. 표기가 달라도(2,500만 원 = 25,000,000원) 같은 값이 된다."""
    found = set()
    for match in AMOUNT.finditer(text):
        total = sum(int(num.replace(",", "")) * UNITS.get(unit, 1)
                    for num, unit in AMOUNT_PART.findall(match.group(1)) if num.replace(",", ""))
        if total:
            found.add(total)
    return found


# --- 2. 사실: 날짜 ------------------------------------------------------------------------------
DATE_DOT = re.compile(r"(\d{4})\s*\.\s*(\d{1,2})\s*\.\s*(\d{1,2})\s*\.")           # 2025. 1. 10.
DATE_KR = re.compile(r"(?:(\d{4})\s*년\s*)?(\d{1,2})\s*월\s*(\d{1,2})\s*일")          # 2025년 1월 10일 / 1월 10일
DATE_DASH = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})")                               # 2025-01-10


def _make_date(y, m, d) -> date | None:
    try:
        return date(int(y), int(m), int(d))
    except ValueError:  # 2025. 13. 40. 같은 잘못된 날짜
        return None


def dates(text: str) -> set[date]:
    """글에 나온 날짜를 모은다. 연도 없이 '7월 10일'이라고 쓴 날짜는 같은 글에 나온 연도들로 채운다."""
    found = {d for p in (DATE_DOT, DATE_DASH) for m in p.finditer(text) if (d := _make_date(*m.groups()))}
    years = {d.year for d in found} | {int(y) for y, _, _ in DATE_KR.findall(text) if y}
    for y, m, d in DATE_KR.findall(text):
        for year in ([y] if y else years):
            if (day := _make_date(year, m, d)):
                found.add(day)
    return found


def fmt_date(d: date) -> str:
    return f"{d.year}. {d.month}. {d.day}."


# --- 2. 사실: 따옴표 인용문 ----------------------------------------------------------------------
QUOTE = re.compile(r"[\"“”'‘’]([^\"“”'‘’\n]{4,})[\"“”'‘’]")


def _squash(s: str) -> str:
    """띄어쓰기·문장부호를 지운다. "7월 10일까지 꼭 갚겠다"와 "7월10일까지, 꼭 갚겠다"를 같게 본다."""
    return re.sub(r"[\W_]+", "", s)


def quotes(text: str) -> list[str]:
    return [q.strip() for q in QUOTE.findall(text)]


# --- 2. 사실: 종합 ------------------------------------------------------------------------------
def unsupported_facts(text: str, user_text: str) -> dict[str, list[str]]:
    """text(LLM이 쓴 글)에서 user_text(사용자가 직접 한 말)에 없는 금액·날짜·인용문을 찾는다."""
    user_amounts = amounts(user_text)
    allowed_amounts = user_amounts | ({sum(user_amounts)} if len(user_amounts) > 1 else set())
    user_dates = dates(user_text)
    allowed_dates = user_dates | {d + timedelta(days=1) for d in user_dates}  # '다음 날부터'(지연손해금)
    squashed_user = _squash(user_text)
    return {
        "금액": [f"{a:,}원" for a in sorted(amounts(text) - allowed_amounts)],
        "날짜": [fmt_date(d) for d in sorted(dates(text) - allowed_dates)],
        "인용문": [f"\"{q}\"" for q in quotes(text) if _squash(q) not in squashed_user],
    }


# --- 경고 문구 ---------------------------------------------------------------------------------
def problems(text: str, sources: list[SearchResult], user_text: str | None = None) -> list[str]:
    """사용자에게 보여 줄 점검 결과 줄 목록. 문제가 없으면 빈 목록.

    user_text를 주지 않으면(질문 답변 등) 조문만 본다. 답변은 계산 결과(예: 이자 금액)를 말할 수 있어서
    금액·날짜 점검을 하면 잘못된 경고가 많아진다.
    """
    lines = []
    if missing := unverified_citations(text):
        lines.append(f"법령 DB에 없는 조문: {', '.join(missing)} (지어냈을 가능성이 있습니다)")
    if outside := citations_outside_sources(text, sources):
        lines.append(f"근거 자료에 없던 조문: {', '.join(outside)}")
    if user_text is not None:
        for kind, items in unsupported_facts(text, user_text).items():
            if items:
                lines.append(f"말씀하지 않은 {kind}: {', '.join(items)}")
    return lines


def warning_block(lines: list[str]) -> str:
    """대화창에 붙일 ⚠ 경고. 줄마다 '> '로 시작해 화면에서 경고 상자로 보인다."""
    if not lines:
        return ""
    body = "\n".join(f"> - {line}" for line in lines)
    return f"\n\n> ⚠ 확인이 필요한 곳 (국가법령정보센터 원문과 사건 사실을 확인해 주세요)\n{body}"
