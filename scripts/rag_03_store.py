"""실습 3단계: 청크와 벡터를 Chroma(벡터 DB)에 저장하고, 저장된 모습을 확인한다.

실행:  uv run python scripts/rag_03_store.py

- data/raw/의 문서를 추가·수정했거나 청킹 방식을 바꿨으면 이 스크립트를 다시 실행한다.
  (기존 저장 내용을 지우고 새로 만든다.)
- 저장 위치: chroma_db/ (Git 제외)
"""

import time
from pathlib import Path

from civil_draft.rag.chunking import chunk_documents
from civil_draft.rag.store import chroma_path, rebuild_collection

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"

chunks = chunk_documents(DATA_DIR, max_chars=500, overlap=50)
print(f"청크 {len(chunks)}개를 임베딩해서 저장합니다. (CPU로 30초 안팎)")
t = time.time()
collection = rebuild_collection(chunks, show_progress=True)
print(f"저장 완료: {collection.count()}개, {time.time() - t:.1f}초")

# --- 1. 저장된 항목 하나 꺼내 보기 -------------------------------------------
# 한 항목 = id + 원문(document) + 메타데이터 + 벡터(embedding). 검색하면 이 묶음이 통째로 나온다.
item = collection.get(ids=[chunks[0].id], include=["documents", "metadatas", "embeddings"])
print("\n[1] 저장된 항목 하나")
print(f"  id        : {item['ids'][0]}")
print(f"  metadata  : {item['metadatas'][0]}")
print(f"  document  : {item['documents'][0][:80]!r} ...")
print(f"  embedding : 숫자 {len(item['embeddings'][0])}개, 앞 5개 {[round(float(x), 4) for x in item['embeddings'][0][:5]]}")

# --- 2. 메타데이터로 거르기 -----------------------------------------------------
# where 조건으로 원하는 종류만 고를 수 있다. 나중에 '청구취지는 서식에서, 법리는 판례에서' 찾을 때 쓴다.
print("\n[2] 문서 종류(doc_type)별 개수")
for doc_type in ["laws", "forms", "cases"]:
    found = collection.get(where={"doc_type": doc_type}, include=[])
    print(f"  {doc_type:6s}: {len(found['ids'])}개")

# --- 3. 디스크에 남은 파일 -----------------------------------------------------
files = [p for p in chroma_path().rglob("*") if p.is_file()]
size_mb = sum(p.stat().st_size for p in files) / 1e6
print(f"\n[3] 저장 폴더: {chroma_path()}  (파일 {len(files)}개, {size_mb:.1f}MB)")
print("  다음 단계(검색)는 이 파일을 읽기만 하므로 문서를 다시 임베딩하지 않습니다.")
