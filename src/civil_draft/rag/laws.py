"""법령 청크를 '조문 이름'으로 꺼낸다. 검색(뜻이 비슷한 것 찾기)과 달리 이름이 맞는 것을 정확히 가져온다.

왜 필요한가? 세 곳에서 쓴다.
1. 청구 유형(claims.py): 유형마다 꼭 넣을 조문('민법 제750조')을 검색 순위에 맡기지 않고 항상 넣는다.
2. 생성 후 검증(verify.py): 글에 인용된 조문이 법령 DB에 있는지 확인한다.
3. 질문 답변(assistant.question_sources): 검색으로 찾은 조문의 '같은 조문 묶음'을 함께 가져온다.
   - 법률 조문이 내용을 대통령령에 맡긴 경우: 소송촉진법 제3조는 "대통령령으로 정하는 이율"이라고만 하고,
     연 12%는 대통령령에 있다. 둘 중 하나만 오면 답을 못 한다.
     (실측: 법령이 11개 → 17개로 늘자 "연 12%는 왜 붙어요?"에서 대통령령이 6위로 밀려 5개 안에 못 들었다.)
   - 긴 조문이 청크 여러 개로 나뉜 경우도 같은 묶음이다.

'같은 조문'의 기준은 소제목의 (법령명, 조 번호)다. 대통령령의 소제목은
'소송촉진 등에 관한 특례법 제3조제1항 본문의 법정이율에 관한 규정'이라 법률 제3조와 같은 묶음이 된다.

임베딩 계산 없이 Chroma에서 바로 읽는다. 법령은 17개뿐이라 한 번 읽어 기억해 둔다.
(법령 DB를 다시 만들면(rag_03_store.py) 서버도 다시 켠다.)
"""

import re
from functools import lru_cache

from civil_draft.rag.search import SearchResult
from civil_draft.rag.store import get_collection

ARTICLE = re.compile(r"(.*?)\s*제(\d+)조")  # 소제목 "민법 제379조(법정이율)"에서 (법령명, 조 번호)


def article_of(section_title: str) -> tuple[str, str] | None:
    match = ARTICLE.match(section_title)
    return (match.group(1).strip(), match.group(2)) if match else None


@lru_cache(maxsize=1)
def law_chunks() -> tuple[SearchResult, ...]:
    """법령 DB의 청크 전부. 검색 결과와 같은 모양(SearchResult)이라 프롬프트·근거 표시·검증에 그대로 쓴다."""
    found = get_collection().get(where={"doc_type": "laws"}, include=["documents", "metadatas"])
    # 검색한 것이 아니라 유사도 점수가 없다. 1.0을 넣어 둔다(화면에는 점수 대신 표시를 따로 한다).
    return tuple(SearchResult(id=i, text=d, metadata=m, score=1.0)
                 for i, d, m in zip(found["ids"], found["documents"], found["metadatas"]))


def by_label(labels: list[str]) -> list[SearchResult]:
    """'민법 제750조' 같은 이름으로 청크를 꺼낸다(나뉜 청크와 같은 번호의 위임 규정까지 모두).

    소제목이 그 이름으로 시작하고 바로 뒤에 숫자가 오지 않는 것만 고른다('민법 제39조'가 '민법 제390조'에 걸리지 않게).
    """
    out: list[SearchResult] = []
    for label in labels:
        pattern = re.compile(re.escape(label) + r"(?!\d)")
        out += [r for r in law_chunks() if pattern.match(r.metadata["section"]) and r not in out]
    return out


def same_article(results: list[SearchResult]) -> list[SearchResult]:
    """results에 든 법령 조문과 같은 묶음인데 results에는 없는 청크(위임 규정, 나뉜 조각)."""
    keys = {a for r in results if r.metadata.get("doc_type") == "laws" if (a := article_of(r.metadata["section"]))}
    have = {r.id for r in results}
    return [r for r in law_chunks() if r.id not in have and article_of(r.metadata["section"]) in keys]
