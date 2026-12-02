"""판례 API로 판례를 모아 data/raw/cases/ 에 .md 파일로 저장한다.

실행     : uv run python scripts/collect_01_precedents.py
미리 보기: uv run python scripts/collect_01_precedents.py --dry-run
  → 검색어마다 목록만 조회해(검색어 1개 = 호출 1회) 어떤 판례를 받게 될지 보여 준다. 본문은 받지 않는다.
     검색어를 새로 정했을 때 먼저 이것으로 확인하면 쓸모없는 판례에 호출을 낭비하지 않는다.
검색어 시험: uv run python scripts/collect_01_precedents.py --dry-run --query "폭행 위자료" --law 민법 --name-has 손해배상

- 이미 저장한 판례와 판결요지가 없는 판례(_no_summary_ids.txt)는 다시 조회하지 않는다.
- 저장한 뒤에는 rag_03_store.py로 벡터 DB를 다시 만들어야 검색에 반영된다.

호출 제한 (API 이용 주의사항: 짧은 시간 내 과도한 호출 금지)
- 호출 사이 간격(1초)은 lawgokr.call()이 자동으로 지킨다.
- 한 번 실행할 때 호출 수 상한(MAX_CALLS)을 둔다. 검색 계획을 실수로 크게 잡아도 멈춘다.
- 수천 건 단위로 모아야 하면 미리 법제처(02-2109-6446)와 협의한다.
"""

import argparse
from pathlib import Path

from civil_draft.sources.precedent_api import (
    clean_text,
    format_date,
    get_precedent,
    search_precedents,
    to_markdown,
)

OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "raw" / "cases"

# 검색 계획. 항목마다:
#   query    : 검색어
#   search   : 1 = 사건명에서, 2 = 본문(판결 전문)에서 찾기
#   law      : 참조법령명(JO). "민법"이면 참조조문에 민법이 있는 판례만
#   name_has : 사건명에 이 말이 들어간 것만 받는다. 목록 단계에서 거르므로 호출이 더 들지 않는다.
#   take     : 이번 실행에서 '새로' 조회할 최대 건수. 이미 받은 판례는 세지 않고 다음 후보로 내려간다.
#              그래서 다시 실행하면 더 오래된 판례로 이어서 받는다.
#
# 왜 이렇게 나눴나 (미리 보기로 확인한 것)
# - 사건명 검색('대여금')은 대여 사건만 나오지만, 대법원까지 간 사건이라 특수한 쟁점이 많다.
# - 본문 검색('대여 증명책임')은 판결 전문 어디에든 그 말이 있으면 잡혀서 임대료·요양급여·횡령(형사)까지 섞였다.
#   → 본문 검색은 민사 사건 + 사건명 조건으로 좁힌다.
# - 참조법령(JO=민법)을 본문 검색과 함께 주면 결과가 0건이었다(실제 호출로 확인). 그래서 쓰지 않는다.
PLAN = [
    {"query": "대여금", "search": 1, "take": 5},
    {"query": "대여 증명책임", "search": 2, "name_has": "대여금", "take": 5},
    {"query": "폭행 위자료", "search": 2, "name_has": "손해배상", "take": 5},
    # '불법행위 지연손해금'은 걸러도 선박·조합·부정경쟁 같은 특수 사건만 나와서 뺐다.
    # 최신순 정렬이라 오래된 일반 법리 판례가 밀린다 → 이후 정렬(sort=dasc)이나 참조판례 따라가기를 검토
]
CANDIDATES = 100  # 목록 호출 1회로 받는 후보 수 (API 최대 100)
SUPREME_COURT = "400201"  # 대법원 판례가 요지 정리가 잘 되어 있고 선례로서 무게가 크다.
MAX_CALLS = 50  # 한 번 실행할 때 API 호출(목록+본문) 최대 횟수


def passes(item: dict, plan: dict) -> bool:
    """목록에 있는 정보만으로 받을지 정한다(본문 조회 전이라 호출이 들지 않는다)."""
    if item.get("사건종류명") != "민사":  # 형사·행정·가사 판례는 민사 소장 작성에 맞지 않는다.
        return False
    name_has = plan.get("name_has")
    return not name_has or name_has in clean_text(item.get("사건명"))


