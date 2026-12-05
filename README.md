# civil-draft — 민사 소장 초안 도우미

사건 내용을 대화로 설명하면, 관련 법령·판례·소장 서식을 찾아 근거로 삼아 **민사 소장 초안**을 섹션별로 써 주는 프로그램입니다.
RAG(검색 증강 생성)를 LangChain 같은 프레임워크 없이 직접 구현하면서 구조를 공부하는 프로젝트입니다.

> **주의**
> - 개발 중인 학습용 프로그램입니다. **법률 자문이 아니며**, 만든 초안을 그대로 법원에 내면 안 됩니다.
> - 청구 유형별 작성 규칙(지연손해금 시작일 등)은 법률 판단이 들어간 부분이라 **법률 지식이 있는 사람의 검토가 필요합니다.**
> - 실제 개인정보 대신 **가상의 사건**으로 시험해 주세요.

## 무엇을 하나

1. 사용자가 사건을 자유롭게 설명합니다. ("친구한테 2,500만 원을 빌려줬는데 안 갚아요…")
2. 프로그램이 사건을 정리하고, 소장에 필요한데 빠진 정보를 되묻습니다.
3. "초안 만들어 줘"라고 하면 **당사자 → 청구취지 → 청구원인 → 입증방법** 순서로 섹션마다 따로 검색하고 작성합니다.
4. "청구원인 더 자세히 써 줘"처럼 고쳐 달라고 하면 해당 섹션만 고친 **수정안**을 보여 주고, 사용자가 [반영]을 눌러야 적용됩니다.
5. "12%는 왜 붙어요?" 같은 질문에는 찾은 자료를 근거로 답하고, 근거를 `[자료 n]`으로 밝힙니다.

## 동작 구조

```
사용자 메시지
   │
   ▼
의도 판단 (LLM, JSON) ── 사건 설명 / 초안 요청 / 수정 요청 / 질문
   │
   ├─ 새 사실이 있으면 사건 정리 갱신
   ├─ 청구 유형 결정 (대여금 / 채무불이행 / 불법행위 / 계약 해제)
   │
   ▼
RAG
   ├─ 질의 변환: 일상어 → 법률 용어 ("빌려줬는데" → 금전소비대차, 이행지체 …)
   ├─ 검색: BGE-M3 임베딩 + Chroma (법령 · 판례 · 서식)
   ├─ 청구 유형에 정해 둔 서식 · 조문은 검색하지 않고 이름으로 꺼냄
   └─ 프롬프트 조립: 참고 자료 → 사건 내용 → 요청
   │
   ▼
LLM (OpenAI 호환 API)
   │
   ▼
생성 후 검증 ── 없는 조문, 근거 없이 인용한 조문,
   │            사용자가 말하지 않은 금액·날짜를 ⚠로 표시
   ▼
초안 · 수정안 · 답변
```

## 주요 기능

| 기능 | 설명 | 코드 |
|---|---|---|
| 대화 관리 | 메시지마다 의도를 판단하고 처리. 대화 기록·사건 정리·초안을 함께 관리 | `src/civil_draft/assistant.py` |
| 청구 유형 결정 | 초안 전에 유형을 하나로 정하고, 유형마다 쓸 서식·꼭 넣을 법령·작성 규칙을 적용 (서로 다른 유형의 논리가 섞이지 않게) | `src/civil_draft/claims.py` |
| 섹션별 생성 | 섹션마다 검색 설정을 달리해 쓰고, 앞 섹션의 금액·날짜를 뒤 섹션에 맞춤 | `src/civil_draft/complaint.py` |
| 질의 변환 | 사건 사실과 법조문의 말이 달라 검색이 빗나가는 문제를 법률 용어 추출로 보완 | `src/civil_draft/rag/query.py` |
| 생성 후 검증 | 법령 DB에 없는 조문(지어냈을 가능성), 사용자가 말하지 않은 금액·날짜·인용문을 표시 | `src/civil_draft/verify.py` |
| 문서 편집기 | 왼쪽 A4 문서(섹션별 직접 편집), 오른쪽 대화. 수정안은 줄 단위 비교로 표시 | `editor/` |

## 화면

