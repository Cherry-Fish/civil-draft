"""Streamlit 화면: 대화형 소장 도우미.

실행:  uv run streamlit run src/civil_draft/streamlit_app.py
       → 브라우저에서 http://localhost:8501 을 연다.

화면 구성
- 왼쪽: 대화. 사건 설명, 초안 요청, 수정 요청, 질문을 자유롭게 한다.
- 오른쪽: 사건 정리, 현재 초안, 내려받기, 섹션별 근거 자료, 새 사건 시작.
'무엇을 할지'는 assistant.py가 정하고, 이 파일은 '보여 주기'만 한다.

Streamlit 동작 방식 (처음 보면 헷갈리는 부분)
- 입력할 때마다 이 파일 전체가 '위에서부터 다시' 실행된다.
- 그래서 대화 상태(Conversation)를 st.session_state(브라우저 탭마다 따로 있는 저장 공간)에 넣어 두고 매번 꺼내 쓴다.
- 메시지를 처리한 뒤 st.rerun()으로 화면을 한 번 더 그린다. 그래야 오른쪽 초안 패널도 곧바로 새 내용이 된다.
- 임베딩 모델은 get_model()이 한 번만 올린다(lru_cache). 다시 실행돼도 다시 올리지 않는다.
"""

import html

import streamlit as st

from civil_draft.assistant import handle, new_conversation
from civil_draft.complaint import assemble
from civil_draft.rag.embedding import get_model
from civil_draft.rag.prompt import DOC_TYPE_LABELS
from civil_draft.rag.search import SearchResult

# 처음 온 사용자가 무엇을 입력할지 몰라 막히지 않도록 예시 버튼을 둔다. (가상 사건)
EXAMPLES = {
    "돈을 빌려줬는데 안 갚아요": "친구한테 돈을 빌려줬는데 안 갚아요. 소송하고 싶어요.",
    "예시 사건으로 바로 초안 만들기": (
        "원고 이영희(1985. 4. 2.생, 서울특별시 종로구 가상로 12)는 2025. 1. 10. 피고 박민수에게 2,500만 원을 "
        "변제기 2025. 7. 10.로 정하여 빌려주었습니다. 계좌로 이체했고 차용증은 쓰지 않았습니다. "
        "피고는 2025. 6. 20. \"7월 10일까지 꼭 갚겠다\"는 문자메시지를 보냈지만 갚지 않고 있습니다. "
        "이자 약정은 없고 둘 다 개인입니다. 피고의 주소와 생년월일은 모릅니다. 소장 초안 만들어 주세요."
    ),
}


def show_text(text: str, *, small: bool = False) -> None:
    """줄바꿈·들여쓰기를 그대로 살려 보여 준다.

    - st.markdown: '1.'을 목록으로 바꾸고 줄을 합쳐 버린다("라는 판결을 구합니다"가 윗줄에 붙음).
    - st.code: 고정폭 글꼴이라 한글 간격이 벌어져 읽기 어렵다.
    그래서 'white-space: pre-wrap'(줄바꿈·공백 유지, 긴 줄은 자동 줄바꿈) 상자에 넣는다.
    html.escape: LLM이 만든 글을 HTML로 넣으므로, 글 속 <, > 같은 문자가 태그로 해석되지 않게 바꿔 둔다.
    줄바꿈을 <br>로 바꾸는 이유: 빈 줄이 있으면 markdown이 HTML 상자가 거기서 끝났다고 보고
      나머지를 다시 목록으로 바꿔 버린다.
    """
    size = "font-size:0.85em; opacity:0.75;" if small else ""
    body = html.escape(text).replace("\n", "<br>")
    st.markdown(
        f'<div style="white-space:pre-wrap; line-height:1.7; padding:0.75rem 1rem; '
        f'border:1px solid rgba(128,128,128,0.3); border-radius:0.5rem; {size}">{body}</div>',
        unsafe_allow_html=True,
    )


