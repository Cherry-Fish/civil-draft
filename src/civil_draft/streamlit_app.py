"""Streamlit 화면(프로토타입): 사건 내용을 입력하면 소장 초안을 섹션별로 만들어 보여 준다.

실행:  uv run streamlit run src/civil_draft/streamlit_app.py
       → 브라우저에서 http://localhost:8501 을 연다.

Streamlit 동작 방식 (처음 보면 헷갈리는 부분)
- 버튼을 누르거나 입력을 바꿀 때마다 이 파일 전체가 '위에서부터 다시' 실행된다.
- 그래서 생성 결과처럼 남겨 둬야 하는 값은 st.session_state(브라우저 탭마다 따로 있는 저장 공간)에 넣는다.
  그러지 않으면 '파일로 받기' 버튼을 누르는 순간 다시 실행되면서 결과가 사라진다.
- 임베딩 모델은 get_model()이 한 번만 올린다(lru_cache). 파일이 다시 실행돼도 불러온 모듈은
  메모리에 남아 있어서 모델을 다시 올리지 않는다.
"""

import html
import time

import streamlit as st

from civil_draft.complaint import SECTIONS, assemble, generate_section
from civil_draft.rag.embedding import get_model
from civil_draft.rag.prompt import DOC_TYPE_LABELS

# 가상 사건 (scripts/draft_01_complaint.py와 같은 것)
EXAMPLE_CASE = """원고 이영희(1985. 4. 2.생, 서울특별시 종로구 가상로 12)는 2025. 1. 10. 피고 박민수에게 2,500만 원을 변제기 2025. 7. 10.로 정하여 빌려주었다.
원고는 그날 원고 명의 계좌에서 피고 명의 계좌로 2,500만 원을 이체하였고, 차용증은 쓰지 않았다.
피고는 2025. 6. 20. 원고에게 "7월 10일까지 꼭 갚겠다"는 문자메시지를 보냈으나, 변제기가 지나도록 갚지 않고 있다.
이자 약정은 없고, 원고와 피고는 모두 개인이다. 피고의 주소와 생년월일은 모른다."""

def show_text(text: str, *, small: bool = False) -> None:
    """줄바꿈·들여쓰기를 그대로 살려 보여 준다.

    - st.markdown: '1.'을 목록으로 바꾸고 줄을 합쳐 버린다("라는 판결을 구합니다"가 윗줄에 붙음).
    - st.code: 고정폭 글꼴이라 한글 간격이 벌어져 읽기 어렵다.
    그래서 'white-space: pre-wrap'(줄바꿈·공백 유지, 긴 줄은 자동 줄바꿈) 상자에 넣는다.
    html.escape: LLM이 만든 글을 HTML로 넣으므로, 글 속 <, > 같은 문자가 태그로 해석되지 않게 바꿔 둔다.
    줄바꿈을 <br>로 바꾸는 이유: 빈 줄이 있으면 markdown이 HTML 상자가 거기서 끝났다고 보고
      나머지를 다시 목록으로 바꿔 버린다(실제로 소장 전체 보기에서 그렇게 깨졌다).
    """
    size = "font-size:0.85em; opacity:0.75;" if small else ""
    body = html.escape(text).replace("\n", "<br>")
    st.markdown(
        f'<div style="white-space:pre-wrap; line-height:1.7; padding:0.75rem 1rem; '
        f'border:1px solid rgba(128,128,128,0.3); border-radius:0.5rem; {size}">{body}</div>',
        unsafe_allow_html=True,
    )


st.set_page_config(page_title="민사 소장 초안", page_icon="⚖️", layout="wide")
st.title("민사 소장 초안 작성")
st.caption(
    "사건 내용을 입력하면 서식·법령·판례를 검색해 당사자 → 청구취지 → 청구원인 → 입증방법 순서로 초안을 만듭니다."
)
st.warning("개발 중인 프로그램입니다. 실제 개인정보 대신 가상의 사건만 입력하세요. 초안은 법률 검토 없이 제출하면 안 됩니다.")


# --- 입력 --------------------------------------------------------------------
def fill_example() -> None:
    # 버튼의 on_click으로 실행된다. 입력창이 그려지기 '전에' 값을 바꿔야 해서 콜백으로 처리한다.
    st.session_state.case = EXAMPLE_CASE


case = st.text_area(
    "사건 내용",
    key="case",
    height=180,
    placeholder="누가, 언제, 누구에게, 무엇을 했는지 / 가지고 있는 증거 / 모르는 정보(상대방 주소 등)를 적어 주세요.",
)
col_example, col_generate, _ = st.columns([1, 1, 4])
col_example.button("예시 사건 넣기", on_click=fill_example)
generate = col_generate.button("소장 초안 만들기", type="primary")

# --- 생성 --------------------------------------------------------------------
if generate:
    if not case.strip():
        st.warning("사건 내용을 입력해 주세요.")
    else:
        try:
            with st.spinner("임베딩 모델을 준비하는 중... (서버를 켠 뒤 처음 한 번만 수십 초)"):
                get_model()

            sections: dict[str, str] = {}
            sources: dict[str, list] = {}
            # st.status: 진행 상황을 접었다 펼 수 있는 상자로 보여 준다. 섹션마다 몇 초씩 걸리므로 멈춘 것처럼 보이지 않게 한다.
            with st.status("소장 초안을 작성하는 중...", expanded=True) as status:
                for section in SECTIONS:
                    status.update(label=f"{section.name} 작성 중...")
                    t = time.time()
                    text, results = generate_section(case, section, previous=sections)
                    sections[section.name] = text
                    sources[section.name] = results
                    st.write(f"✓ {section.name} ({time.time() - t:.1f}초)")
                status.update(label="소장 초안을 완성했습니다.", state="complete", expanded=False)

            st.session_state.draft = {"sections": sections, "sources": sources}
        except Exception as e:  # LLM 서버 연결 실패, 벡터 DB 없음 등. 화면이 깨지지 않고 이유를 보여 준다.
            st.error(f"초안을 만들지 못했습니다: {e}")

# --- 결과 --------------------------------------------------------------------
# 생성 버튼을 누른 실행이 아니어도(예: 파일 받기 버튼을 눌러 다시 실행될 때) session_state에 남은 결과를 다시 그린다.
draft = st.session_state.get("draft")
if draft:
    full_text = assemble(draft["sections"])
    left, right = st.columns(2, gap="large")

    with left:
        st.subheader("섹션별 결과와 근거")
        for name, text in draft["sections"].items():
            st.markdown(f"**{name}**")
            show_text(text)
            # 어떤 자료를 보고 썼는지 보여 준다. 결과가 이상하면 검색이 문제인지 생성이 문제인지 여기서 가를 수 있다.
            with st.expander(f"{name}: 참고한 자료 {len(draft['sources'][name])}개"):
                for r in draft["sources"][name]:
                    m = r.metadata
                    label = DOC_TYPE_LABELS.get(m["doc_type"], m["doc_type"])
                    st.markdown(f"`{r.score:.3f}` **[{label}]** {m['title']} / {m['section']}")
                    show_text(r.text, small=True)

    with right:
        st.subheader("소장 초안")
        show_text(full_text)
        st.download_button("텍스트 파일로 받기 (.txt)", data=full_text, file_name="소장_초안.txt", mime="text/plain")
