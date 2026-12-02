"""소장 초안 만들기: 가상 사건으로 섹션별 생성(당사자 → 청구취지 → 청구원인 → 입증방법) 후 하나로 합친다.

실행:  uv run python scripts/draft_01_complaint.py

- 섹션마다 어떤 참고 자료를 찾았는지와 생성 결과를 차례로 보여 준다.
- 합친 소장은 output/complaint_draft.txt에 저장한다. output/은 Git에서 제외한다.
  (실제 사건을 넣으면 개인정보가 담기기 때문이다.)
- 마지막에 꼭 들어가야 할 것 / 들어가면 안 되는 것을 자동으로 검사한다.
"""

import re
import time
from pathlib import Path

from civil_draft.complaint import SECTIONS, assemble, generate_section
from civil_draft.rag.embedding import get_model

OUT_FILE = Path(__file__).resolve().parents[1] / "output" / "complaint_draft.txt"

# 가상 사건. DB의 가상 판례(홍길동 사건)와 일부러 다르게 만들었다.
# - 피고의 주소·생년월일은 '모른다' → 지어내지 않고 괄호로 남기는지 본다.
# - 차용증은 '없다' → 서식에 있는 '차용증'을 입증방법에 그대로 베끼지 않는지 본다.
CASE = """원고 이영희(1985. 4. 2.생, 서울특별시 종로구 가상로 12)는 2025. 1. 10. 피고 박민수에게 2,500만 원을 변제기 2025. 7. 10.로 정하여 빌려주었다.
원고는 그날 원고 명의 계좌에서 피고 명의 계좌로 2,500만 원을 이체하였고, 차용증은 쓰지 않았다.
피고는 2025. 6. 20. 원고에게 "7월 10일까지 꼭 갚겠다"는 문자메시지를 보냈으나, 변제기가 지나도록 갚지 않고 있다.
이자 약정은 없고, 원고와 피고는 모두 개인이다. 피고의 주소와 생년월일은 모른다."""

# (섹션, 항목, 패턴, 들어가야 하면 True / 들어가면 안 되면 False)
CHECKS = [
    ("당사자", "원고 이름·생년월일·주소", r"이영희[\s\S]*1985[\s\S]*가상로\s*12", True),
    # 피고 줄에 주소를 지어내지 않고 '(주소)'처럼 비워 두거나 '불명·미상'으로 적었는지
    ("당사자", "모르는 피고 주소를 지어내지 않음", r"박민수[\s\S]{0,40}(\(주소|불명|미상)", True),
    ("청구취지", "연 5% (민법)", r"연\s*5\s*%", True),
    ("청구취지", "연 12% (소송촉진법)", r"연\s*12\s*%", True),
    ("청구취지", "변제기 다음 날(2025. 7. 11.)부터", r"2025\.\s*0?7\.\s*11\.", True),
    ("청구취지", "'라는 판결을 구합니다'", r"라는\s*판결을\s*구합니다", True),
    ("청구원인", "대여일 2025. 1. 10.", r"2025\.\s*0?1\.\s*10\.", True),
    ("청구원인", "문자메시지 사실", r"문자", True),
    ("입증방법", "갑 제1호증 형식", r"갑\s*제\s*1\s*호증", True),
    ("입증방법", "계좌이체 내역", r"이체|계좌", True),
    ("입증방법", "없는 차용증을 넣지 않음", r"차용증", False),
    ("전체", "마크다운(**) 없음", r"\*\*", False),
    ("전체", "다른 사건 내용 섞이지 않음", r"홍길동|김철수|1,000만|10,000,000", False),
]

get_model()

sections: dict[str, str] = {}
total = time.time()
for section in SECTIONS:
    t = time.time()
    text, results = generate_section(CASE, section, previous=sections)
    sections[section.name] = text

    print(f"\n{'=' * 20} {section.name} ({time.time() - t:.1f}초) {'=' * 20}")
    print("참고 자료:")
    for r in results:
        m = r.metadata
        print(f"  {r.score:.3f}  [{m['doc_type']}] {m['title'][:28]} / {m['section']}")
    print("-" * 50)
    print(text)

draft = assemble(sections)
OUT_FILE.parent.mkdir(exist_ok=True)
OUT_FILE.write_text(draft, encoding="utf-8")
print(f"\n전체 {time.time() - total:.1f}초 · 저장: {OUT_FILE}")

print("\n[자동 검사]")
for where, label, pattern, should_match in CHECKS:
    target = draft if where == "전체" else sections[where]
    ok = bool(re.search(pattern, target)) == should_match
    print(f"  {'OK ' if ok else 'NG '} [{where}] {label}")
