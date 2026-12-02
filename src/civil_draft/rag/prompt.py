"""프롬프트 조립: 검색 결과(참고 자료)와 사건 내용을 묶어 LLM에게 보낼 메시지를 만든다.

왜 필요한가?
- LLM은 우리 DB를 직접 볼 수 없다. 검색으로 찾은 자료를 '글로 붙여서' 함께 보내야만 참고한다.
  RAG의 'Augmented(보강)'가 바로 이 부분이다.
- 자료를 어떤 순서·표시로 붙이고 어떻게 쓰라고 지시하느냐에 따라 결과가 크게 달라진다.

메시지 구성
- system: 역할과 규칙 (모든 요청에 공통)
- user  : ① 참고 자료 → ② 사건 내용 → ③ 요청
          요청을 맨 끝에 두는 이유: 긴 자료를 읽은 뒤 '그래서 무엇을 할지'가 마지막에 있어야 놓치지 않는다.
"""

from civil_draft.rag.search import SearchResult

DOC_TYPE_LABELS = {"laws": "법령", "forms": "서식", "cases": "판례"}

_ROLE = "당신은 한국 민사소송 실무에 익숙한 소장 작성 보조자입니다.\n"

# 참고 자료를 다루는 규칙. 한 번에 생성할 때(SYSTEM)와 대화할 때(CHAT_SYSTEM) 똑같이 쓴다.
_RAG_RULES = (
    "- '참고 자료'가 있으면 서식의 형식과 법령·판례의 법리를 따르세요.\n"
    # 참고 자료에는 다른 사건(예: 가상 판례의 홍길동)의 이름·금액이 들어 있다. 그대로 옮겨 쓰는 실수를 막는다.
    "- 서식의 괄호 부분은 '사건 내용'으로 채우세요. 참고 자료에 나오는 사람 이름·금액·날짜는 "
    "다른 사건의 것이므로 옮겨 쓰지 마세요.\n"
    "- 사건 내용에 없는 사실은 지어내지 마세요."
)

# 한 번에 한 항목을 생성할 때: 설명 없이 문안만
SYSTEM = _ROLE + "- 요청받은 항목만 법원 제출 문서의 문체로 작성하고, 설명이나 조언은 덧붙이지 마세요.\n" + _RAG_RULES

# 소장을 섹션별로 생성할 때: SYSTEM 규칙 + 문서로 합치기 위한 규칙
DRAFT_SYSTEM = SYSTEM + (
    "\n- 사건 내용에 없는 정보(주소, 생년월일, 증거 등)는 지어내지 말고 서식처럼 괄호로 남기세요. 예: (주소)"
    # 섹션 제목은 프로그램이 조립할 때 붙인다. 모델이 붙이면 제목이 두 번 나온다.
    # 마크다운(**굵게**)은 대화 화면에서는 보기 좋지만 법원 제출 문서에는 들어가면 안 된다.
    "\n- 항목 제목(예: '청구취지')과 마크다운 기호(**, # 등)는 쓰지 말고 본문만 쓰세요."
)

# 대화할 때: 소장 문안도 쓰고 질문에도 답한다. 설명할 때는 근거 자료 번호를 밝혀 확인할 수 있게 한다.
CHAT_SYSTEM = (
    _ROLE
    + "- 소장 항목을 요청받으면 법원 제출 문서의 문체로 작성하고, 질문에는 간결하게 답하세요.\n"
    + "- 질문에 답할 때는 근거가 된 참고 자료를 [자료 n]처럼 밝히세요. 소장 문안 안에는 자료 번호를 넣지 마세요.\n"
    # 실제로 '민법 제464조(지연의 책임)', '민법 제453조(대여)'처럼 없는 조문을 지어낸 적이 있다(이행지체는 제387조,
    # 소비대차는 제598조). 법률 도구에서 틀린 조문은 가장 위험한 오류라서 따로 규칙을 둔다.
    + "- 법령의 조문 번호와 내용은 '참고 자료'에 있는 것만 쓰세요. 참고 자료에 없는 조문은 추측하지 말고 "
    "'참고 자료에서 확인되지 않는다'고 말하세요.\n"
    + _RAG_RULES
)


def format_context(results: list[SearchResult]) -> str:
    """검색 결과를 번호와 종류를 붙인 참고 자료 묶음으로 만든다.

    청크 원문 첫 줄에 이미 '[문서 제목] 소제목'이 들어 있어서 출처가 함께 전달된다.
    번호를 붙여 두면 나중에 '어느 자료를 근거로 했는지' 묻거나 확인하기 쉽다.
    """
    blocks = []
    for n, r in enumerate(results, start=1):
        label = DOC_TYPE_LABELS.get(r.metadata.get("doc_type"), "자료")
        blocks.append(f"[자료 {n} · {label}]\n{r.text}")
    return "\n\n".join(blocks)


def build_messages(
    case: str,
    task: str,
    results: list[SearchResult],
    *,
    previous: dict[str, str] | None = None,
    system: str = SYSTEM,
) -> list[dict]:
    """chat()에 바로 넘길 메시지 목록을 만든다. results가 비어 있으면 RAG 없는 프롬프트가 된다.

    previous: 앞에서 이미 작성한 섹션 {섹션 이름: 본문}. 함께 보내면 뒤 섹션이 앞 섹션과
      금액·날짜·증거 번호를 맞춰 쓴다(예: 청구원인의 결론 금액 = 청구취지 금액).
    """
    parts = []
    if results:
        parts.append(f"# 참고 자료\n{format_context(results)}")
    parts.append(f"# 사건 내용\n{case}")
    if previous:
        written = "\n\n".join(f"[{name}]\n{text}" for name, text in previous.items())
        parts.append(f"# 이미 작성한 부분 (내용을 맞추기 위한 것이므로 다시 쓰지 마세요)\n{written}")
    parts.append(f"# 요청\n{task}")
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": "\n\n".join(parts)},
    ]


def build_chat_messages(
    history: list[dict],
    user_input: str,
    results: list[SearchResult],
    *,
    context: dict[str, str] | None = None,
) -> list[dict]:
    """대화용 메시지 목록을 만든다.

    history: 지금까지의 대화(user/assistant). 참고 자료 없이 원래 주고받은 말만 들어 있다.
    참고 자료는 '이번 메시지'에만 붙인다. 지난 자료까지 매번 다시 보내면 대화가 길어질수록
    메시지가 불어나고, 지난 질문용 자료가 이번 답을 흐릴 수 있기 때문이다.
    context: {제목: 내용}. 예) {"현재 사건 정리": ..., "현재 초안": ...}
      "청구취지에 왜 12%가 있어?"처럼 지금 초안에 대해 묻는 질문에 답하려면 초안을 함께 보여 줘야 한다.
    """
    parts = []
    if results:
        parts.append(f"# 참고 자료\n{format_context(results)}")
    for title, text in (context or {}).items():
        if text:
            parts.append(f"# {title}\n{text}")
    content = "\n\n".join(parts + [f"# 사용자 메시지\n{user_input}"]) if parts else user_input
    return [{"role": "system", "content": CHAT_SYSTEM}, *history, {"role": "user", "content": content}]
