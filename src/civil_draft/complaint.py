"""소장 초안 생성: 섹션(당사자 → 청구취지 → 청구원인 → 입증방법)을 하나씩 만들어 하나로 합친다.

왜 한 번에 쓰지 않고 섹션별로 나누나?
- 섹션마다 필요한 참고 자료가 다르다. 청구취지는 서식과 법령(이율), 청구원인은 판례(법리),
  당사자·입증방법은 서식의 형식이 중요하다. 한 번에 검색하면 상위 몇 개가 한쪽으로 쏠린다.
  (실제로 한 번에 검색했을 때 법령은 5위 안에 들지 못했다.)
- 요청이 작을수록 모델이 형식을 정확히 지킨다.
- 나중에 화면(Streamlit)에서 '청구원인만 다시 쓰기'처럼 한 섹션만 고칠 수 있다.

앞 섹션의 결과를 뒤 섹션에 함께 보낸다. 청구원인의 금액·날짜가 청구취지와 어긋나지 않게,
입증방법의 증거가 청구원인에 나온 증거와 맞게 하기 위해서다.
"""

from dataclasses import dataclass

from civil_draft.claims import COMMON_PARTS, ClaimType, pinned_form_part, pinned_laws, with_rules
from civil_draft.llm import chat
from civil_draft.rag.prompt import DRAFT_SYSTEM, build_messages
from civil_draft.rag.query import legal_terms
from civil_draft.rag.search import SearchResult, search


@dataclass
class Section:
    name: str
    task: str  # LLM에게 하는 요청
    # 서식에서 가져올 항목 이름. 여러 서식(대여금, 손해배상 …)의 같은 이름 항목 중 사건과 가장 비슷한 것을 가져온다.
    # 사건 내용으로 그냥 검색하면 긴 사건 설명과 닮은 '청구원인' 항목만 계속 올라오기 때문에 항목 이름으로 고른다.
    form_parts: list[str]
    sources: list[tuple[str, int]]  # 법령·판례: (문서 종류, 개수). 종류별로 따로 검색해 자리를 보장한다.
    query_hint: str = ""  # 법령·판례 검색어에 덧붙일 말
    # 법령·판례 검색어에 사건 내용을 넣을지. 이율 규정처럼 사건 사실과 관계없이 늘 같은 법령을 찾을 때는 끈다.
    # 긴 사건 설명이 섞이면 짧은 핵심 조문이 밀린다(실측: 연 12% 대통령령이 11개 중 7위 → 힌트만 쓰면 3위).
    query_with_case: bool = True


SECTIONS = [
    Section(
        name="당사자",
        task="소장의 '당사자' 표시만 작성하세요. 원고와 피고의 이름·생년월일·주소를 서식 형식으로 적으세요.",
        form_parts=["당사자"],
        sources=[],
    ),
    Section(
        name="청구취지",
        task="소장의 '청구취지'만 작성하세요.",
        form_parts=["청구취지", "작성 요령"],
        # 소송촉진법 제3조, 민법 제397조, 연 12% 대통령령, 민법 제379조(연 5%)가 모두 들어오도록 4개
        sources=[("laws", 4)],
        query_hint="지연손해금 법정이율",
        query_with_case=False,
    ),
    Section(
        name="청구원인",
        task=(
            "소장의 '청구원인'만 작성하세요. 사건 내용의 사실을 시간 순서대로 쓰고, "
            "청구의 근거가 되는 법령을 반영하세요. 이 사건과 쟁점이 다른 판례는 인용하지 마세요."
        ),
        form_parts=["청구원인"],
        sources=[("laws", 2), ("cases", 2)],
        query_hint="반환 의무 법적 근거",
    ),
    Section(
        name="입증방법",
        task="소장의 '입증방법'만 작성하세요. 사건 내용에 나온 증거만 '갑 제1호증' 형식으로 적으세요.",
        form_parts=["입증방법"],
        sources=[],
    ),
]