parser = argparse.ArgumentParser(description="판례 수집")
parser.add_argument("--dry-run", action="store_true", help="목록만 조회하고 본문은 받지 않는다")
parser.add_argument("--query", action="append", help="PLAN 대신 이 검색어를 쓴다 (여러 번 가능)")
parser.add_argument("--search", type=int, choices=[1, 2, 3], default=2, help="--query의 검색 범위")
parser.add_argument("--law", help="--query의 참조법령명 (예: 민법)")
parser.add_argument("--name-has", help="--query의 사건명 조건 (예: 대여금)")
parser.add_argument("--take", type=int, default=5, help="--query마다 새로 조회할 최대 건수")
args = parser.parse_args()
if args.query:
    plans = [
        {"query": q, "search": args.search, "law": args.law, "name_has": args.name_has, "take": args.take}
        for q in args.query
    ]
else:
    plans = PLAN

OUT_DIR.mkdir(parents=True, exist_ok=True)

# 판결요지가 없거나 본문을 찾지 못해 저장하지 않은 판례 번호 기록. 다음 실행 때 다시 조회하지 않기 위해서다.
# (.md가 아니므로 청킹 대상에서 빠진다.)
NO_SUMMARY_FILE = OUT_DIR / "_no_summary_ids.txt"
no_summary_ids = set(NO_SUMMARY_FILE.read_text(encoding="utf-8").split()) if NO_SUMMARY_FILE.exists() else set()

saved = skipped = no_summary = calls = 0
stopped = False  # 호출 상한에 걸려 멈췄는지

for plan in plans:
    if calls >= MAX_CALLS:
        stopped = True
        break
    total, items = search_precedents(
        plan["query"], display=CANDIDATES, search=plan["search"], org=SUPREME_COURT, law=plan.get("law")
    )
    calls += 1
    candidates = [i for i in items if passes(i, plan)]
    scope = {1: "사건명", 2: "본문", 3: "참조판례"}[plan["search"]]
    law = f", 참조법령 {plan['law']}" if plan.get("law") else ""
    print(f"'{plan['query']}' ({scope}{law}): 전체 {total}건 → 후보 {len(items)}건 중 조건에 맞는 {len(candidates)}건")

    new_count = 0
    for item in candidates:
        if new_count >= plan["take"]:
            break
        precedent_id = item.get("판례일련번호")
        path = OUT_DIR / f"prec_{precedent_id}.md"
        have = path.exists() or str(precedent_id) in no_summary_ids

        if args.dry_run:
            print(f"    {format_date(item.get('선고일자'))} {clean_text(item.get('사건번호'))} "
                  f"{clean_text(item.get('사건명'))[:50]}  ({'이미 있음' if have else '새 판례'})")
            new_count += not have
            continue
        if have:
            skipped += 1  # 이미 받았거나 요지가 없다고 확인한 판례는 API를 부르지 않는다.
            continue
        if calls >= MAX_CALLS:
            stopped = True
            break

        detail = get_precedent(precedent_id)
        calls += 1
        new_count += 1
        if detail is None or not clean_text(detail.get("판결요지")):
            no_summary += 1
            no_summary_ids.add(str(precedent_id))
            continue

        path.write_text(to_markdown(detail), encoding="utf-8")
        saved += 1
        print(f"  저장: {path.name}  {clean_text(item.get('사건명'))[:60]}")

    if stopped:
        break

if args.dry_run:
    print(f"\n(미리 보기: 목록만 조회, API 호출 {calls}회)")
    raise SystemExit

NO_SUMMARY_FILE.write_text("\n".join(sorted(no_summary_ids)) + "\n", encoding="utf-8")

if stopped:
    print(f"\n호출 상한({MAX_CALLS}회)에 도달해 멈췄습니다. 나머지는 다시 실행하면 이어서 받습니다.")
print(f"\n새로 저장 {saved}건 · 이미 있음 {skipped}건 · 판결요지 없음 {no_summary}건 · API 호출 {calls}회")
