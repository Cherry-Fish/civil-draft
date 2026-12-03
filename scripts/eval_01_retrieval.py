"""검색 평가: 정해 둔 질문·사건마다 꼭 찾아야 할 조문·서식·판례를 검색이 찾아오는지 채점한다.

실행:  uv run python scripts/eval_01_retrieval.py
       uv run python scripts/eval_01_retrieval.py -v            (뽑은 법률 용어, 검색 결과까지 모두 보기)
       uv run python scripts/eval_01_retrieval.py --no-rewrite  (질의 변환을 끄고 채점 → 켠 것과 비교)
       uv run python scripts/eval_01_retrieval.py --no-claim    (초안을 청구 유형 없이 채점 → 유형을 쓴 것과 비교)

왜 필요한가?
- 검색 방법을 바꿨을 때(질의 변환, 판례 추가 등) 좋아졌는지를 '감'이 아니라 숫자로 비교하기 위해서다.
  하나를 고치면 다른 곳이 나빠지는 일이 실제로 있었다(검색 힌트를 바꾸자 대여금 사건의 제603조가 밀려남).
- 프로그램과 같은 함수(assistant.question_sources, complaint.retrieve)를 그대로 쓴다.
  평가용 검색을 따로 만들면 실제 사용자가 겪는 것과 다른 점수가 나온다.

채점
- 항목 하나 = expect의 글자 하나. 검색 결과 중 '문서 제목 / 소제목'에 그 글자가 있으면 맞힌 것이다.
- 점수 = 맞힌 항목 수 / 전체 항목 수 (재현율, recall)
- 가상 판례(실습용으로 직접 쓴 것)가 몇 번 쓰였는지도 센다. 실제 판례로 바꿔 갈수록 0에 가까워져야 한다.
- 시험 문항은 data/eval/retrieval_set.json 에 있다. 새 사건 유형을 넣으면 거기에 문항도 더한다.
"""

import argparse
import json
from pathlib import Path

from civil_draft.assistant import question_sources
from civil_draft.claims import BY_KEY
from civil_draft.complaint import SECTIONS, retrieve
from civil_draft.rag import query as query_rewrite
from civil_draft.rag.embedding import get_model
from civil_draft.rag.search import SearchResult

EVAL_FILE = Path(__file__).resolve().parents[1] / "data" / "eval" / "retrieval_set.json"


def label(r: SearchResult) -> str:
    return f"{r.metadata['title']} / {r.metadata['section']}"


def check(results: list[SearchResult], expect: list[str]) -> list[tuple[str, bool]]:
    """expect 항목마다 (항목, 맞힘 여부). 'A|B'는 둘 중 하나만 있어도 맞힘."""
    labels = [label(r) for r in results]
    return [(e, any(alt in lab for alt in e.split("|") for lab in labels)) for e in expect]


def fictional_count(results: list[SearchResult]) -> int:
    return sum(r.metadata["source"].startswith("cases/fictional") for r in results)


parser = argparse.ArgumentParser(description="검색 평가")
parser.add_argument("-v", "--verbose", action="store_true", help="뽑은 법률 용어와 검색 결과까지 모두 보기")
parser.add_argument("--no-rewrite", action="store_true", help="질의 변환을 끄고 채점")
parser.add_argument("--no-claim", action="store_true", help="초안 섹션을 청구 유형 없이(모두 검색으로) 채점")
args = parser.parse_args()
query_rewrite.ENABLED = not args.no_rewrite
print(f"질의 변환: {'켬' if query_rewrite.ENABLED else '끔'} · 초안의 청구 유형: {'끔' if args.no_claim else '켬'}\n")

data = json.loads(EVAL_FILE.read_text(encoding="utf-8"))
get_model()

totals = {"질문": [0, 0], "초안": [0, 0]}  # [맞힘, 전체]
fictional = 0


def report(kind: str, title: str, results: list[SearchResult], expect: list[str], note: str = "", terms: str = "") -> None:
    global fictional
    marks = check(results, expect)
    hit = sum(ok for _, ok in marks)
    totals[kind][0] += hit
    totals[kind][1] += len(marks)
    fic = fictional_count(results)
    fictional += fic
    missed = [e for e, ok in marks if not ok]
    line = f"  {hit}/{len(marks)}  {title}"
    if missed:
        line += f"   ← 빠짐: {', '.join(missed)}"
    if fic:
        line += f"   (가상 판례 {fic}개)"
    print(line)
    if missed and note:
        print(f"        참고: {note}")
    if args.verbose:
        if terms:
            print(f"        법률 용어: {terms}")
        for r in results:
            print(f"        {r.score:.3f}  {label(r)[:70]}")


print("[질문 답변]  assistant.question_sources()")
for item in data["questions"]:
    # legal_terms는 결과를 기억해 두므로, 여기서 다시 불러도 LLM을 또 부르지 않는다(보여 주기용).
    report("질문", item["q"], question_sources(item["q"]), item["expect"], item.get("note", ""),
           query_rewrite.legal_terms(item["q"]))

print("\n[초안 섹션]  complaint.retrieve()")
for draft in data["drafts"]:
    # 프로그램은 초안을 만들기 전에 청구 유형을 정한다(claims.py). 유형을 고르는 것은 eval_02에서 따로 채점하고,
    # 여기서는 정답 유형(claim)을 준 뒤의 자료 모으기만 본다.
    claim = None if args.no_claim else BY_KEY.get(draft.get("claim", ""))
    for section in SECTIONS:
        expect = draft["sections"].get(section.name)
        if expect:
            report("초안", f"{draft['name']} / {section.name}", retrieve(draft["case"], section, claim), expect,
                   draft.get("note", ""), query_rewrite.legal_terms(draft["case"]))

print()
for kind, (hit, total) in totals.items():
    print(f"{kind} 점수: {hit}/{total} ({hit / total:.0%})")
all_hit = sum(h for h, _ in totals.values())
all_total = sum(t for _, t in totals.values())
print(f"전체 점수: {all_hit}/{all_total} ({all_hit / all_total:.0%}) · 가상 판례 사용 {fictional}회")
