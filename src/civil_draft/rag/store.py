"""벡터 DB(Chroma): 청크와 그 벡터를 디스크에 저장해 두고, 검색할 때 꺼내 쓴다.

왜 필요한가?
- 임베딩은 청크 59개에 약 23초가 걸린다. 판례가 수천 건이 되면 수십 분이 걸린다.
  질문할 때마다 문서 전체를 다시 임베딩할 수는 없다.
- 한 번 계산한 벡터를 저장해 두면, 질문할 때는 '질문 하나'만 벡터로 바꾸면 된다.
- Chroma는 벡터가 아주 많아도 비슷한 것을 빨리 찾도록 색인(HNSW)을 만들어 둔다.
- 벡터와 함께 원문(document)과 메타데이터(문서 종류, 제목 등)도 저장한다.
  검색 결과로 원문을 바로 돌려받고, '서식에서만 찾기' 같은 조건 검색도 할 수 있다.

저장 위치: .env의 CHROMA_PATH (기본 ./chroma_db, Git에서 제외됨)
"""

import os
from functools import lru_cache
from pathlib import Path

import chromadb
from chromadb.api import ClientAPI
from chromadb.api.models.Collection import Collection
from chromadb.config import Settings
from chromadb.errors import NotFoundError
from dotenv import load_dotenv

from civil_draft.rag.chunking import Chunk
from civil_draft.rag.embedding import embed

load_dotenv()

PROJECT_ROOT = Path(__file__).resolve().parents[3]  # src/civil_draft/rag/store.py → 프로젝트 루트
COLLECTION_NAME = "civil_docs"  # 컬렉션 = DB 안의 표 하나. 법령·서식·판례를 한곳에 넣고 doc_type으로 구분한다.


def chroma_path() -> Path:
    """DB 폴더 경로. 상대경로는 프로젝트 루트 기준으로 바꾼다.

    './chroma_db'를 그대로 쓰면 '지금 터미널이 있는 폴더' 기준이 되어,
    다른 폴더에서 실행했을 때 엉뚱한 곳에 빈 DB가 새로 생긴다.
    """
    path = Path(os.getenv("CHROMA_PATH") or "./chroma_db")
    return path if path.is_absolute() else PROJECT_ROOT / path


@lru_cache(maxsize=1)
def get_client() -> ClientAPI:
    # PersistentClient: 메모리가 아니라 디스크 폴더에 저장한다. 프로그램을 껐다 켜도 남아 있다.
    # anonymized_telemetry=False: Chroma가 익명 사용 통계를 외부로 보내는 기능을 끈다.
    return chromadb.PersistentClient(path=chroma_path(), settings=Settings(anonymized_telemetry=False))


def get_collection() -> Collection:
    return get_client().get_or_create_collection(
        name=COLLECTION_NAME,
        # 벡터는 embedding.py(BGE-M3)에서 직접 만들어 넣는다. None으로 두지 않으면 Chroma가
        # 자체 기본 모델(영어용)을 쓰려고 하고, 그러면 저장할 때와 검색할 때 모델이 달라질 수 있다.
        embedding_function=None,
        # 거리 계산 방식: 코사인. 결과의 distance는 '1 - 코사인 유사도'다(0에 가까울수록 비슷함).
        configuration={"hnsw": {"space": "cosine"}},
    )


def rebuild_collection(chunks: list[Chunk], *, show_progress: bool = False) -> Collection:
    """기존 컬렉션을 지우고, 청크를 전부 임베딩해서 새로 저장한다.

    왜 '추가'가 아니라 '전부 새로'인가?
    - 문서를 지우거나 청킹 방식을 바꾸면, 추가만 해서는 예전 청크가 DB에 남아 검색에 섞인다.
    - 지금은 문서가 적어서 전부 다시 만들어도 30초 안팎이다.
      문서가 수천 건이 되면 '바뀐 문서만 다시 넣기'로 바꾼다.
    """
    client = get_client()
    try:
        client.delete_collection(COLLECTION_NAME)
    except NotFoundError:
        pass  # 처음 만들 때는 지울 것이 없다.
    collection = get_collection()

    vectors = embed([c.text for c in chunks], show_progress=show_progress)

    # Chroma는 add 한 번에 넣을 수 있는 개수에 상한이 있다(이 PC에서 5461개). 그래서 나눠 넣는다.
    step = client.get_max_batch_size()
    for start in range(0, len(chunks), step):
        batch = chunks[start : start + step]
        collection.add(
            ids=[c.id for c in batch],
            documents=[c.text for c in batch],
            metadatas=[c.metadata for c in batch],
            embeddings=vectors[start : start + step],
        )
    return collection
