"""대화 관리 (Chat 서버의 핵심): 사용자 메시지마다 의도를 판단하고, 알맞은 처리를 한다.

왜 필요한가?
- 사용자는 "친구한테 돈을 빌려줬는데 안 갚아요"처럼 편하게 말한다. 소장에 필요한 정보를 한 번에 다 주지 않고,
  중간에 질문도 하고, 초안을 본 뒤 고쳐 달라고도 한다.
- 그래서 메시지마다 ① 무엇을 원하는지(의도)를 판단하고 ② 대화 내내 쌓이는 상태(사건 정리, 초안)를 이어서 쓴다.

메시지 하나의 처리 순서 (handle)
1. 의도 판단(classify): case(사건 설명) / draft(초안 요청) / revise(수정 요청) / question(질문)
2. 새 사실이 있으면 사건 정리 갱신(update_summary). 빠진 정보 목록도 함께 받는다.
3. 의도별 처리: 되묻기 / 초안 만들기 / 섹션 고치기 / 질문에 답하기
4. 답 메시지를 돌려준다. 화면은 그것을 보여 주기만 한다.

화면(Streamlit)과 터미널 스크립트가 이 모듈을 함께 쓴다. 나중에 FastAPI로 옮길 때도 이 파일은 그대로 쓴다.
"""

import json
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable

from civil_draft.complaint import SECTIONS, assemble, clean_section, generate_section, retrieve
from civil_draft.llm import chat
from civil_draft.rag.prompt import DRAFT_SYSTEM, build_chat_messages, build_messages
from civil_draft.rag.query import legal_terms
from civil_draft.rag.search import SearchResult, search
from civil_draft.rag.store import get_collection

SECTION_NAMES = [s.name for s in SECTIONS]
INTENTS = {"case", "draft", "revise", "question"}

GREETING = (
    "안녕하세요. 민사 소장 초안 작성을 돕겠습니다.\n\n"
    "- 어떤 일이 있었는지 **편하게 말씀해 주세요.** 필요한 정보는 제가 여쭤보겠습니다.\n"
    # 굵게 표시는 따옴표 안쪽에 둔다. **"…"**라고 처럼 닫는 ** 앞이 따옴표, 뒤가 글자면 markdown이 굵게로 읽지 않는다.
    "- 정보가 모이면 \"**초안 만들어 줘**\"라고 하세요.\n"
    "- 초안을 고치거나(\"청구원인을 더 자세히 써 줘\") 궁금한 점을 물어볼 수도 있습니다(\"12%는 왜 붙어요?\").\n\n"
    "개발 중인 프로그램입니다. 실제 개인정보 대신 가상의 사건으로 시험해 주세요."
)


@dataclass
class Conversation:
    """대화 하나의 상태. 화면에서는 st.session_state에 통째로 넣어 둔다."""

    # 화면에 보이는 대화. {"role": "user"|"assistant", "content": 글, "block": 줄바꿈을 살려 보여 줄 글(선택),
    #                      "sources": 근거 자료(선택), "intent": 판단한 의도(선택)}
    messages: list[dict] = field(default_factory=list)
    case_summary: str = ""  # 지금까지 알게 된 사건 사실 정리
    draft: dict[str, str] = field(default_factory=dict)  # 섹션 이름 → 본문
    sources: dict[str, list[SearchResult]] = field(default_factory=dict)  # 섹션별 참고 자료
    # 도우미가 제안한 새 본문(섹션 이름 → 글). 편집기 화면(propose_edits=True)에서만 쓴다.
    # 사용자가 [반영]을 눌러야 draft로 옮겨진다(accept_proposal).
    proposals: dict[str, str] = field(default_factory=dict)


def new_conversation() -> Conversation:
    return Conversation(messages=[{"role": "assistant", "content": GREETING}])


@dataclass
class Route:
    intent: str
    section: str | None
    has_new_facts: bool


