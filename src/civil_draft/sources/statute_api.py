"""국가법령정보 공동활용 법령 API: 현행 법령 원문을 받아 필요한 조문만 data/raw/laws/ 형식으로 바꾼다.

왜 직접 쓴 발췌 대신 API 원문을 쓰나?
- 소장의 법적 근거는 정확해야 한다. 기억이나 2차 자료로 옮겨 적으면 개정 전 내용이나 오타가 섞인다.
- API는 '현행' 법령을 준다. 법령이 개정되면 수집 스크립트를 다시 돌려 새 원문으로 바꾸면 된다.

응답 구조 (실제 호출로 확인)
- 목록: {"LawSearch": {"law": [{"법령일련번호"(=MST), "법령명한글", "법령구분명", "법령ID", "시행일자", ...}]}}
- 본문: {"법령": {"기본정보": {...}, "조문": {"조문단위": [...]}}}
  조문단위의 '조문여부'가 "조문"이면 조문, "전문"이면 편·장 제목이다.
  조 번호가 없는 짧은 규정은 "전문" 하나에 본문이 다 들어 있다.
"""

import re

from civil_draft.sources.lawgokr import call, clean_text, format_date


def _as_list(value) -> list:
    """API는 항목이 하나면 목록 대신 객체 하나를 준다. 다루기 쉽게 항상 목록으로 바꾼다."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def _text(value) -> str:
    """글이 문자열로 올 때도, 문자열 목록으로 올 때도 있어서 둘 다 처리한다."""
    if isinstance(value, list):
        return "\n".join(t for t in (_text(v) for v in value) if t)
    return clean_text(value)


def find_law(name: str) -> dict | None:
    """법령명이 '정확히' 같은 현행 법령을 찾는다. ("민법"으로 검색하면 "민법 시행령" 등도 함께 나온다.)"""
    data = call("lawSearch.do", "law", {"query": name, "display": 20})
    items = _as_list(data.get("LawSearch", {}).get("law"))
    return next((i for i in items if i.get("법령명한글") == name), None)


def get_law(mst: str) -> dict | None:
    """법령일련번호(MST)로 법령 전체 본문을 가져온다."""
    data = call("lawService.do", "law", {"MST": mst})
    law = data.get("법령")
    return law if isinstance(law, dict) else None


def article_key(unit: dict) -> str:
    """조문 번호. 가지번호가 있으면 '10의2'처럼 쓴다(제10조의2)."""
    num = str(unit.get("조문번호", "")).strip()
    branch = str(unit.get("조문가지번호") or "").strip()
    return f"{num}의{branch}" if branch and branch != "0" else num


def article_label(unit: dict) -> str:
    """'제379조(법정이율)' 같은 조문 표시."""
    num = str(unit.get("조문번호", "")).strip()
    branch = str(unit.get("조문가지번호") or "").strip()
    title = clean_text(unit.get("조문제목"))
    label = f"제{num}조" + (f"의{branch}" if branch and branch != "0" else "")
    return label + (f"({title})" if title else "")


def article_text(unit: dict) -> str:
    """조문 본문 + 항(①②) + 호(1. 2.) + 목(가. 나.)을 순서대로 이어 붙인다."""
    lines = [_text(unit.get("조문내용"))]
    for hang in _as_list(unit.get("항")):
        if not isinstance(hang, dict):
            continue
        lines.append(_text(hang.get("항내용")))
        for ho in _as_list(hang.get("호")):
            lines.append(_text(ho.get("호내용")))
            for mok in _as_list(ho.get("목")):
                lines.append(_text(mok.get("목내용")))
    text = "\n".join(line for line in lines if line)
    # 본문 첫머리의 '제379조(법정이율)'는 소제목(## ...)과 겹치므로 뗀다.
    return re.sub(r"^제\d+조(의\d+)?(\([^)]*\))?\s*", "", text).strip()


def select_articles(law: dict, wanted: list[str] | None) -> tuple[list[dict], list[str]]:
    """원하는 조문만 고른다. (고른 조문, 찾지 못한 번호)를 돌려준다. wanted가 None이면 전부."""
    units = [u for u in _as_list(law.get("조문", {}).get("조문단위")) if u.get("조문여부") == "조문"]
    if wanted is None:
        return units, []
    picked = [u for u in units if article_key(u) in wanted]
    missing = [w for w in wanted if w not in {article_key(u) for u in picked}]
    return picked, missing


def to_markdown(law: dict, wanted: list[str] | None = None) -> str:
    """법령 본문을 data/raw 문서 형식(# 제목 / ## 조문)으로 바꾼다."""
    info = law.get("기본정보", {})
    name = clean_text(info.get("법령명_한글"))
    kind = info.get("법종구분", {})
    kind = kind.get("content", "") if isinstance(kind, dict) else str(kind)

    units, _ = select_articles(law, wanted)
    if units:
        sections = [(f"{name} {article_label(u)}", article_text(u)) for u in units]
    else:
        # 조 번호가 없는 짧은 규정: '전문'에 본문이 들어 있다.
        # 소제목을 '본문'으로 두면 검색에 아무 단서가 안 된다(실제로 11개 중 8위). 규정 이름에 '법정이율' 같은
        # 핵심어가 들어 있으므로 이름을 소제목으로 쓴다.
        body = "\n".join(_text(u.get("조문내용")) for u in _as_list(law.get("조문", {}).get("조문단위")))
        sections = [(name, body)]

    lines = [
        f"# {name}" + (" (발췌)" if wanted else ""),
        "",
        f"> 출처: 국가법령정보센터 법령 API ({kind}, 법령ID {info.get('법령ID')}, "
        f"시행 {format_date(info.get('시행일자'))}). 공식 원문에서 필요한 조문만 옮김.",
    ]
    for heading, body in sections:
        lines += ["", f"## {heading}", body]
    return "\n".join(lines) + "\n"
