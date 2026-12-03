"""청구 유형 결정: 초안을 만들기 전에 '무엇을 근거로 무엇을 청구하는 소송인지'를 하나로 정한다.

왜 필요한가?
- 유형을 정하지 않고 섹션마다 따로 검색했더니, 사기 사건(불법행위)에 계약의 논리가 섞였다.
  - 피고가 약속한 '수익 20%'까지 손해로 청구(불법행위의 손해는 실제로 잃은 돈이다)
  - 지연손해금을 '변제기 다음 날'부터 계산(불법행위는 불법행위일부터다)
  - 청구원인은 대여금 서식, 다른 섹션은 손해배상 서식을 참고
- 같은 사실이라도 어떤 청구로 구성하느냐에 따라 근거 조문, 지연손해금 시작일, 손해의 범위가 모두 달라진다.
  그래서 먼저 하나로 정하고, 검색과 생성을 그 유형에 맞춘다.

유형마다 정해 두는 것
1. 서식 하나 (없으면 서식 없이). 다른 유형의 서식을 섞지 않는다.
2. 섹션별로 꼭 넣을 법령. 검색 순위에 맡기지 않고 항상 넣는다(핵심 조문이 검색에서 밀리는 일이 실제로 있었다).
3. 작성 규칙. 법률 판단이므로 **법률 지식이 있는 사람의 검토가 필요하다.**

유형은 LLM이 사건 정리를 보고 고르고, 이유와 함께 사용자에게 알린다. 편집기에서는 사용자가 직접 바꿀 수 있다.
"""

import json
import re
from dataclasses import dataclass, field

from civil_draft.llm import chat
from civil_draft.rag.laws import by_label
from civil_draft.rag.search import SearchResult
from civil_draft.rag.store import get_collection

# 지연손해금 이율의 근거: 민법 연 5% + 소송촉진법 연 12%(법률 제3조와 그 이율을 정한 대통령령).
# '소송촉진 등에 관한 특례법 제3조'로 찾으면 법률 제3조와 대통령령(소제목이 '…제3조제1항 본문의…') 둘 다 들어온다.
INTEREST_LAWS = ["민법 제379조", "소송촉진 등에 관한 특례법 제3조"]

# 당사자·입증방법은 유형과 관계없이 형식이 같다(이름·주소 / '갑 제1호증 …').
# 유형에 맞는 서식이 없을 때도 이 두 항목은 서식에서 형식을 참고한다.
COMMON_PARTS = {"당사자", "입증방법"}


@dataclass(frozen=True)
class ClaimType:
    key: str  # 프로그램 안에서 쓰는 이름 (화면·API)
    name: str  # 사용자에게 보이는 이름
    when: str  # 이 유형을 고르는 경우 (분류 프롬프트에 들어간다)
    form_title: str | None  # 쓸 서식의 문서 제목(data/raw/forms의 '# 제목'). None이면 서식 없이
    laws: dict[str, list[str]] = field(default_factory=dict)  # 섹션 이름 → 꼭 넣을 조문 ('민법 제750조' 형식)
    rules: dict[str, list[str]] = field(default_factory=dict)  # 섹션 이름 → 작성 규칙


# 서식이 없는 유형은 청구취지의 형식을 규칙으로 알려 준다(서식이 있으면 서식에서 배운다).
_CLAIM_FORMAT = (
    "형식: '1. 피고는 원고에게 (금액)원 및 이에 대하여 (시작일)부터 이 사건 소장 부본 송달일까지는 연 5%의, "
    "그 다음 날부터 다 갚는 날까지는 연 12%의 각 비율로 계산한 돈을 지급하라. 2. 소송비용은 피고가 부담한다. "
    "3. 제1항은 가집행할 수 있다.' 다음 줄에 '라는 판결을 구합니다.'"
)

# 불법행위 서식이 폭행 사건 것이라 위자료 항목이 들어 있다. 사기처럼 돈만 잃은 사건에 그대로 따라 쓰는 일이 있었다.
# 재산 손해가 배상되면 정신적 고통도 회복된다고 보는 것이 원칙이고, 위자료는 그와 별도의 특별한 사정이 있을 때만이다.
_NO_SOLATIUM = (
    "위자료는 신체를 다쳤거나 사건 내용에 별도의 정신적 피해가 나올 때만 넣는다. "
    "돈만 잃은 사건(사기 등)에는 위자료 항목을 넣지 않는다."
)

