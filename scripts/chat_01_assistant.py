"""대화형 소장 도우미를 터미널에서 써 본다. (화면 버전과 같은 assistant.py를 쓴다)

실행:  uv run python scripts/chat_01_assistant.py

명령어
  /summary  지금까지의 사건 정리 보기
  /draft    현재 초안 전체 보기
  /reset    새 사건으로 시작
  /exit     종료 (Ctrl+C도 됨)

매 답 앞의 [의도: ...]는 프로그램이 메시지를 어떻게 이해했는지 보여 준다.
답이 이상하면 먼저 의도 판단이 맞았는지 확인한다.
"""

import sys
import time

from civil_draft.assistant import handle, new_conversation
from civil_draft.complaint import assemble
from civil_draft.rag.embedding import get_model

print("임베딩 모델을 불러오는 중...")
get_model()

conv = new_conversation()
print(f"\n도우미> {conv.messages[0]['content']}\n")
piped = not sys.stdin.isatty()  # 파일로 입력을 넣어 시험할 때는 입력한 말도 화면에 찍는다.

while True:
    try:
        user_input = input("나> ").strip()
    except (EOFError, KeyboardInterrupt):
        break
    if piped:
        print(user_input)
    if not user_input:
        continue
    if user_input == "/exit":
        break
    if user_input == "/reset":
        conv = new_conversation()
        print("(새 사건으로 시작합니다)\n")
        continue
    if user_input == "/summary":
        print(f"\n{conv.case_summary or '(아직 없음)'}\n")
        continue
    if user_input == "/draft":
        print(f"\n{assemble(conv.draft) if conv.draft else '(아직 없음)'}\n")
        continue

    start = time.time()
    try:
        reply = handle(conv, user_input, on_progress=lambda msg: print(f"  … {msg}"))
    except Exception as e:  # 네트워크 오류 등. 프로그램을 끝내지 않는다.
        print(f"[오류] {e}\n")
        continue
    print(f"\n도우미> [의도: {reply['intent']}] {reply['content']}")
    if reply.get("block"):
        print(f"\n{reply['block']}")
    if reply.get("sources"):
        print("\n  근거 자료: " + ", ".join(f"[자료 {i}] {r.metadata['section'][:20]}"
                                        for i, r in enumerate(reply["sources"], start=1)))
    print(f"({time.time() - start:.1f}초)\n")

print("종료합니다.")
