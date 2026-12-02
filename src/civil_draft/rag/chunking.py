"""문서를 검색 단위(청크)로 나누는 모듈.

왜 청킹이 필요한가?
- 검색은 "질문과 가장 비슷한 조각"을 찾는 일이다. 문서 전체를 벡터 하나로 만들면
  여러 주제(예: 제390조와 제750조)가 섞여 의미가 흐려지고, 필요한 부분만 골라 올 수 없다.
- 반대로 너무 잘게 자르면 문맥이 끊긴다(조문 번호와 내용이 따로 떨어지는 식).
- 그래서 먼저 의미 단위('## ' 제목 = 조문 하나, 서식 항목 하나)로 나누고,
  판례의 '[1] … [2] …'처럼 번호 붙은 쟁점이 있으면 쟁점마다 나누고,
  그래도 길 때만 되도록 문장 끝에서 한 번 더 자른다.
"""

import re
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Chunk:
    """청크 하나. 벡터 DB에 한 줄(레코드)로 저장된다."""

    id: str  # 고유 ID. 같은 문서를 다시 넣을 때 중복 대신 덮어쓰기 위해 필요하다.
    text: str  # 실제로 임베딩하고 LLM에 넘길 내용
    metadata: dict  # 출처 정보. 검색 결과가 어디서 왔는지 알려 주고, 종류별로 걸러 낼 때 쓴다.


def load_documents(root: Path) -> list[tuple[Path, str]]:
    """root 아래의 모든 .md 파일을 (경로, 내용) 목록으로 읽는다."""
    return [(p, p.read_text(encoding="utf-8")) for p in sorted(root.rglob("*.md"))]


def split_sections(text: str) -> tuple[str, list[tuple[str, str]]]:
    """'# 제목'과 '## 소제목' 단위의 (소제목, 본문) 목록을 돌려준다."""
    title_match = re.search(r"^# (.+)$", text, flags=re.MULTILINE)
    title = title_match.group(1).strip() if title_match else ""

    # '## '로 시작하는 줄을 기준으로 자른다. parts[0]은 첫 '##' 앞부분(제목·안내문)이다.
    parts = re.split(r"^## ", text, flags=re.MULTILINE)
    if len(parts) == 1:  # 소제목이 없는 문서는 제목 줄만 빼고 통째로 한 섹션으로 본다.
        body = re.sub(r"^# .+$", "", text, flags=re.MULTILINE).strip()
        return title, [("", body)]

    sections = []
    for part in parts[1:]:
        heading, _, body = part.partition("\n")
        sections.append((heading.strip(), body.strip()))
    return title, sections


# 검색에 넣지 않는 소제목. 판례의 참조판례·참조조문은 '대법원 2003. 2. 11. 선고 99다66427 판결, …' 같은
# 번호 목록이라 내용이 없는데도 검색 상위에 올라왔다(폭행 사건 청구원인에서 실제로 확인).
# 파일에는 남겨 둔다. 나중에 참조판례의 사건번호를 따라가 중요한 판례를 더 모을 때 쓴다.
SKIP_SECTIONS = {"참조판례", "참조조문"}

ITEM_MARK = re.compile(r"^\[\d+\]", flags=re.MULTILINE)  # 줄 맨 앞의 [1], [2] …
SENTENCE_END = re.compile(r"다\.(?=\s|$)|\n")  # 한국어 법률 문장 끝('…한다.')과 줄바꿈
CLAUSE_END = re.compile(r", ")  # 문장 끝이 없을 때 차선: 쉼표 뒤('…한 점, …')


def split_items(text: str) -> list[str]:
    """판례 판시사항·판결요지의 '[1] … [2] …'처럼 번호 붙은 쟁점이 있으면 쟁점 단위로 나눈다.

    판례 하나에 서로 다른 쟁점이 여러 개 들어 있는 경우가 많다. 한 조각에 섞이면 검색할 때
    어느 쟁점에 대한 것인지 흐려진다. 번호 표시가 두 개 이상 있을 때만 나누고, 없으면 그대로 둔다.
    """
    starts = [m.start() for m in ITEM_MARK.finditer(text)]
    if len(starts) < 2:
        return [text]
    items = [text[a:b].strip() for a, b in zip(starts, starts[1:] + [len(text)])]
    head = text[: starts[0]].strip()
    if head:  # 첫 번호 앞에 글이 있으면 첫 조각에 붙인다.
        items[0] = f"{head}\n{items[0]}"
    return items


def _last_cut(pattern: re.Pattern, window: str, min_pos: int) -> int | None:
    """window 안에서 min_pos 이후에 나오는 마지막 자르기 좋은 위치를 찾는다."""
    cuts = [m.end() for m in pattern.finditer(window) if m.end() >= min_pos]
    return cuts[-1] if cuts else None


def split_long(text: str, max_chars: int, overlap: int) -> list[str]:
    """max_chars보다 긴 글을 자른다. 되도록 문장이 끊기지 않는 곳에서 자른다.

    한 조각(max_chars 글자)의 뒤쪽 절반 안에서 자를 곳을 찾는다. 너무 앞에서 자르면 조각이 짧아지기 때문이다.
    1. 문장 끝('…다.')이나 줄바꿈 → 거기서 자른다. 문장이 온전하니 겹칠 필요가 없다.
    2. 없으면 쉼표 뒤 → 거기서 자른다. 판결요지는 '…한 점, …한 점, …' 식의 아주 긴 한 문장이 많다.
    3. 그것도 없으면 글자 수로 자르고, 앞 조각 끝부분(overlap 글자)을 다음 조각 앞에 겹쳐 둔다.
       그러면 경계에 걸친 내용도 적어도 한 조각에는 온전히 남는다.
    """
    if len(text) <= max_chars:
        return [text]
    pieces = []
    start = 0
    while start < len(text):
        end = start + max_chars
        if end >= len(text):
            pieces.append(text[start:])
            break
        window = text[start:end]
        cut = _last_cut(SENTENCE_END, window, max_chars // 2) or _last_cut(CLAUSE_END, window, max_chars // 2)
        if cut:
            pieces.append(window[:cut])
            start += cut
        else:
            pieces.append(window)
            start = end - overlap
    return [p.strip() for p in pieces if p.strip()]


def chunk_documents(root: Path, max_chars: int = 500, overlap: int = 50) -> list[Chunk]:
    """root 아래 문서를 모두 읽어 청크 목록으로 만든다."""
    chunks = []
    for path, text in load_documents(root):
        title, sections = split_sections(text)
        doc_type = path.parent.name  # 폴더 이름(laws / forms / cases)을 문서 종류로 쓴다.
        for s_idx, (heading, body) in enumerate(sections):
            if not body or heading in SKIP_SECTIONS:
                continue
            pieces = [p for item in split_items(body) for p in split_long(item, max_chars, overlap)]
            for p_idx, piece in enumerate(pieces):
                # 본문 앞에 문서 제목과 소제목을 붙인다. "① 차주는 약정시기에..."만 있으면
                # 어느 법의 몇 조인지 알 수 없어서, 검색할 때도 LLM이 읽을 때도 정확도가 떨어진다.
                header = f"[{title}] {heading}".strip()
                chunks.append(
                    Chunk(
                        id=f"{path.stem}-{s_idx}-{p_idx}",
                        text=f"{header}\n{piece}",
                        metadata={
                            "source": path.relative_to(root).as_posix(),
                            "doc_type": doc_type,
                            "title": title,
                            "section": heading,
                        },
                    )
                )
    return chunks
