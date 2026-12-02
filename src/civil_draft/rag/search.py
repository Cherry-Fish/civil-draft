"""검색: 질문을 벡터로 바꿔 Chroma에서 뜻이 가장 비슷한 청크를 찾는다.

흐름
1. 질문 → 벡터 (문서를 저장할 때와 '같은' 모델 BGE-M3로 바꿔야 비교가 된다)
2. Chroma에 "이 벡터와 가장 가까운 k개"를 묻는다 (저장해 둔 색인을 쓰므로 빠르다)
3. 결과(원문 + 메타데이터 + 거리)를 다루기 쉬운 SearchResult 목록으로 바꿔 돌려준다

이 결과가 다음 단계(프롬프트 조립)에서 LLM에게 '참고 자료'로 들어간다.
"""

from dataclasses import dataclass

from civil_draft.rag.embedding import embed
from civil_draft.rag.store import get_collection


@dataclass
class SearchResult:
    id: str
    text: str  # 청크 원문 (프롬프트에 그대로 넣을 내용)
    metadata: dict  # source, doc_type, title, section
    score: float  # 코사인 유사도. 1에 가까울수록 질문과 뜻이 비슷하다.


def search(
    query: str, *, k: int = 5, doc_type: str | None = None, section: str | None = None
) -> list[SearchResult]:
    """질문과 가장 비슷한 청크 k개를 유사도가 높은 순서로 돌려준다.

    doc_type: "laws" / "forms" / "cases" 중 하나를 주면 그 종류에서만 찾는다.
      예) 청구취지 형식은 서식(forms)에서, 법리는 판례(cases)에서 찾는 식으로 나눠 쓸 수 있다.
    section: 소제목(## 제목)이 이것인 청크에서만 찾는다.
      예) doc_type="forms", section="당사자" → 여러 서식의 '당사자' 항목 중 사건과 가장 비슷한 것
    """
    conditions = []
    if doc_type:
        conditions.append({"doc_type": doc_type})
    if section:
        conditions.append({"section": section})
    # Chroma의 조건 문법: 조건이 하나면 그대로, 둘 이상이면 {"$and": [...]}로 묶는다.
    if not conditions:
        where = None
    elif len(conditions) == 1:
        where = conditions[0]
    else:
        where = {"$and": conditions}

    collection = get_collection()
    if collection.count() == 0:
        raise RuntimeError("벡터 DB가 비어 있습니다. 먼저 'uv run python scripts/rag_03_store.py'를 실행하세요.")

    query_vector = embed([query])[0]
    result = collection.query(
        query_embeddings=[query_vector],
        n_results=k,
        where=where,
        include=["documents", "metadatas", "distances"],
    )

    # Chroma는 질문 여러 개를 한 번에 받을 수 있어서 결과가 [질문별 목록] 형태로 온다. 질문이 하나이므로 [0].
    # 거리(distance)는 '1 - 코사인 유사도'이므로, 읽기 쉽게 유사도로 되돌린다.
    return [
        SearchResult(id=i, text=doc, metadata=meta, score=1 - dist)
        for i, doc, meta, dist in zip(
            result["ids"][0], result["documents"][0], result["metadatas"][0], result["distances"][0]
        )
    ]