CLAIM_TYPES = [
    ClaimType(
        key="loan",
        name="대여금 반환",
        when="돈을 빌려주었는데(금전소비대차) 돌려받지 못한 경우",
        form_title="소장 서식 — 대여금 청구",
        laws={
            "청구취지": INTEREST_LAWS + ["민법 제387조"],
            "청구원인": ["민법 제598조", "민법 제603조", "민법 제387조"],
        },
        rules={
            "청구취지": [
                "지연손해금은 변제기 다음 날부터 붙는다. 이자 약정이 없으면 소장 부본 송달일까지 연 5%, 그 다음 날부터 연 12%.",
                "변제기를 정하지 않았으면 반환을 요구(최고)하고 상당한 기간이 지난 다음 날부터 붙는다. 그 날짜를 모르면 괄호로 남긴다.",
            ],
            "청구원인": ["대여한 사실(날짜, 금액, 변제기) → 변제기가 지나도 갚지 않은 사실 → 결론 순서로 쓴다."],
        },
    ),
    ClaimType(
        key="contract",
        name="채무불이행 손해배상",
        when="계약(매매, 공사, 용역 등)을 맺었는데 상대가 의무를 이행하지 않거나 잘못 이행해 손해를 입었고, 계약은 그대로 둔 채 손해배상을 구하는 경우",
        form_title=None,
        laws={
            "청구취지": INTEREST_LAWS + ["민법 제387조"],
            "청구원인": ["민법 제390조", "민법 제393조"],
        },
        rules={
            "청구취지": [
                _CLAIM_FORMAT,
                "손해배상금은 기한이 없는 채무라서 지연손해금은 피고에게 지급을 요구한 다음 날부터 붙는다(민법 제387조 제2항). "
                "소장 전에 요구한 사실이 사건 내용에 없으면 '이 사건 소장 부본 송달 다음 날부터 다 갚는 날까지 연 12%'로 쓴다.",
            ],
            "청구원인": [
                "계약 체결(날짜, 내용) → 피고의 의무와 불이행 사실 → 손해와 그 금액 → 결론 순서로 쓴다.",
                "손해는 통상의 손해를 한도로 한다. 특별한 사정으로 생긴 손해는 피고가 그 사정을 알았거나 알 수 있었던 경우만 넣는다(민법 제393조).",
            ],
        },
    ),
    ClaimType(
        key="tort",
        name="불법행위 손해배상",
        when="계약과 관계없이 위법한 행위(폭행, 사기, 교통사고 등)로 손해를 입은 경우. 거짓말에 속아 돈을 건넨 사기도 여기에 해당",
        form_title="소장 서식 — 손해배상(기) 청구 (폭행)",
        laws={
            "청구취지": INTEREST_LAWS,
            "청구원인": ["민법 제750조", "민법 제751조", "민법 제763조"],
        },
        rules={
            "청구취지": [
                "지연손해금은 불법행위일(폭행한 날, 속아서 돈을 건넨 날 등)부터 소장 부본 송달일까지 연 5%, 그 다음 날부터 연 12%. "
                "'변제기'를 기준으로 삼지 않는다.",
                "청구 금액은 실제로 입은 손해(잃은 돈, 치료비 등)와 위자료로 한다. 피고가 약속한 수익·이자(약정 이익)는 넣지 않는다.",
                _NO_SOLATIUM,
            ],
            "청구원인": [
                "피고의 위법행위(고의 또는 과실) → 그로 인한 손해와 그 금액 → 결론 순서로 쓴다. 대여·변제기 같은 계약의 표현을 쓰지 않는다.",
                "손해는 실제로 입은 손해와 위자료만 쓴다. 피고가 약속한 수익·이자는 손해에 넣지 않는다.",
                _NO_SOLATIUM,
                "결론의 금액은 '이미 작성한 부분'의 청구취지 금액과 같게 쓴다.",
            ],
        },
    ),
    ClaimType(
        key="rescission",
        name="계약 해제(원상회복)",
        when="상대가 계약상 의무를 이행하지 않아 계약을 해제하고, 이미 건넨 돈(대금, 계약금 등)을 돌려받으려는 경우",
        form_title=None,
        laws={
            "청구취지": INTEREST_LAWS + ["민법 제548조"],
            "청구원인": ["민법 제543조", "민법 제544조", "민법 제548조", "민법 제551조"],
        },
        rules={
            "청구취지": [
                _CLAIM_FORMAT,
                "돌려받을 돈에는 피고가 그 돈을 받은 날부터 이자를 붙인다(민법 제548조 제2항). "
                "시작일은 원고가 돈을 건넨 날로 한다.",
            ],
            "청구원인": [
                "계약 체결(날짜, 내용, 건넨 돈) → 피고의 불이행 → 이행을 요구(최고)한 사실 → 해제의 의사표시 → 원상회복 청구 순서로 쓴다.",
                "해제 통지를 했다는 사실이 사건 내용에 없으면 '이 사건 소장 부본의 송달로 계약을 해제합니다'라고 쓴다.",
            ],
        },
    ),
]
BY_KEY = {c.key: c for c in CLAIM_TYPES}


