"""법령 API로 현행 법령 원문을 받아 필요한 조문만 data/raw/laws/law_<법령ID>.md로 저장한다.

실행:  uv run python scripts/collect_02_laws.py

- 법령마다 목록 조회 1회 + 본문 조회 1회 = 2회 호출한다. 지금 목록이면 8회다.
- 실행할 때마다 현행 원문을 새로 받아 덮어쓴다. 법령이 개정됐을 때 다시 돌리면 된다.
- 저장한 뒤에는 rag_03_store.py로 벡터 DB를 다시 만들어야 검색에 반영된다.
"""

from pathlib import Path

from civil_draft.sources.statute_api import find_law, get_law, select_articles, to_markdown

OUT_DIR = Path(__file__).resolve().parents[1] / "data" / "raw" / "laws"
MAX_CALLS = 20  # 한 번 실행할 때 API 호출 최대 횟수

# (법령명, 발췌할 조문 번호). None이면 전체.
TARGETS = [
    # 379 법정이율(연 5%) · 387 이행기와 이행지체(지연손해금이 언제부터 붙나) · 390 채무불이행 손해배상
    # 393 손해배상의 범위 · 397 금전채무불이행 특칙 · 598 소비대차 · 603 반환시기 · 750 불법행위 · 751 위자료
    # 763 불법행위에 채무불이행 규정 준용 · 543 해지·해제권 · 544 이행지체와 해제 · 548 해제의 효과(원상회복)
    # 551 해제와 손해배상 (393~551, 763은 청구 유형 결정(claims.py)에서 쓰려고 2026-12-03 추가)
    ("민법", ["379", "387", "390", "393", "397", "543", "544", "548", "551", "598", "603", "750", "751", "763"]),
    ("민사소송법", ["249"]),  # 소장의 기재사항
    ("소송촉진 등에 관한 특례법", ["3"]),  # 법정이율: 소장 송달 다음 날부터 '대통령령으로 정하는 이율'
    ("소송촉진 등에 관한 특례법 제3조제1항 본문의 법정이율에 관한 규정", None),  # 그 이율 = 연 100분의 12
]

OUT_DIR.mkdir(parents=True, exist_ok=True)
calls = 0

for name, wanted in TARGETS:
    if calls + 2 > MAX_CALLS:
        print(f"호출 상한({MAX_CALLS}회)에 도달해 멈췄습니다.")
        break

    item = find_law(name)
    calls += 1
    if item is None:
        print(f"  찾지 못함: {name}")
        continue

    law = get_law(item["법령일련번호"])
    calls += 1
    if law is None:
        print(f"  본문 없음: {name}")
        continue

    units, missing = select_articles(law, wanted)
    path = OUT_DIR / f"law_{item['법령ID']}.md"
    path.write_text(to_markdown(law, wanted), encoding="utf-8")
    count = f"조문 {len(units)}개" if units else "본문"
    print(f"  저장: {path.name}  {name} ({item['법령구분명']}, 시행 {item['시행일자']}) — {count}")
    if missing:
        print(f"    ⚠ 찾지 못한 조문: {missing}")

print(f"\nAPI 호출 {calls}회")
