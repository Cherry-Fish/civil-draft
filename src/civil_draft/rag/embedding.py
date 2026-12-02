"""임베딩: 텍스트를 '의미를 담은 숫자 벡터'로 바꾼다.

왜 필요한가?
- 컴퓨터는 "돈을 빌려줬는데 안 갚는다"와 "대여금 반환 청구"가 비슷한 뜻이라는 것을 글자만으로는 모른다.
- 임베딩 모델은 문장을 숫자 1024개짜리 벡터로 바꾸는데, 뜻이 비슷한 문장일수록 벡터의 방향이 비슷해진다.
- 그래서 질문 벡터와 청크 벡터의 '방향이 얼마나 같은지(코사인 유사도)'를 계산하면 의미로 검색할 수 있다.

모델: BGE-M3 (BAAI/bge-m3)
- 한국어를 포함한 100여 개 언어를 지원하고, 긴 글(최대 8192 토큰)도 넣을 수 있다.
- 검색용으로 쓸 때 질문 앞에 지시문("query: " 등)을 붙일 필요가 없다. 질문과 문서를 같은 방식으로 바꾼다.
"""

import os
from functools import lru_cache

import numpy as np
from dotenv import load_dotenv
from huggingface_hub import snapshot_download
from sentence_transformers import SentenceTransformer

load_dotenv()

# BGE-M3 저장소에는 ONNX 버전(2.3GB), 설명용 그림 등도 있어서 통째로 받으면 약 4.6GB다.
# sentence-transformers로 쓰는 데 필요한 파일만 골라 받는다(약 2.3GB).
# 다른 모델로 바꾸면 이 목록을 그 모델 저장소의 파일 구성에 맞게 고친다.
MODEL_FILES = [
    "modules.json",  # 모델을 어떤 단계(Transformer → Pooling → Normalize)로 조립하는지
    "config_sentence_transformers.json",
    "sentence_bert_config.json",
    "1_Pooling/config.json",  # 토큰 벡터 여러 개를 문장 벡터 하나로 합치는 방법
    "config.json",  # 신경망 구조 설정
    "pytorch_model.bin",  # 학습된 가중치 (용량 대부분)
    "tokenizer.json",  # 문장을 토큰으로 자르는 규칙
    "tokenizer_config.json",
    "special_tokens_map.json",
    "sentencepiece.bpe.model",
]


def download_model(model_name: str | None = None) -> str:
    """모델 파일을 내려받고(이미 있으면 건너뜀) 저장된 폴더 경로를 돌려준다.

    저장 위치: C:\\Users\\<사용자>\\.cache\\huggingface\\hub\\  (프로젝트 폴더가 아니므로 Git과 무관)
    """
    model_name = model_name or os.getenv("EMBEDDING_MODEL") or "BAAI/bge-m3"
    return snapshot_download(model_name, allow_patterns=MODEL_FILES)


@lru_cache(maxsize=1)
def get_model() -> SentenceTransformer:
    """모델을 메모리에 한 번만 올리고, 이후에는 같은 객체를 다시 쓴다.

    올리는 데 수십 초, 메모리 약 2.3GB가 들기 때문에 호출할 때마다 새로 올리면 안 된다.
    장치(device)는 .env의 EMBEDDING_DEVICE로 바꿀 수 있다. 이 PC는 GPU가 작아서 cpu,
    나중에 Jetson에서는 cuda로 바꾼다.
    """
    device = os.getenv("EMBEDDING_DEVICE") or "cpu"  # .env에 비어 있어도 cpu
    return SentenceTransformer(download_model(), device=device)


def embed(texts: list[str], *, batch_size: int = 8, show_progress: bool = False) -> np.ndarray:
    """텍스트 여러 개를 벡터로 바꾼다. 결과 모양은 (텍스트 수, 1024)이다.

    - normalize_embeddings=True: 벡터 길이를 1로 맞춘다. 그러면 두 벡터의 내적이 곧 코사인 유사도가 되어
      계산이 간단해지고, Chroma에서도 같은 기준으로 비교할 수 있다.
    - batch_size: 한 번에 묶어 처리할 개수. 크게 하면 빠르지만 메모리를 더 쓴다. RAM이 작아서 8로 둔다.
    """
    return get_model().encode(
        texts,
        batch_size=batch_size,
        normalize_embeddings=True,
        show_progress_bar=show_progress,
        convert_to_numpy=True,
    )
