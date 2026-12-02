"""실습 4단계: 저장해 둔 벡터 DB(chroma_db/)에서 질문으로 검색한다.

실행
  대화형      : uv run python scripts/rag_04_search.py
  바로 검색   : uv run python scripts/rag_04_search.py "돈을 빌려줬는데 안 갚아요" "지연손해금 이율"
  종류 지정   : uv run python scripts/rag_04_search.py "지연손해금 이율" --type forms
  결과 개수   : -k 10  (기본 5)

대화형 명령: /laws /forms /cases (그 종류에서만 찾기), /all (전체에서 찾기), /exit (종료)

먼저 rag_03_store.py로 DB를 만들어 두어야 한다. 검색할 때는 문서를 다시 임베딩하지 않고 질문 하나만 벡터로 바꾼다.
"""

import argparse
import time

from civil_draft.rag.embedding import get_model
from civil_draft.rag.search import search

DOC_TYPES = ["laws", "forms", "cases"]


def show(query: str, doc_type: str | None, k: int) -> None:
    t = time.time()
    results = search(query, k=k, doc_type=doc_type)
    print(f"\n질문: {query}  ({doc_type or '전체'}에서 검색, {time.time() - t:.2f}초)")
    for rank, r in enumerate(results, start=1):
        m = r.metadata
        body = " ".join(r.text.splitlines()[1:])  # 첫 줄은 '[제목] 소제목' 머리말이라 본문만 미리 보기
        print(f"  {rank}. {r.score:.3f}  [{m['doc_type']}] {m['title'][:30]} / {m['section']}")
        print(f"            {body[:80]}…")


parser = argparse.ArgumentParser(description="벡터 DB 검색 실습")
parser.add_argument("queries", nargs="*", help="검색할 질문 (여러 개 가능, 없으면 대화형)")
parser.add_argument("--type", choices=DOC_TYPES, help="이 종류의 문서에서만 찾기")
parser.add_argument("-k", type=int, default=5, help="결과 개수")
args = parser.parse_args()

# 모델을 먼저 올려 둔다. 그래야 아래 표시되는 검색 시간이 '순수 검색 시간'이 된다.
t = time.time()
get_model()
print(f"모델 불러오기: {time.time() - t:.1f}초")

if args.queries:
    for query in args.queries:
        show(query, args.type, args.k)
else:
    doc_type = args.type
    print("검색어를 입력하세요. (/laws /forms /cases: 종류 지정, /all: 전체, /exit: 종료)")
    while True:
        try:
            line = input(f"\n검색[{doc_type or '전체'}]> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not line:
            continue
        if line == "/exit":
            break
        if line == "/all":
            doc_type = None
        elif line.startswith("/") and line[1:] in DOC_TYPES:
            doc_type = line[1:]
        elif line.startswith("/"):
            print("명령: /laws /forms /cases /all /exit")
        else:
            show(line, doc_type, args.k)