# --- 1. 의도 판단 ---------------------------------------------------------------------------
# 규칙(키워드)으로 나누면 "초안에 주소 넣어 줘"(수정)와 "주소는 서울이에요"(사실) 같은 차이를 놓친다.
# 그래서 LLM에게 JSON으로 분류하게 한다. 형식이 틀려도 프로그램이 멈추지 않게 읽기에 실패하면 '질문'으로 본다.
ROUTER_SYSTEM = """당신은 민사 소장 작성 도우미의 요청 분류기입니다. 사용자의 메시지를 보고 아래 형식의 JSON 하나만 출력하세요. 다른 말은 쓰지 마세요.
{"intent": "case|draft|revise|question", "section": "당사자|청구취지|청구원인|입증방법|null", "has_new_facts": true|false}

intent
- case: 사건 사실(누가, 언제, 얼마, 증거 등)을 알려 주는 메시지. 도우미의 질문에 대한 대답도 포함
- draft: 소장(초안)을 새로 만들어 달라는 요청. 사건 사실을 말하면서 초안을 요청해도 draft(이때 has_new_facts는 true)
- revise: 이미 만든 초안의 일부를 고치거나 더하거나 빼 달라는 요청.
  초안이 있을 때 새 사실(예: 피고 주소)을 알려 주면, 그 사실이 들어갈 섹션을 고치는 revise로 분류
- question: 법률·절차·초안 내용에 대한 질문, 인사 등 그 밖의 말
section: revise일 때 고칠 섹션. 주소·이름·생년월일은 당사자, 금액·이율·기간은 청구취지, 사실관계는 청구원인, 증거는 입증방법. 모르면 null
has_new_facts: 메시지에 사건에 관한 새 사실이 들어 있으면 true"""


def _parse_json(text: str) -> dict | None:
    """모델 답에서 JSON 부분만 꺼내 읽는다. 앞뒤에 설명이나 ```json 표시가 붙어 와도 읽을 수 있게 한다."""
    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def classify(conv: Conversation, user_input: str) -> Route:
    last_assistant = next((m["content"] for m in reversed(conv.messages) if m["role"] == "assistant"), "")
    has_draft = any(conv.draft.values())  # 편집기에서 빈 섹션만 있는 경우는 초안이 없는 것으로 본다.
    user = (
        f"초안 있음: {'예' if has_draft else '아니오'}\n"
        f"도우미의 직전 말: {last_assistant[:300]}\n"
        f"사용자 메시지: {user_input}"
    )
    data = _parse_json(chat([{"role": "system", "content": ROUTER_SYSTEM}, {"role": "user", "content": user}],
                            temperature=0, max_tokens=150)) or {}
    intent = data.get("intent") if data.get("intent") in INTENTS else "question"
    section = data.get("section") if data.get("section") in SECTION_NAMES else None
    route = Route(intent, section, bool(data.get("has_new_facts")))

    # 상태에 맞지 않는 판단을 바로잡는다.
    if route.intent == "revise" and not has_draft:  # 고칠 초안이 아직 없다.
        route.intent = "case" if route.has_new_facts else "question"
    if route.intent == "case" and has_draft and route.section:  # 초안이 있는데 새 사실 → 그 섹션 고치기
        route.intent = "revise"
    return route


# --- 2. 사건 정리 ---------------------------------------------------------------------------
SUMMARY_SYSTEM = """당신은 민사 소장 작성을 위해 사건 정보를 정리하는 도우미입니다.
'기존 정리'에 '새 메시지'의 사실을 더해 갱신한 정리와, 소장을 쓰는 데 아직 모르는 정보를 아래 형식의 JSON 하나로만 출력하세요.
{"summary": "...", "missing": ["...", "..."]}

summary: 아래 항목을 한 줄씩 쓰고, 모르는 항목은 '모름'이라고 쓰세요.
사건 종류:
원고: (이름, 생년월일, 주소)
피고: (이름, 생년월일, 주소)
사실관계: (날짜 순서대로)
청구 금액:
증거:
그 밖의 사항:
- 사용자가 말하지 않은 사실을 지어내지 마세요. 날짜는 '2025. 1. 10.', 금액은 '2,500만 원'처럼 쓰세요.
- 사용자가 자기 이야기를 하면 사용자가 원고입니다.
missing: 소장에 꼭 필요한데 아직 모르는 정보. 중요한 것부터 최대 3개. 없으면 []
- 법정이율(민법 연 5%, 소송촉진법 연 12%)처럼 법으로 정해진 것은 묻지 마세요. 이자 약정이 있었는지만 확인하면 됩니다."""


def update_summary(conv: Conversation, user_input: str) -> list[str]:
    """사건 정리를 갱신하고, 아직 모르는 정보 목록을 돌려준다."""
    user = f"# 기존 정리\n{conv.case_summary or '(없음)'}\n\n# 새 메시지\n{user_input}"
    data = _parse_json(chat([{"role": "system", "content": SUMMARY_SYSTEM}, {"role": "user", "content": user}],
                            temperature=0, max_tokens=800))
    if not data or not isinstance(data.get("summary"), str):
        # 정리에 실패해도 사실을 잃지 않도록 원문을 덧붙여 둔다.
        conv.case_summary = f"{conv.case_summary}\n{user_input}".strip()
        return []
    conv.case_summary = data["summary"].strip()
    missing = data.get("missing") or []
    return [str(m) for m in missing][:3] if isinstance(missing, list) else []


