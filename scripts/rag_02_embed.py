"""실습 2단계: 청크를 BGE-M3로 벡터로 바꾸고, 벡터만으로 '의미 검색'이 되는지 확인한다.

실행:  uv run python scripts/rag_02_embed.py

- 처음 실행하면 모델(약 2.3GB)을 내려받는다. 그 뒤로는 내려받은 파일을 쓴다.
- 모델이 메모리를 약 2.3GB 쓴다. 브라우저 탭 등 무거운 프로그램을 닫고 실행한다.
- 여기서는 벡터를 저장하지 않는다. 저장과 검색은 다음 단계(Chroma)에서 한다.
"""

import time
from pathlib import Path

import numpy as np

from civil_draft.rag.chunking import chunk_documents
from civil_draft.rag.embedding import embed, get_model

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"

t = time.time()
get_model()
print(f"모델 불러오기: {time.time() - t:.1f}초\n")

# --- 1. 문장 세 개로 감 잡기 -------------------------------------------------
# 첫 두 문장은 단어가 거의 겹치지 않지만 뜻이 같다. 세 번째는 다른 사건이다.
# 정규화한 벡터끼리의 내적(@)이 코사인 유사도다. 1에 가까울수록 뜻이 비슷하다.
sentences = [
    "친구에게 돈을 빌려줬는데 갚지 않는다",
    "대여금 반환을 청구한다",
    "교통사고로 다쳐서 손해배상을 청구한다",
]
s = embed(sentences)
print("[1] 문장끼리 유사도")
print(f"  '{sentences[0]}' ↔ '{sentences[1]}': {s[0] @ s[1]:.3f}")
print(f"  '{sentences[0]}' ↔ '{sentences[2]}': {s[0] @ s[2]:.3f}")

# --- 2. 청크 전체를 벡터로 바꾸기 --------------------------------------------
chunks = chunk_documents(DATA_DIR, max_chars=500, overlap=50)
t = time.time()
vectors = embed([c.text for c in chunks], show_progress=True)
elapsed = time.time() - t

print(f"\n[2] 청크 {len(chunks)}개 임베딩: {elapsed:.1f}초 (청크당 {elapsed / len(chunks):.2f}초)")
print(f"  벡터 모양: {vectors.shape}  ← (청크 수, 숫자 개수)")
print(f"  첫 벡터의 앞 5개 숫자: {np.round(vectors[0][:5], 4)}")
print(f"  첫 벡터의 길이: {np.linalg.norm(vectors[0]):.4f}  ← 정규화해서 1")

# --- 3. 벡터만으로 검색해 보기 ------------------------------------------------
# 질문 벡터와 모든 청크 벡터의 유사도를 계산하고 높은 순서로 3개를 뽑는다.
# Chroma가 하는 일도 본질적으로 이것이다. 다만 벡터가 수십만 개여도 빠르게 찾도록 색인을 만들어 둔다.
QUERIES = [
    "친구에게 돈을 빌려줬는데 약속한 날짜가 지나도 갚지 않습니다",
    "소장에 지연손해금 이율은 어떻게 적나요",
    "술집에서 시비가 붙어 맞아서 다쳤습니다",
]
print("\n[3] 벡터 검색 (상위 3개)")
for query, q in zip(QUERIES, embed(QUERIES)):
    scores = vectors @ q
    print(f"\n  질문: {query}")
    for rank, i in enumerate(np.argsort(scores)[::-1][:3], start=1):
        m = chunks[i].metadata
        print(f"    {rank}. {scores[i]:.3f}  [{m['doc_type']}] {m['title'][:28]} / {m['section']}")
