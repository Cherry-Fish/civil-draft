"""국가법령정보 공동활용(open.law.go.kr) API 공통 호출부. 판례 API와 법령 API가 함께 쓴다.

왜 한곳에 모으나?
- 이용 주의사항: "짧은 시간 내 과도한 호출 시 이용이 제한될 수 있음".
  이 제한은 API 종류(판례/법령)별이 아니라 '우리 인증값과 IP'에 걸린다.
  판례와 법령이 간격을 따로 세면, 둘을 섞어 부를 때 1초 간격이 무너진다.
- 그래서 호출(call)과 간격 관리를 이 파일 하나에 두고, 모든 호출이 여기를 거치게 한다.
"""

import html
import os
import re
import time

import httpx
from dotenv import load_dotenv

load_dotenv()

BASE_URL = "http://www.law.go.kr/DRF"  # 공식 가이드에 적힌 주소

MIN_INTERVAL_SEC = 1.0  # 호출 사이 최소 간격
_last_call_at = 0.0


def _wait_for_rate_limit() -> None:
    """직전 호출 후 MIN_INTERVAL_SEC가 지나지 않았으면 남은 시간만큼 기다린다."""
    global _last_call_at
    wait = MIN_INTERVAL_SEC - (time.monotonic() - _last_call_at)
    if wait > 0:
        time.sleep(wait)
    _last_call_at = time.monotonic()


def call(endpoint: str, target: str, params: dict) -> dict:
    """API를 한 번 호출하고 JSON을 돌려준다.

    endpoint: "lawSearch.do"(목록) 또는 "lawService.do"(본문)
    target  : "prec"(판례), "law"(법령) 등
    """
    oc = os.getenv("LAW_API_OC")
    if not oc:
        raise RuntimeError(".env에 LAW_API_OC(국가법령정보 API 인증값)를 채워 주세요.")

    query = {**params, "OC": oc, "target": target, "type": "JSON"}
    _wait_for_rate_limit()
    # 실패해도 자동으로 다시 시도하지 않는다. 재시도를 반복하면 그 자체가 과도한 호출이 된다.
    response = httpx.get(f"{BASE_URL}/{endpoint}", params=query, timeout=30)
    # 오류 메시지에 인증값이 든 URL이 찍히지 않도록 상태 코드만 알린다.
    if response.status_code != 200:
        raise RuntimeError(f"국가법령정보 API 오류: HTTP {response.status_code}")
    try:
        return response.json()
    except ValueError:
        # 인증값이 틀리거나 IP가 등록되지 않으면 JSON 대신 안내 문구(HTML 등)가 올 수 있다.
        raise RuntimeError(f"JSON이 아닌 응답을 받았습니다: {response.text[:300]}") from None


def clean_text(value) -> str:
    """API 본문에 섞인 HTML 태그(<br/> 등)와 특수문자 표기(&lt; 등)를 일반 텍스트로 바꾼다.

    법령 조문의 개정 표시(<개정 2019.5.21> 등)도 태그 모양이라 함께 지워진다. 검색에는 잡음이라 지우는 편이 낫다.
    """
    if not value:
        return ""
    text = re.sub(r"<br\s*/?>", "\n", str(value), flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+\n", "\n", text)  # 줄 끝 공백 제거
    text = re.sub(r"\n[ \t]+", "\n", text)  # 줄 앞 공백 제거 ("<br/>  또한" 같은 경우)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def format_date(value) -> str:
    """20240315 또는 2024.03.15 → 2024. 3. 15. (소장에서 쓰는 날짜 표기)

    본문 조회는 20240315, 목록 조회는 2024.03.15 형식으로 온다(실제 호출로 확인).
    """
    s = str(value or "").replace(".", "").strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}. {int(s[4:6])}. {int(s[6:])}."
    return s
