"""실습 6단계: RAG를 붙인 대화. 메시지를 보낼 때마다 DB에서 참고 자료를 찾아 함께 보낸다.

실행:  uv run python scripts/rag_06_chat.py

명령어
  /rag    RAG 켜기·끄기 (끄면 llm_02_interactive.py와 같아진다. 같은 질문으로 차이를 비교해 볼 수 있다)
  /reset  대화 기록 지우기 (새 사건으로 시작할 때)
  /exit   종료 (Ctrl+C도 됨)

llm_02_interactive.py(RAG 없는 대화)와 다른 점
1. 메시지마다 search()로 참고 자료를 찾는다.
   검색어로는 '이번 메시지'만이 아니라 '최근 사용자 메시지 몇 개'를 합쳐 쓴다.
   "청구원인도 써 줘"만으로는 무슨 사건인지 알 수 없어 엉뚱한 자료가 나오기 때문이다.
2. 참고 자료는 이번 메시지에만 붙이고, 대화 기록(history)에는 원래 주고받은 말만 남긴다.
3. 찾은 자료 목록을 화면에 보여 준다. 답이 이상할 때 '검색이 문제인지, 생성이 문제인지' 가를 수 있다.
"""

import time

from civil_draft.llm import chat
from civil_draft.rag.embedding import get_model
from civil_draft.rag.prompt import build_chat_messages
from civil_draft.rag.search import search

K = 5  # 메시지마다 붙일 참고 자료 수
SEARCH_TURNS = 3  # 검색어에 합칠 최근 사용자 메시지 수 (이번 메시지 포함)

print("임베딩 모델을 불러오는 중...")
get_model()  # 첫 메시지에서 기다리지 않도록 미리 올려 둔다.

history: list[dict] = []  # 참고 자료 없이 원래 대화만 (system 메시지는 보낼 때 붙인다)
use_rag = True
print("RAG 대화를 시작합니다. (/rag: RAG 켜기·끄기, /reset: 대화 기록 지우기, /exit: 종료)\n")

while True:
    try:
        user_input = input("나> ").strip()
    except (EOFError, KeyboardInterrupt):
        break

    if not user_input:
        continue
    if user_input == "/exit":
        break
    if user_input == "/reset":
        history = []
        print("(대화 기록을 지웠습니다)\n")
        continue
    if user_input == "/rag":
        use_rag = not use_rag
        print(f"(RAG {'켬' if use_rag else '끔'})\n")
        continue

    start = time.time()
    results = []
    if use_rag:
        recent = [m["content"] for m in history if m["role"] == "user"] + [user_input]
        results = search("\n".join(recent[-SEARCH_TURNS:]), k=K)
        print("  [찾은 참고 자료]")
        for n, r in enumerate(results, start=1):
            m = r.metadata
            print(f"   자료 {n}. {r.score:.3f}  [{m['doc_type']}] {m['title'][:28]} / {m['section']}")

    try:
        answer = chat(build_chat_messages(history, user_input, results))
    except Exception as e:  # 네트워크 오류 등. 프로그램을 끝내지 않고 다시 입력받는다.
        print(f"[오류] {e}\n")
        continue

    # 기록에는 참고 자료를 뺀 원래 메시지를 넣는다. 다음 메시지 때는 그때 새로 검색한 자료가 붙는다.
    history += [{"role": "user", "content": user_input}, {"role": "assistant", "content": answer}]
    rag_state = "RAG 켬" if use_rag else "RAG 끔"
    print(f"\nLLM> {answer}\n({time.time() - start:.1f}초 · 대화 {len(history) // 2}턴째 · {rag_state})\n")

print("종료합니다.")
