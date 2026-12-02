"""실습: LLM에 소장의 '청구취지'를 요청해 본다. (아직 RAG 없이)

실행:  uv run python scripts/llm_01_chat.py

나중에 RAG 결과(서식·법령)를 넣은 버전과 비교하기 위한 기준점(baseline)이다.
"""

import time

from civil_draft.llm import chat

# system 메시지: 모델의 역할과 지켜야 할 규칙을 정한다. 모든 요청에 공통으로 붙는다.
SYSTEM = (
    "당신은 한국 민사소송 실무에 익숙한 소장 작성 보조자입니다. "
    "요청받은 항목만 법원 제출 문서의 문체로 작성하고, 설명이나 조언은 덧붙이지 마세요."
)

# user 메시지: 이번 사건 내용과 요청. (가상 사건)
CASE = (
    "원고 홍길동이 2024. 3. 2. 피고 김철수에게 1,000만 원을 변제기 2024. 9. 1.로 정하여 "
    "빌려주었는데 갚지 않고 있습니다. 이자 약정은 없습니다."
)

messages = [
    {"role": "system", "content": SYSTEM},
    {"role": "user", "content": f"{CASE}\n\n민사 소장의 '청구취지'만 작성해 주세요."},
]

start = time.time()
answer = chat(messages)
print(answer)
print(f"\n({time.time() - start:.1f}초)")
