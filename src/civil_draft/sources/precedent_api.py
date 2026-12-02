"""국가법령정보 공동활용(open.law.go.kr) 판례 API 클라이언트.

API 두 개를 쓴다.
- 목록 조회 (lawSearch.do): 검색어로 판례를 찾아 '판례일련번호' 목록을 받는다.
- 본문 조회 (lawService.do): 판례일련번호로 판시사항·판결요지 등 본문을 받는다.
호출 자체(인증값, 1초 간격, 오류 처리)는 법령 API와 함께 쓰는 lawgokr.call()이 맡는다.

왜 질문할 때마다 부르지 않고 미리 모아 두나?
- 벡터 검색을 하려면 판례를 미리 임베딩해 Chroma에 넣어 둬야 한다.
- API 검색은 '대여금'처럼 단어가 정확히 일치해야 찾는다. "돈 빌려줬는데 안 갚아요" 같은
  문장의 '의미'로 찾는 것은 벡터 검색이 맡는다.
- 매번 호출하면 느리고 호출 제한에 걸릴 수 있다.

저장 형식은 data/raw/ 의 다른 문서와 같은 '# 제목 / ## 소제목' 구조로 맞춘다.
그래야 chunking.py를 고치지 않고 그대로 쓸 수 있다.
"""

from civil_draft.sources.lawgokr import call, clean_text, format_date

__all__ = ["SECTIONS", "search_precedents", "get_precedent", "to_markdown", "clean_text", "format_date"]

# 본문 조회 응답에서 소장 작성에 쓸 항목과 그 순서.
# '판례내용'(판결 전문)은 길고 사실관계·절차 이야기가 많아 검색을 흐리므로 기본으로는 뺀다.
SECTIONS = ["판시사항", "판결요지", "참조조문", "참조판례"]


def search_precedents(
    query: str,
    *,
    page: int = 1,
    display: int = 20,
    search: int = 1,
    org: str | None = None,
    law: str | None = None,
    source: str | None = "대법원",
) -> tuple[int, list[dict]]:
    """판례 목록을 검색한다. (전체 건수, 이번 페이지 결과 목록)을 돌려준다.

    search: 1 = 사건명에서 검색, 2 = 본문에서 검색, 3 = 참조판례(사건번호 등)에서 검색
    display: 한 번에 받을 개수 (최대 100). 목록은 호출 1회로 100건까지 받을 수 있다.
    org: "400201" = 대법원, "400202" = 하급심
    law: 참조법령명(JO). 예) "민법" → 참조조문에 민법이 있는 판례만
    source: 데이터 출처(datSrcNm). 기본값은 "대법원"이다.
      출처를 제한하지 않으면 국세청 판례가 섞여 나오는데, 국세청 판례는 본문을 HTML로만
      제공해서 JSON 본문 조회가 "일치하는 판례가 없습니다"로 실패한다(실제 호출로 확인).
    """
    params = {"query": query, "page": page, "display": display, "search": search}
    if org:
        params["org"] = org
    if law:
        params["JO"] = law
    if source:
        params["datSrcNm"] = source
    data = call("lawSearch.do", "prec", params)
    root = data.get("PrecSearch", data)  # 응답은 {"PrecSearch": {...}} 형태로 감싸여 온다.
    items = root.get("prec", [])
    if isinstance(items, dict):  # 결과가 1건이면 목록이 아니라 객체 하나로 오는 경우가 있다.
        items = [items]
    return int(root.get("totalCnt", 0) or 0), items


def get_precedent(precedent_id: str | int) -> dict | None:
    """판례일련번호로 판례 본문을 가져온다. 찾지 못하면 None을 돌려준다.

    성공하면 {"PrecService": {...}}, 실패하면 {"Law": "일치하는 판례가 없습니다..."} 형태로 온다.
    """
    data = call("lawService.do", "prec", {"ID": precedent_id})
    detail = data.get("PrecService")
    return detail if isinstance(detail, dict) else None


def to_markdown(detail: dict, include_full_text: bool = False) -> str:
    """판례 본문을 data/raw 문서 형식(# 제목 / ## 소제목)으로 바꾼다."""
    court = clean_text(detail.get("법원명"))
    date = format_date(detail.get("선고일자"))
    case_no = clean_text(detail.get("사건번호"))
    name = clean_text(detail.get("사건명"))
    precedent_id = clean_text(detail.get("판례정보일련번호"))

    lines = [
        f"# {court} {date} 선고 {case_no} 판결 [{name}]",
        "",
        f"> 출처: 국가법령정보센터 판례 API (판례일련번호 {precedent_id})",
    ]
    sections = SECTIONS + (["판례내용"] if include_full_text else [])
    for key in sections:
        body = clean_text(detail.get(key))
        if body:
            lines += ["", f"## {key}", body]
    return "\n".join(lines) + "\n"
