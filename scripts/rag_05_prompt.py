"""실습 5단계: 검색 결과를 프롬프트에 붙여 LLM에게 보내고, RAG가 없을 때와 비교한다.

실행:  uv run python scripts/rag_05_prompt.py

비교 방법
- 같은 사건·같은 요청(청구취지)을 'RAG 없이'와 'RAG 붙여서' 각각 RUNS번 생성한다.
  temperature가 0이 아니라 답이 매번 조금씩 달라서, 한 번만 보면 우연일 수 있다.
- 청구취지에 꼭 들어가야 할 항목이 몇 번 들어갔는지 센다.

사건은 일부러 DB에 있는 가상 판례(홍길동 사건)와 '다른' 가상 사건을 쓴다.
같은 사건을 쓰면 DB에 정답이 들어 있어서, 모델이 서식을 이해해 적용했는지가 아니라
정답을 베꼈는지를 보게 된다.
"""

import re
import time

from civil_draft.llm import chat
from civil_draft.rag.embedding import get_model
from civil_draft.rag.prompt import build_messages
from civil_draft.rag.search import search

CASE = (
    "원고 이영희는 2025. 1. 10. 피고 박민수에게 2,500만 원을 변제기 2025. 7. 10.로 정하여 빌려주었는데, "
    "피고는 변제기가 지나도록 갚지 않고 있습니다. 이자 약정은 없고, 원고와 피고 모두 개인입니다."
)
TASK = "민사 소장의 '청구취지'만 작성해 주세요."
RUNS = 3

# (항목, 찾을 패턴). 표현이 조금 달라도 잡히도록 정규식으로 쓴다.
CHECKS = [
    ("원금 2,500만 원", r"25,000,000|2,500만"),
    ("변제기 다음 날(2025. 7. 11.)부터", r"2025\.\s*0?7\.\s*11\."),
    ("연 5% (민법 법정이율)", r"연\s*5\s*%"),
    ("연 12% (소송촉진법, 소장 송달 다음 날부터)", r"연\s*12\s*%"),
    ("소송비용 부담", r"소송비용"),
    ("가집행", r"가집행"),
    ("'라는 판결을 구합니다'", r"라는\s*판결을\s*구합니다"),
]
# 참고 자료에 있는 '다른 사건'의 이름·금액이 섞여 들어왔는지 (0이어야 좋다)
LEAK = ("다른 사건 내용이 섞임 (0이어야 좋음)", r"홍길동|김철수|1,000만|10,000,000")

get_model()

# --- 1. 검색 -----------------------------------------------------------------
# 사건 내용과 요청을 합쳐 검색어로 쓴다. '대여금 사건의 청구취지'에 가까운 자료가 올라오길 기대한다.
results = search(f"{CASE}\n{TASK}", k=5)
print("[1] 검색된 참고 자료")
for n, r in enumerate(results, start=1):
    m = r.metadata
    print(f"  자료 {n}. {r.score:.3f}  [{m['doc_type']}] {m['title'][:30]} / {m['section']}")

# --- 2. 프롬프트 조립 ---------------------------------------------------------
with_rag = build_messages(CASE, TASK, results)
without_rag = build_messages(CASE, TASK, [])
print(f"\n[2] LLM에게 보내는 user 메시지 (RAG, {len(with_rag[1]['content'])}자)")
print("-" * 60)
print(with_rag[1]["content"])
print("-" * 60)

# --- 3. 생성 ------------------------------------------------------------------
answers = {}
for name, messages in [("RAG 없이", without_rag), ("RAG 붙여서", with_rag)]:
    t = time.time()
    answers[name] = [chat(messages) for _ in range(RUNS)]
    print(f"\n[3] {name} — 첫 번째 답 (1회 평균 {(time.time() - t) / RUNS:.1f}초)")
    print(answers[name][0])

# --- 4. 비교 ------------------------------------------------------------------
print(f"\n[4] 항목별로 {RUNS}번 중 몇 번 들어갔나   (RAG 없이 | RAG 붙여서)")
for label, pattern in CHECKS + [LEAK]:
    counts = [sum(bool(re.search(pattern, a)) for a in answers[name]) for name in answers]
    print(f"  {counts[0]}/{RUNS} | {counts[1]}/{RUNS}   {label}")