def retrieve(case: str, section: Section, claim: ClaimType | None = None) -> list[SearchResult]:
    """섹션에 맞는 참고 자료를 모은다: ① 서식의 해당 항목 ② 법령·판례(종류별로 개수 보장).

    claim(청구 유형, claims.py)이 정해져 있으면 서식과 법령은 검색하지 않고 유형에 정해 둔 것을 쓴다.
    판례는 사건마다 다르므로 계속 검색한다. claim이 없으면 예전처럼 모두 검색한다(평가 스크립트도 이 방식).
    """
    results = []
    for part in section.form_parts:
        if claim and claim.form_title:
            results += pinned_form_part(claim.form_title, part)  # 유형의 서식 하나만 (섹션마다 다른 서식이 섞이지 않게)
        elif claim and part not in COMMON_PARTS:
            continue  # 유형에 맞는 서식이 없다. 다른 유형의 청구취지·청구원인을 참고하면 논리가 섞이므로 서식 없이 쓴다.
        else:
            results += search(case, k=1, doc_type="forms", section=part)
    # 질의 변환: 사건 설명("주먹으로 때려…")에서 법률 용어("불법행위, 위자료…")를 뽑는다.
    # 같은 사건이면 섹션이 달라도 용어는 한 번만 뽑는다(legal_terms가 결과를 기억해 둔다).
    terms = legal_terms(case) if section.query_with_case else ""
    for doc_type, k in section.sources:
        if claim and doc_type == "laws":
            results += pinned_laws(claim.laws.get(section.name, []))  # 유형에 정해 둔 조문(검색 순위에 맡기지 않음)
            continue
        if not section.query_with_case:
            query = section.query_hint
        elif doc_type == "laws" and terms:
            # 법령은 법률 용어만으로 찾는다. 조문은 법률 용어로 쓰여 있어서, 사건 설명(일상어)을 섞으면 오히려 흐려진다.
            # (평가에서 확인: 폭행 사건의 제750조가 '사건+용어'로는 5위, '용어'만으로는 1위)
            query = f"{terms}\n{section.query_hint}"
        else:
            # 판례는 사실관계도 비교해야 하므로 사건 설명 + 용어로 찾는다. 유형이 정해졌으면 유형 이름도 넣는다.
            query = "\n".join(p for p in [case, terms, section.query_hint, claim.name if claim else ""] if p)
        results += search(query, k=k, doc_type=doc_type)
    return results


def clean_section(text: str, name: str) -> str:
    """규칙을 줘도 모델이 가끔 제목이나 마크다운을 붙인다. 문서에 합치기 전에 코드로 한 번 더 정리한다."""
    text = text.replace("**", "").strip()
    lines = text.splitlines()
    if lines and lines[0].strip(" #:") == name:  # 첫 줄이 섹션 제목뿐이면 뗀다.
        lines = lines[1:]
    return "\n".join(lines).strip()


def generate_section(
    case: str, section: Section, previous: dict[str, str], claim: ClaimType | None = None
) -> tuple[str, list[SearchResult]]:
    """한 섹션을 생성한다. (본문, 참고한 자료)를 돌려준다. 자료는 화면에 근거로 보여 주기 위해 함께 돌려준다.

    claim이 있으면 그 유형의 자료로 쓰고, 유형의 작성 규칙을 요청 뒤에 붙인다.
    """
    results = retrieve(case, section, claim)
    task = with_rules(section.task, section.name, claim)
    messages = build_messages(case, task, results, previous=previous, system=DRAFT_SYSTEM)
    return clean_section(chat(messages), section.name), results


def assemble(sections: dict[str, str]) -> str:
    """섹션들을 소장 순서대로 하나의 문서로 합친다."""
    lines = ["소    장", ""]
    for name, text in sections.items():
        lines += [name, text, ""]
    return "\n".join(lines).rstrip() + "\n"
