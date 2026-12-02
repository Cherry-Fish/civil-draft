"""실습: 터미널에서 LLM과 직접 대화해 본다.

실행:  uv run python scripts/llm_02_interactive.py

명령어
  /reset  대화 기록 지우기 (새 사건으로 시작할 때)
  /exit   종료 (Ctrl+C도 됨)

볼 것
- 이전 대화를 기억하는 것처럼 보이는 이유: 모델이 기억하는 게 아니라,
  매번 지금까지의 대화 전체(history)를 다시 보내기 때문이다.
  /reset 후에 "아까 그 사건"이라고 물어 보면 모른다고 할 것이다.
"""

import time

from civil_draft.llm import chat

SYSTEM = (
    "당신은 한국 민사소송 실무에 익숙한 소장 작성 보조자입니다. "
    "법원 제출 문서의 문체로 간결하게 답하세요."
)


def new_history() -> list[dict]:
    return [{"role": "system", "content": SYSTEM}]


history = new_history()
print("LLM과 대화를 시작합니다. (/reset: 대화 기록 지우기, /exit: 종료)\n")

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
        history = new_history()
        print("(대화 기록을 지웠습니다)\n")
        continue

    history.append({"role": "user", "content": user_input})
    start = time.time()
    try:
        answer = chat(history)
    except Exception as e:  # 네트워크 오류 등. 프로그램을 끝내지 않고 다시 입력받는다.
        history.pop()  # 실패한 질문은 기록에서 뺀다.
        print(f"[오류] {e}\n")
        continue

    # 모델의 답도 기록에 넣어야 다음 질문 때 앞 내용을 이어서 이해한다.
    history.append({"role": "assistant", "content": answer})
    turns = (len(history) - 1) // 2
    print(f"\nLLM> {answer}\n({time.time() - start:.1f}초 · 대화 {turns}턴째)\n")

print("종료합니다.")
