"""실습 1단계: 샘플 문서를 청크로 나눠 보고 결과를 눈으로 확인한다.

실행:  uv run python scripts/rag_01_chunk.py
"""

from collections import Counter
from pathlib import Path

from civil_draft.rag.chunking import chunk_documents

DATA_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"

chunks = chunk_documents(DATA_DIR, max_chars=500, overlap=50)

print(f"총 청크 수: {len(chunks)}\n")

print("문서별 청크 수:")
for source, n in sorted(Counter(c.metadata["source"] for c in chunks).items()):
    print(f"  {source:40s} {n}")

lengths = [len(c.text) for c in chunks]
print(f"\n청크 길이(글자): 최소 {min(lengths)}, 평균 {sum(lengths) // len(lengths)}, 최대 {max(lengths)}")

# 긴 섹션이 두 조각으로 잘린 예를 보여 준다(같은 섹션 번호에 조각 번호 0, 1 ...).
split_ids = [c.id for c in chunks if not c.id.endswith("-0")]
print(f"\n글자 수 때문에 추가로 잘린 청크: {split_ids or '없음'}")

print("\n--- 청크 예시 3개 ---")
for c in chunks[:3]:
    print(f"\n[id] {c.id}\n[metadata] {c.metadata}\n[text]\n{c.text}")