# --- 3. 의도별 처리 -------------------------------------------------------------------------
def _ask_missing(missing: list[str]) -> dict:
    if not missing:
        text = "소장을 쓸 정보가 모였습니다. \"**초안 만들어 줘**\"라고 하시면 바로 만들겠습니다."
    else:
        questions = "\n".join(f"{i}. {m}" for i, m in enumerate(missing, start=1))
        text = (
            "사건 내용을 정리했습니다.\n\n"
            f"소장을 쓰려면 다음을 더 알려 주세요.\n{questions}\n\n"
            "모르는 것은 비워 둔 채로 초안을 만들 수도 있습니다. 그럴 땐 \"**초안 만들어 줘**\"라고 하세요."
        )
    return {"role": "assistant", "content": text}


def _eul(word: str) -> str:
    """받침이 있으면 '을', 없으면 '를'. ('청구원인을', '당사자를')

    한글 음절은 유니코드에서 (초성×21 + 중성)×28 + 종성 순서로 놓여 있어, 28로 나눈 나머지가 0이면 받침이 없다.
    """
    last = word[-1]
    has_final = "가" <= last <= "힣" and (ord(last) - ord("가")) % 28 != 0
    return word + ("을" if has_final else "를")


def _placeholders(text: str) -> list[str]:
    """초안에 비워 둔 곳 '(주소)' '(생년월일)' 등을 찾는다. 사용자에게 무엇을 더 알려 주면 되는지 안내하려고."""
    return sorted(set(re.findall(r"\(([가-힣]{2,6})\)", text)))


# --- 인용 검증 --------------------------------------------------------------------------------
# LLM이 그럴듯하지만 없는 조문을 지어내는 일이 실제로 있었다('민법 제464조(지연의 책임)').
# 프롬프트 규칙만으로는 막을 수 없으므로, 답에 나온 '법령명 제N조'를 우리 법령 DB와 맞춰 보고
# DB에 없는 조문이면 경고를 붙인다. (DB에 없다고 꼭 틀린 것은 아니지만, 확인되지 않았다는 사실은 알려야 한다.)
# 답에 쓰인 이름(띄어쓰기를 뺀 것) → DB에 저장된 법령 이름
LAW_NAMES = {
    "민법": "민법",
    "민사소송법": "민사소송법",
    "소송촉진법": "소송촉진 등에 관한 특례법",
    "소송촉진등에관한특례법": "소송촉진 등에 관한 특례법",
}
CITATION = re.compile(r"(민사소송법|민법|소송촉진\s*등에\s*관한\s*특례법|소송촉진법)\s*제\s*(\d+)\s*조")


@lru_cache(maxsize=1)
def _known_articles() -> frozenset[tuple[str, str]]:
    """벡터 DB에 들어 있는 법령 조문 (법령명, 조 번호) 목록. 예) ("민법", "379")"""
    found = get_collection().get(where={"doc_type": "laws"}, include=["metadatas"])
    known = set()
    for meta in found["metadatas"]:
        match = re.match(r"(.*?)\s*제(\d+)조", meta["section"])  # "민법 제379조(법정이율)"
        if match:
            known.add((match.group(1).strip(), match.group(2)))
    return frozenset(known)


def unverified_citations(text: str) -> list[str]:
    """글에 나온 조문 중 우리 법령 DB에 없는 것을 '민법 제464조' 형태로 돌려준다."""
    missing = []
    for name, number in CITATION.findall(text):
        law = LAW_NAMES[re.sub(r"\s+", "", name)]
        label = f"{law} 제{number}조"
        if (law, number) not in _known_articles() and label not in missing:
            missing.append(label)
    return missing


def _citation_warning(text: str) -> str:
    missing = unverified_citations(text)
    if not missing:
        return ""
    return (
        f"\n\n> ⚠ 참고 자료에 없는 조문이 나왔습니다: {', '.join(missing)}. "
        "실제 조문과 다를 수 있으니 국가법령정보센터(law.go.kr)에서 확인하세요."
    )