| 화면 | 주소 | 특징 |
|---|---|---|
| **문서 편집기** | http://localhost:8000 | 한글 오피스처럼 문서가 중심. 섹션 직접 편집·자동 저장, 수정안 반영/취소, 글꼴·크기·줄 간격, 쪽 배율, 다크 모드, 인쇄(PDF)·텍스트 내려받기 |
| Streamlit (처음 만든 화면) | http://localhost:8501 | 대화 중심. 수정을 바로 적용 |

두 화면은 같은 기능 코드(`assistant.py`, `complaint.py`, `rag/`)를 씁니다. 서버는 이 컴퓨터(`127.0.0.1`)에서만 열립니다.

## 시작하기

### 필요한 것

- [uv](https://docs.astral.sh/uv/) (Python 3.12는 uv가 받습니다)
- Windows, 또는 Apple Silicon + macOS 14 이상인 Mac (인텔 Mac은 torch 설치가 되지 않습니다)
- RAM 8GB 정도. 임베딩 모델이 약 2.3GB이고, 서버 하나가 초안을 만들 때 약 3.7GB를 씁니다.
- OpenAI 호환 LLM API의 주소·키 (예: vLLM 서버)
- (판례·법령을 새로 모을 때만) [국가법령정보 공동활용](https://open.law.go.kr) API 인증값

### 설치

```bash
uv sync
```

`.env.example`을 복사해 `.env`를 만들고 값을 채웁니다. `.env`는 Git에 올리지 않습니다.

```bash
cp .env.example .env              # Windows PowerShell: Copy-Item .env.example .env
```

| 변수 | 내용 |
|---|---|
| `LLM_BASE_URL` | OpenAI 호환 API 주소 (예: `http://<서버>:8000/v1`) |
| `LLM_API_KEY` | API 키 |
| `LLM_MODEL` | 모델 이름 (`scripts/llm_00_models.py`로 확인) |
| `LAW_API_OC` | 국가법령정보 API 인증값 (수집할 때만) |
| `EMBEDDING_MODEL` | 기본 `BAAI/bge-m3` |
| `EMBEDDING_DEVICE` | 비우면 `cpu`. NVIDIA GPU가 있으면 `cuda` |
| `CHROMA_PATH` | 벡터 DB 위치. 기본 `./chroma_db` |

벡터 DB를 만들고 연결을 확인합니다. 처음 실행할 때 임베딩 모델(약 2.3GB)을 내려받습니다.

```bash
uv run python scripts/rag_03_store.py         # data/raw/ → 벡터 DB
uv run python scripts/llm_00_models.py        # LLM 연결 확인 (모델 목록이 나오면 정상)
uv run python scripts/eval_01_retrieval.py    # 검색 평가 (34/34면 정상)
```

### 실행

```bash
uv run python editor/server.py                            # 문서 편집기 → http://localhost:8000
uv run streamlit run src/civil_draft/streamlit_app.py     # Streamlit → http://localhost:8501
uv run python scripts/chat_01_assistant.py                # 터미널에서 대화
```

두 서버는 각각 임베딩 모델을 올리므로 **동시에 켜지 않는** 것이 좋습니다. 대화 내용은 서버 메모리에만 있어서 서버를 끄면 사라집니다.

## 폴더 구조

```
civil-draft/
├── src/civil_draft/
│   ├── assistant.py        대화 관리 (의도 판단, 사건 정리, 초안·수정·답변)
│   ├── claims.py           청구 유형 결정
│   ├── complaint.py        섹션 정의, 섹션별 생성, 조립
│   ├── verify.py           생성 후 검증
│   ├── llm.py              모든 LLM 호출이 거치는 곳 (openai SDK)
│   ├── streamlit_app.py    Streamlit 화면
│   ├── rag/                chunking → embedding → store → query → search → prompt, laws(조문 이름으로 꺼내기)
│   └── sources/            국가법령정보 API (판례·법령 수집, 호출 간격 관리)
├── editor/                 문서 편집기: server.py(FastAPI) + static/(HTML·JS·CSS, 외부 라이브러리 없음)
├── scripts/                단계별 실습·수집·평가 스크립트
├── data/
│   ├── raw/                검색 대상 원본 (laws/ 법령, forms/ 서식, cases/ 판례)
│   ├── eval/               평가 문항
│   └── archive/            더 이상 검색하지 않는 옛 자료
├── docs/                   개발 기록(dev_log.md), 검수 결과
├── CLAUDE.md               개발 규칙과 설계 결정
└── .env.example            필요한 환경 변수 목록 (값 없음)
```

## 단계별 실습 스크립트

RAG를 한 단계씩 만들어 보며 확인한 스크립트입니다. `uv run python scripts/<파일>`로 실행합니다.

| 단계 | 스크립트 | 하는 일 |
|---|---|---|
| 1 | `rag_01_chunk.py` | 문서를 청크로 나눠 보기 |
| 2 | `rag_02_embed.py` | 청크를 벡터로 바꾸고 벡터만으로 의미 검색해 보기 |
| 3 | `rag_03_store.py` | 청크와 벡터를 Chroma에 저장 |
| 4 | `rag_04_search.py` | 저장한 DB에서 검색 |
| 5 | `rag_05_prompt.py` | 검색 결과를 프롬프트에 붙여 RAG 유무 비교 |
| 6 | `rag_06_chat.py` | RAG를 붙인 대화 |
| — | `llm_00_models.py`, `llm_01_chat.py`, `llm_02_interactive.py` | LLM 연결 확인, 단독 호출, 터미널 대화 |
| — | `draft_01_complaint.py` | 가상 사건으로 소장 초안 만들기 |
| — | `chat_01_assistant.py` | 대화형 도우미 (터미널) |
| — | `collect_01_precedents.py`, `collect_02_laws.py` | 판례·법령 수집 |
| — | `eval_01_retrieval.py`, `eval_02_claim_type.py` | 검색·청구 유형 평가 |

## 데이터

| 종류 | 내용 | 출처 |
|---|---|---|
| 법령 | 민법·민사소송법·소송촉진법과 법정이율 대통령령에서 필요한 조문만 발췌 | 국가법령정보 공동활용 API의 공식 원문 |
| 판례 | 대법원 판례 13건(판시사항·판결요지·참조조문·참조판례만) + 실습용 가상 판례 1건 | 국가법령정보 공동활용 API |
| 서식 | 대여금·손해배상 소장 서식 | 실습용 예시 (법원 공식 양식 아님) |

- 문서는 `# 제목` + `## 소제목` 단위로 쓰여 있고, 청킹이 이 구조를 따릅니다.
- `data/raw/`를 바꾸면 `scripts/rag_03_store.py`를 다시 실행해야 검색에 반영됩니다.
- 판례 API는 짧은 시간에 많이 호출하면 이용이 제한됩니다. 수집 코드는 호출 사이에 1초 이상 간격을 두고, 한 번 실행할 때 호출 수에 상한이 있습니다.

## 평가

| 평가 | 결과 | 내용 |
|---|---|---|
| 검색 (`eval_01_retrieval.py`) | **34/34** (질의 변환 끔: 30/34) | 질문 15개 + 가상 사건 2개의 섹션 8개에서 꼭 찾아야 할 조문·서식·판례 34개를 찾는지 |
| 청구 유형 (`eval_02_claim_type.py`) | **24/24** | 가상 사건 12개 × 2회. 일부러 헷갈리게 만든 사기 사건 포함 |

평가 문항이 적고 그 문항을 보며 조정했기 때문에, 일반적인 성능을 보장하는 숫자는 아닙니다.

## 한계와 남은 과제

- 조문 번호는 맞지만 내용을 엉뚱하게 인용하는 경우는 검증에서 잡지 못합니다.
- 입증방법에 사용자가 말하지 않은 증거가 들어가는 경우를 아직 잡지 못합니다.
- 채무불이행·계약 해제 유형은 서식 없이 작성 규칙만 있습니다.
- 사건명·첨부서류·작성일·법원 표시는 아직 만들지 않습니다.
- 대화·문서 저장과 불러오기, Word(.docx) 내려받기는 아직 없습니다.
- 판례가 적고(특히 개인 간 불법행위), 서식은 공식 양식이 아닙니다.

## 기술

Python 3.12 · uv · openai SDK · sentence-transformers (BGE-M3) · Chroma · FastAPI · Streamlit

LLM은 OpenAI 호환 API로 호출하므로, `.env`만 바꾸면 다른 서버(예: 직접 띄운 vLLM)로 옮길 수 있습니다. 시험은 Qwen 계열 모델로 했고, 생각(thinking) 모드는 끄고 씁니다.
