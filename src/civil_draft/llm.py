"""LLM 호출 모듈.

왜 따로 모듈로 빼나?
- 서버 주소·키·모델 이름을 읽는 코드를 한 곳에 모아 두면, 학교 API → Jetson vLLM으로
  옮길 때 .env만 고치면 된다.
- 나머지 코드(RAG, 소장 생성)는 chat() 하나만 부르면 되고, 어느 서버인지 알 필요가 없다.
"""

import os
from functools import lru_cache

from dotenv import load_dotenv
from openai import OpenAI

# .env 파일을 읽어 환경변수로 등록한다. 이미 설정된 환경변수가 있으면 그것을 우선한다.
load_dotenv()


@lru_cache(maxsize=1)  # 클라이언트를 한 번만 만들고 재사용한다(매번 새로 만들 필요가 없다).
def get_client() -> OpenAI:
    base_url = os.getenv("LLM_BASE_URL")
    api_key = os.getenv("LLM_API_KEY")
    if not base_url or not api_key:
        raise RuntimeError(".env에 LLM_BASE_URL과 LLM_API_KEY를 채워 주세요.")
    # timeout: 서버가 응답하지 않을 때 무한정 기다리지 않도록 상한(초)을 둔다.
    return OpenAI(base_url=base_url, api_key=api_key, timeout=120)


def chat(
    messages: list[dict],
    *,
    model: str | None = None,
    temperature: float = 0.3,
    max_tokens: int = 2048,
    thinking: bool = False,
) -> str:
    """메시지 목록을 보내고 모델의 답(텍스트)을 돌려준다.

    messages: [{"role": "system" | "user" | "assistant", "content": "..."}] 형식.
      - system: 모델의 역할·규칙 (예: "당신은 소장 작성 보조자다")
      - user: 사용자의 요청
      - assistant: 모델의 이전 답 (대화를 이어갈 때)
    temperature: 낮을수록 같은 입력에 비슷한 답을 낸다. 법률 문서는 정확성이 중요하므로 낮게 둔다.
    max_tokens: 답의 최대 길이. 생각 모드에서는 생각한 분량도 여기에 포함된다.
    thinking: Qwen의 '생각 모드'. 켜면 답하기 전에 긴 추론을 하므로 느리고 토큰을 많이 쓴다.
      실험해 보니 생각 모드를 켰을 때 6000토큰을 써도 답이 나오지 않았다. 그래서 기본값은 끔.
    """
    model = model or os.getenv("LLM_MODEL")
    if not model:
        raise RuntimeError(".env에 LLM_MODEL을 채워 주세요.")

    response = get_client().chat.completions.create(
        model=model,
        messages=messages,
        temperature=temperature,
        max_tokens=max_tokens,
        # OpenAI 표준에는 없는 vLLM 전용 옵션이라 extra_body로 넘긴다.
        # 학교 API와 Jetson의 vLLM 모두 이 방식으로 Qwen의 생각 모드를 켜고 끈다.
        extra_body={"chat_template_kwargs": {"enable_thinking": thinking}},
    )

    choice = response.choices[0]
    if choice.finish_reason == "length":
        # 답이 max_tokens에서 잘렸다는 뜻. 조용히 넘어가면 잘린 소장을 진짜로 착각할 수 있다.
        print(f"[경고] 답이 max_tokens({max_tokens})에서 잘렸습니다.")
    return (choice.message.content or "").strip()