def _make_draft(conv: Conversation, progress: Callable[[str], None], propose: bool = False) -> dict:
    if not conv.case_summary:
        return {"role": "assistant", "content": "먼저 어떤 일이 있었는지 알려 주세요. 사건 내용을 바탕으로 초안을 만듭니다."}
    draft: dict[str, str] = {}
    sources: dict[str, list[SearchResult]] = {}
    for section in SECTIONS:
        progress(f"{section.name} 작성 중...")
        text, results = generate_section(conv.case_summary, section, previous=draft)
        draft[section.name] = text
        sources[section.name] = results
    conv.sources = sources

    if propose and any(conv.draft.values()):
        # 이미 문서가 있으면(사용자가 직접 고쳤을 수 있다) 덮어쓰지 않고 섹션별 수정안으로 둔다.
        conv.proposals = {name: text for name, text in draft.items() if text != conv.draft.get(name)}
        return {
            "role": "assistant",
            "content": "새 초안을 섹션별 **수정안**으로 문서에 표시했습니다. 반영할 섹션을 골라 주세요."
            + _citation_warning(assemble(draft)),
        }
    conv.draft = draft
    conv.proposals = {}

    text = "소장 초안을 만들었습니다."
    holes = _placeholders(assemble(draft))
    if holes:
        text += f"\n\n비워 둔 곳: {', '.join(f'({h})' for h in holes)} — 알려 주시면 채워 넣겠습니다."
    text += "\n\n고칠 곳이 있으면 말씀해 주세요. 예) \"청구원인을 더 자세히 써 줘\", \"12%는 왜 붙어요?\""
    return {"role": "assistant", "content": text + _citation_warning(assemble(draft))}


def _revise(conv: Conversation, section_name: str | None, instruction: str, propose: bool = False) -> dict:
    if section_name is None:
        return {"role": "assistant",
                "content": f"어느 부분을 고칠까요? ({' / '.join(SECTION_NAMES)}) 섹션 이름을 넣어 다시 말씀해 주세요."}
    section = next(s for s in SECTIONS if s.name == section_name)
    results = retrieve(conv.case_summary, section)
    others = {name: text for name, text in conv.draft.items() if name != section_name}
    # 아직 반영하지 않은 수정안이 있으면 그것을 이어서 고친다("더 짧게" 같은 연속 요청을 위해).
    current = conv.proposals.get(section_name) or conv.draft.get(section_name, "")
    task = (
        f"아래 '현재 {section_name}'을 '수정 요청'에 맞게 고쳐 {section_name} 본문 전체를 다시 쓰세요. "
        "요청과 관계없는 부분은 그대로 두세요.\n\n"
        f"# 현재 {section_name}\n{current}\n\n# 수정 요청\n{instruction}"
    )
    messages = build_messages(conv.case_summary, task, results, previous=others, system=DRAFT_SYSTEM)
    new_text = clean_section(chat(messages), section_name)
    conv.sources[section_name] = results

    if propose:  # 편집기 화면: 바로 고치지 않고 수정안으로 둔다.
        conv.proposals[section_name] = new_text
        return {
            "role": "assistant",
            "content": f"**{section_name}** 수정안을 문서에 표시했습니다. 반영할지 골라 주세요."
            + _citation_warning(new_text),
        }
    conv.draft[section_name] = new_text
    return {
        "role": "assistant",
        "content": f"**{_eul(section_name)}** 고쳤습니다. 다른 부분도 바꿔야 하면 말씀해 주세요."
        + _citation_warning(conv.draft[section_name]),
        "block": conv.draft[section_name],
    }


def question_sources(question: str, case_summary: str = "") -> list[SearchResult]:
    """질문에 답할 때 쓸 참고 자료를 찾는다. 평가 스크립트(eval_01_retrieval.py)도 이 함수를 그대로 쓴다.

    검색어: 이번 질문 + 사건 종류. 예전처럼 최근 메시지 여러 개를 합쳤더니, 앞서 말한 주소 같은 사실이 섞여
    정작 질문과 관계있는 법령이 밀려났다. 이전 대화 맥락은 history로 LLM에게 따로 전달된다.
    """
    case_type = case_summary.splitlines()[0] if case_summary else ""
    query = f"{question}\n{case_type}".strip()
    # 질의 변환: "빌려줬는데"처럼 일상어로 물어도 '소비대차' 같은 법률 용어로 조문을 찾을 수 있게 용어를 뽑는다.
    terms = legal_terms(query)
    # 서식·판례 등 전체 검색: 원래 말 + 용어
    results = search(f"{query}\n{terms}" if terms else query, k=3)
    seen = {r.id for r in results}
    # 법령은 따로 5개를 보장하고, 법률 용어만으로 찾는다(일상어를 섞으면 조문 검색이 흐려진다).
    # 법률 질문에 맞는 조문 원문이 없으면 모델이 기억으로 조문을 지어낸다.
    # (3개일 때 "돈을 빌려줬는데 안 갚으면…"에 제598조(소비대차)가 빠지자 '제464조(소비대차)'를 지어냈다.)
    law_query = terms or query
    return results + [r for r in search(law_query, k=5, doc_type="laws") if r.id not in seen]


