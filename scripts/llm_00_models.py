"""LLM 서버 연결 확인: 이 API 키로 쓸 수 있는 모델 목록을 출력한다.

실행:  uv run python scripts/llm_00_models.py

왜 openai SDK를 쓰나?
- 학교 API와 vLLM 둘 다 OpenAI와 같은 형식(/v1/models, /v1/chat/completions)을 따른다.
- 그래서 같은 코드로 base_url만 바꾸면 어느 서버든 호출할 수 있다.
"""

import os
import sys

from dotenv import load_dotenv
from openai import OpenAI

# .env 파일을 읽어 환경변수로 등록한다. 코드에 키를 직접 쓰지 않기 위해서다.
load_dotenv()

base_url = os.getenv("LLM_BASE_URL", "")
api_key = os.getenv("LLM_API_KEY", "")
if not base_url or not api_key:
    sys.exit(".env에 LLM_BASE_URL과 LLM_API_KEY를 채워 주세요.")

client = OpenAI(base_url=base_url, api_key=api_key)

print(f"서버: {base_url}")
print("사용 가능한 모델:")
for model in client.models.list():
    print(f"  {model.id}")
