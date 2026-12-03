"""청구 유형 평가: 정해 둔 가상 사건마다 프로그램이 청구 유형을 맞게 고르는지 채점한다.

실행:  uv run python scripts/eval_02_claim_type.py
       uv run python scripts/eval_02_claim_type.py --repeat 3   (같은 사건을 여러 번: 답이 흔들리는지 보기)
       uv run python scripts/eval_02_claim_type.py -v           (사건 정리와 고른 이유까지 보기)

왜 필요한가?
- 유형이 틀리면 서식·근거 조문·작성 규칙이 통째로 틀린다(예: 사기를 대여금으로 쓰면 '변제기 다음 날'부터 지연손해금).
  그래서 분류 프롬프트나 유형 설명(claims.py의 when)을 바꾸면 이 점수로 비교한다.
- 프로그램과 같은 순서로 처리한다: 사용자의 말 → 사건 정리(assistant.update_summary) → 유형 고르기(claims.classify_claim).
  사건 정리를 건너뛰고 원래 말로 바로 고르면 실제 사용자가 겪는 것과 다른 점수가 나온다.

임베딩 모델은 쓰지 않는다(LLM만 호출). 사건 하나에 LLM 2회, 약 2~4초.
시험 문항은 data/eval/claim_type_set.json 에 있다.
"""

import argparse
import json
import time
from collections import Counter
from pathlib import Path

from civil_draft.assistant import new_conversation, update_summary
from civil_draft.claims import classify_claim

EVAL_FILE = Path(__file__).resolve().parents[1] / "data" / "eval" / "claim_type_set.json"

parser = argparse.ArgumentParser()
parser.add_argument("--repeat", type=int, default=1, help="사건마다 몇 번 돌릴지")
parser.add_argument("-v", "--verbose", action="store_true")
args = parser.parse_args()

cases = json.loads(EVAL_FILE.read_text(encoding="utf-8"))["cases"]
total = correct = 0
wrong: Counter = Counter()  # (정답, 고른 것) → 횟수. 어떤 유형끼리 헷갈리는지 보기
start = time.time()

for item in cases:
    picks = []
    for _ in range(args.repeat):
        conv = new_conversation()
        update_summary(conv, item["case"])
        claim, reason = classify_claim(conv.case_summary)
        pick = claim.key if claim else "(못 고름)"
        picks.append(pick)
        total += 1
        correct += pick == item["expect"]
        if pick != item["expect"]:
            wrong[(item["expect"], pick)] += 1
        if args.verbose:
            print(f"    정리: {conv.case_summary.splitlines()[0] if conv.case_summary else ''}")
            print(f"    이유: {reason}")
    ok = sum(p == item["expect"] for p in picks)
    mark = "OK" if ok == len(picks) else "NG"
    print(f"{mark}  {item['id']:<13} 정답 {item['expect']:<10} 고른 것 {', '.join(picks)}")

print(f"\n맞힘 {correct}/{total} ({correct / total:.0%}), {time.time() - start:.0f}초")
for (expect, pick), n in wrong.most_common():
    print(f"  헷갈림: {expect} → {pick} {n}회")