def _answer(conv: Conversation, user_input: str) -> dict:
    results = question_sources(user_input, conv.case_summary)
    # 이전 대화는 최근 6개만 보낸다. 길어질수록 느려지고, 오래된 말은 답에 별 도움이 되지 않는다.
    history = [{"role": m["role"], "content": m["content"]} for m in conv.messages[:-1]][-6:]
    context = {"현재 사건 정리": conv.case_summary, "현재 초안": assemble(conv.draft) if conv.draft else ""}
    messages = build_chat_messages(history, user_input, results, context=context)
    answer = chat(messages)

    # 검증 → 다시 쓰기: 참고 자료에 없는 조문이 나오면 그 조문을 빼고 한 번 더 쓰게 한다.
    # 그래도 남으면 경고를 붙인다. (두 번 이상 반복하지 않는다. 시간이 늘고, 더 나아진다는 보장도 없다.)
    bad = unverified_citations(answer)
    if bad:
        answer = chat(messages + [
            {"role": "assistant", "content": answer},
            {"role": "user", "content": f"방금 답에 참고 자료에 없는 조문({', '.join(bad)})이 있습니다. "
                                        "그 조문은 빼고, 참고 자료에 있는 조문만 근거로 다시 답하세요."},
        ])
    return {"role": "assistant", "content": answer + _citation_warning(answer), "sources": results}


# --- 4. 메시지 하나 처리 ---------------------------------------------------------------------
def handle(
    conv: Conversation,
    user_input: str,
    on_progress: Callable[[str], None] | None = None,
    *,
    propose_edits: bool = False,
) -> dict:
    """사용자 메시지 하나를 처리하고 도우미의 답을 돌려준다. conv(대화 상태)는 그 자리에서 갱신된다.

    on_progress: 진행 상황을 알릴 함수(선택). 화면은 "청구원인 작성 중..." 같은 표시에 쓴다.
    propose_edits: True면 초안을 바로 고치지 않고 conv.proposals에 수정안으로 둔다(편집기 화면).
      False(기본)면 바로 고친다(Streamlit 화면, 터미널).
    """
    progress = on_progress or (lambda _msg: None)

    progress("요청 파악 중...")
    route = classify(conv, user_input)
    conv.messages.append({"role": "user", "content": user_input})

    missing: list[str] = []
    if route.has_new_facts or route.intent == "case":
        progress("사건 내용 정리 중...")
        missing = update_summary(conv, user_input)

    if route.intent == "draft":
        reply = _make_draft(conv, progress, propose=propose_edits)
    elif route.intent == "revise":
        progress(f"{route.section or '초안'} 고치는 중...")
        reply = _revise(conv, route.section, user_input, propose=propose_edits)
    elif route.intent == "case":
        reply = _ask_missing(missing)
    else:
        progress("자료 찾는 중...")
        reply = _answer(conv, user_input)

    reply["intent"] = route.intent
    conv.messages.append(reply)
    return reply


# --- 5. 문서 직접 편집과 수정안 (편집기 화면) -------------------------------------------------
def edit_section(conv: Conversation, section_name: str, text: str) -> None:
    """사용자가 문서에서 직접 고친 글을 초안에 반영한다. 이후 도우미는 이 글을 기준으로 답하고 고친다."""
    if section_name not in SECTION_NAMES:
        raise ValueError(f"없는 섹션입니다: {section_name}")
    conv.draft[section_name] = text


def accept_proposal(conv: Conversation, section_name: str) -> bool:
    """수정안을 문서에 반영한다. 수정안이 없으면 False."""
    text = conv.proposals.pop(section_name, None)
    if text is None:
        return False
    conv.draft[section_name] = text
    return True


def reject_proposal(conv: Conversation, section_name: str) -> bool:
    """수정안을 버린다. 수정안이 없으면 False."""
    return conv.proposals.pop(section_name, None) is not None
