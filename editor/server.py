"""문서 편집기 화면의 서버 (FastAPI).

실행:  uv run python editor/server.py   → 브라우저에서 http://localhost:8000
       (Streamlit 화면(8501)과 동시에 켜지 않는다. 둘 다 임베딩 모델을 올려 메모리가 부족해진다.)

하는 일
- /api/...  화면(브라우저의 JavaScript)이 부르는 API: 대화 보내기, 문서 섹션 저장, 수정안 반영·취소
- /         editor/static/ 의 화면 파일(index.html, app.js, style.css)을 내준다

왜 Streamlit이 아니라 FastAPI인가?
- Streamlit은 입력할 때마다 파일 전체를 다시 실행한다. 문서 편집기는 커서 위치와 입력 중인 글을
  계속 유지해야 해서 맞지 않는다.
- FastAPI는 '요청 하나 → 응답 하나'만 처리한다. 화면은 브라우저가 그리고, 필요할 때만 서버에 묻는다.

기능 코드(assistant.py 등)는 Streamlit 화면과 같은 것을 쓴다. 이 파일은 그것을 HTTP로 감싸기만 한다.
"""

import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from civil_draft.assistant import (
    SECTION_NAMES,
    Conversation,
    accept_proposal,
    edit_section,
    handle,
    current_claim,
    new_conversation,
    reject_proposal,
    set_claim_type,
)
from civil_draft.claims import CLAIM_TYPES
from civil_draft.rag.embedding import get_model
from civil_draft.rag.prompt import DOC_TYPE_LABELS
from civil_draft.rag.search import SearchResult

STATIC_DIR = Path(__file__).parent / "static"

# 대화 상태 저장소 {세션 ID: Conversation}. 서버 메모리에만 있으므로 서버를 끄면 사라진다.
# 브라우저 탭마다 세션 ID가 하나씩 생긴다.
SESSIONS: dict[str, Conversation] = {}


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # 서버를 켤 때 임베딩 모델을 미리 올린다. 그래야 첫 메시지에서 수십 초를 기다리지 않는다.
    get_model()
    yield


app = FastAPI(title="민사 소장 편집기", lifespan=lifespan)


# --- 요청 본문의 모양 (pydantic이 JSON을 검사해 준다) --------------------------------------------
class MessageIn(BaseModel):
    text: str


class SectionIn(BaseModel):
    text: str


class ClaimIn(BaseModel):
    key: str | None  # None이면 '자동'(LLM이 고름)


# --- 상태 → JSON --------------------------------------------------------------------------------
# 검색 결과(SearchResult) 같은 파이썬 객체는 그대로 보낼 수 없어서, 화면에 필요한 값만 골라 dict로 바꾼다.
def _source(r: SearchResult) -> dict:
    m = r.metadata
    label = DOC_TYPE_LABELS.get(m["doc_type"], m["doc_type"])
    # 청구 유형에 정해 둔 자료(claims.py)는 검색한 것이 아니라 유사도 점수가 없다. 화면에 '유형 지정'으로 보인다.
    score = None if m.get("pinned") else round(r.score, 3)
    return {"label": f"[{label}] {m['title']} / {m['section']}", "score": score, "text": r.text}


def _message(m: dict) -> dict:
    return {
        "role": m["role"],
        "content": m["content"],
        "intent": m.get("intent"),
        "sources": [_source(r) for r in m.get("sources", [])],
    }


def _state(sid: str, conv: Conversation) -> dict:
    """화면을 그리는 데 필요한 모든 것: 대화, 사건 정리, 청구 유형, 섹션별 본문·수정안·근거."""
    claim = current_claim(conv)
    return {
        "session_id": sid,
        "messages": [_message(m) for m in conv.messages],
        "case_summary": conv.case_summary,
        # 청구 유형(claims.py): 지금 정해진 유형과 이유, 사용자가 직접 골랐는지, 고를 수 있는 목록
        "claim": {
            "key": claim.key if claim else None,
            "name": claim.name if claim else None,
            "reason": conv.claim_reason,
            "by_user": conv.claim_by_user,
        },
        "claim_types": [{"key": c.key, "name": c.name} for c in CLAIM_TYPES],
        "sections": [
            {
                "name": name,
                "text": conv.draft.get(name, ""),
                "proposal": conv.proposals.get(name),
                "sources": [_source(r) for r in conv.sources.get(name, [])],
                # 생성 후 검증 결과(verify.py): 본문과 수정안 각각의 '확인이 필요한 곳'
                "warnings": conv.warnings.get(name, []),
                "proposal_warnings": conv.proposal_warnings.get(name, []),
            }
            for name in SECTION_NAMES
        ],
    }