def show_sources(results: list[SearchResult]) -> None:
    """근거 자료 목록. 답이 이상할 때 '검색이 문제인지, 생성이 문제인지' 여기서 가를 수 있다."""
    for n, r in enumerate(results, start=1):
        m = r.metadata
        label = DOC_TYPE_LABELS.get(m["doc_type"], m["doc_type"])
        st.markdown(f"[자료 {n}] `{r.score:.3f}` **[{label}]** {m['title']} / {m['section']}")
        show_text(r.text, small=True)


def start_new_case() -> None:
    st.session_state.conv = new_conversation()


st.set_page_config(page_title="민사 소장 도우미", page_icon="⚖️", layout="wide")
if "conv" not in st.session_state:
    st.session_state.conv = new_conversation()
conv = st.session_state.conv

st.title("민사 소장 초안 도우미")
st.caption(
    "대화로 사건을 알려 주면 법령·서식·판례를 찾아 소장 초안을 만들고, 대화로 고칠 수 있습니다. "
    "개발 중이므로 가상의 사건만 입력하세요. 초안은 법률 검토 없이 제출하면 안 됩니다."
)

chat_col, doc_col = st.columns([3, 2], gap="large")

# --- 왼쪽: 대화 --------------------------------------------------------------------------
with chat_col:
    for m in conv.messages:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("block"):  # 고친 섹션 본문처럼 줄바꿈을 살려야 하는 글
                show_text(m["block"])
            if m.get("sources"):
                with st.expander(f"근거 자료 {len(m['sources'])}개"):
                    show_sources(m["sources"])

    if len(conv.messages) == 1:  # 인사말만 있을 때(처음)만 예시 버튼을 보여 준다.
        st.caption("이렇게 시작해 볼 수 있습니다")
        for label, text in EXAMPLES.items():
            # on_click: 버튼을 누르면 다음 실행 때 이 글을 입력한 것처럼 처리하도록 넣어 둔다.
            st.button(label, on_click=lambda t=text: st.session_state.update(pending=t))

prompt = st.chat_input("사건 내용, 요청, 질문을 자유롭게 입력하세요")
user_input = prompt or st.session_state.pop("pending", None)

if user_input:
    with chat_col:
        with st.chat_message("user"):
            st.markdown(user_input)
        with st.chat_message("assistant"):
            # 초안 만들기는 10초쯤 걸린다. 멈춘 것처럼 보이지 않게 "청구원인 작성 중..."처럼 진행 상황을 보여 준다.
            with st.status("생각 중...", expanded=False) as status:
                try:
                    status.update(label="검색 모델 준비 중... (서버를 켠 뒤 처음 한 번만 수십 초)")
                    get_model()
                    handle(conv, user_input, on_progress=lambda msg: status.update(label=msg))
                    status.update(label="완료", state="complete")
                except Exception as e:  # LLM 서버 연결 실패 등. 화면이 깨지지 않고 이유를 대화에 남긴다.
                    if not conv.messages or conv.messages[-1].get("content") != user_input:
                        conv.messages.append({"role": "user", "content": user_input})
                    conv.messages.append({"role": "assistant", "content": f"처리하지 못했습니다: {e}"})
    st.rerun()

# --- 오른쪽: 사건 정리와 초안 --------------------------------------------------------------
with doc_col:
    st.subheader("사건 정리")
    show_text(conv.case_summary or "아직 없습니다. 대화창에 어떤 일이 있었는지 말씀해 주세요.")

    st.subheader("소장 초안")
    if conv.draft:
        full_text = assemble(conv.draft)
        show_text(full_text)
        st.download_button("텍스트 파일로 받기 (.txt)", data=full_text, file_name="소장_초안.txt", mime="text/plain")
        with st.expander("섹션별 근거 자료"):
            for name, results in conv.sources.items():
                st.markdown(f"#### {name}")
                show_sources(results)
    else:
        st.caption("정보가 모이면 \"초안 만들어 줘\"라고 해 보세요.")

    st.divider()
    st.button("새 사건 시작", on_click=start_new_case)