# --- 1. 유형 고르기 -------------------------------------------------------------------------------
CLASSIFY_SYSTEM = (
    "당신은 민사소송의 청구 유형을 고르는 도우미입니다. 사건 정리를 보고 가장 알맞은 청구 유형 하나를 고르세요.\n"
    + "\n".join(f"- {c.key}: {c.name} — {c.when}" for c in CLAIM_TYPES)
    + '\n아래 형식의 JSON 하나만 출력하세요. reason은 사용자에게 보여 줄 한두 문장의 이유입니다.\n'
    '{"type": "loan|contract|tort|rescission", "reason": "..."}'
)


def _parse_json(text: str) -> dict | None:
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    try:
        data = json.loads(match.group(0)) if match else None
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def classify_claim(case_summary: str) -> tuple[ClaimType | None, str]:
    """(유형, 이유)를 돌려준다. 고르지 못하면 (None, "") → 유형 없이 예전 방식(검색)으로 쓴다."""
    reply = chat([{"role": "system", "content": CLASSIFY_SYSTEM}, {"role": "user", "content": case_summary}],
                 temperature=0, max_tokens=300)
    data = _parse_json(reply) or {}
    claim = BY_KEY.get(str(data.get("type")))
    reason = str(data.get("reason") or "").strip() if claim else ""
    return claim, reason


# --- 2. 유형에 정해 둔 자료 꺼내기 --------------------------------------------------------------------
# 검색(뜻이 비슷한 것 찾기)이 아니라 이름으로 정확히 꺼낸다. 그래서 임베딩 계산 없이 Chroma에서 바로 가져온다.
# 검색 결과와 같은 SearchResult로 돌려주어 프롬프트 조립·근거 표시·검증에 그대로 쓰게 한다.
# metadata의 pinned=True: '유형에 정해 둔 자료'라는 표시(화면에서 유사도 점수 대신 이 표시를 보여 준다).
def _pinned(results: list[SearchResult]) -> list[SearchResult]:
    return [SearchResult(id=r.id, text=r.text, metadata={**r.metadata, "pinned": True}, score=r.score) for r in results]


def pinned_laws(labels: list[str]) -> list[SearchResult]:
    """'민법 제750조' 같은 이름으로 법령 청크를 꺼낸다(rag/laws.py). '소송촉진 등에 관한 특례법 제3조'면 대통령령까지."""
    return _pinned(by_label(labels))


def pinned_form_part(form_title: str, part: str) -> list[SearchResult]:
    """정해 둔 서식의 한 항목(예: '대여금 청구' 서식의 '청구취지')."""
    where = {"$and": [{"doc_type": "forms"}, {"title": form_title}, {"section": part}]}
    found = get_collection().get(where=where, include=["documents", "metadatas"])
    return _pinned([SearchResult(id=i, text=d, metadata=m, score=1.0)
                    for i, d, m in zip(found["ids"], found["documents"], found["metadatas"])])


# --- 3. 작성 규칙 붙이기 ------------------------------------------------------------------------------
def with_rules(task: str, section_name: str, claim: ClaimType | None) -> str:
    """섹션 요청 뒤에 이 유형의 작성 규칙을 붙인다. 요청 맨 끝에 두어 긴 자료를 읽은 뒤에도 놓치지 않게 한다."""
    rules = claim.rules.get(section_name) if claim else None
    if not rules:
        return task
    lines = "\n".join(f"- {r}" for r in rules)
    return f"{task}\n\n이 소장의 청구 유형은 '{claim.name}'입니다. 다음 작성 규칙을 지키세요.\n{lines}"