def _get(sid: str) -> Conversation:
    conv = SESSIONS.get(sid)
    if conv is None:
        raise HTTPException(404, "대화를 찾을 수 없습니다. 서버를 다시 켰다면 새 사건으로 시작해 주세요.")
    return conv


# --- API ---------------------------------------------------------------------------------------
@app.post("/api/sessions")
def create_session() -> dict:
    sid = uuid.uuid4().hex
    SESSIONS[sid] = new_conversation()
    return _state(sid, SESSIONS[sid])


@app.get("/api/sessions/{sid}")
def get_session(sid: str) -> dict:
    return _state(sid, _get(sid))


@app.post("/api/sessions/{sid}/messages")
def post_message(sid: str, body: MessageIn) -> dict:
    """메시지 하나를 처리한다. 초안 만들기는 10초쯤 걸린다.

    async가 아닌 보통 def로 두면 FastAPI가 별도 스레드에서 실행한다. 그래서 처리하는 동안에도
    다른 요청(섹션 저장 등)을 받을 수 있다.
    propose_edits=True: 도우미의 수정은 바로 반영하지 않고 수정안으로 둔다(사용자가 [반영]을 눌러야 적용).
    """
    conv = _get(sid)
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "메시지가 비어 있습니다.")
    try:
        handle(conv, text, propose_edits=True)
    except Exception as e:  # LLM 서버 연결 실패 등. 화면이 멈추지 않게 이유를 대화에 남긴다.
        if not conv.messages or conv.messages[-1].get("content") != text:
            conv.messages.append({"role": "user", "content": text})
        conv.messages.append({"role": "assistant", "content": f"처리하지 못했습니다: {e}"})
    return _state(sid, conv)


@app.put("/api/sessions/{sid}/sections/{name}")
def put_section(sid: str, name: str, body: SectionIn) -> dict:
    """사용자가 문서에서 직접 고친 섹션을 저장한다. 입력 중인 화면을 다시 그리지 않도록 짧게 답한다."""
    conv = _get(sid)
    try:
        edit_section(conv, name, body.text)
    except ValueError as e:
        raise HTTPException(404, str(e)) from None
    return {"ok": True}


@app.put("/api/sessions/{sid}/claim_type")
def put_claim_type(sid: str, body: ClaimIn) -> dict:
    """사용자가 청구 유형을 직접 고른다. 문서는 바로 바꾸지 않고, 다시 만들라고 하면 그 유형으로 쓴다."""
    conv = _get(sid)
    try:
        set_claim_type(conv, body.key)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    return _state(sid, conv)


@app.post("/api/sessions/{sid}/sections/{name}/accept")
def post_accept(sid: str, name: str) -> dict:
    conv = _get(sid)
    if not accept_proposal(conv, name):
        raise HTTPException(404, "반영할 수정안이 없습니다.")
    return _state(sid, conv)


@app.post("/api/sessions/{sid}/sections/{name}/reject")
def post_reject(sid: str, name: str) -> dict:
    conv = _get(sid)
    if not reject_proposal(conv, name):
        raise HTTPException(404, "취소할 수정안이 없습니다.")
    return _state(sid, conv)


class NoCacheStaticFiles(StaticFiles):
    """화면 파일을 고친 뒤 새로고침하면 바로 반영되도록, 브라우저가 매번 서버에 '바뀌었나' 확인하게 한다.

    이게 없으면 브라우저가 예전 style.css·app.js를 그대로 써서 고친 화면이 안 보이는 일이 생긴다(실제로 겪음).
    바뀌지 않았으면 서버는 '304 그대로'만 답하므로 느려지지 않는다.
    """

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


# 화면 파일. API 경로들보다 '나중에' 붙여야 /api/... 요청이 화면 파일 쪽으로 가지 않는다.
app.mount("/", NoCacheStaticFiles(directory=STATIC_DIR, html=True), name="static")


if __name__ == "__main__":
    # 127.0.0.1: 이 PC에서만 열린다(같은 와이파이의 다른 기기에서는 열리지 않음).
    uvicorn.run(app, host="127.0.0.1", port=8000)
