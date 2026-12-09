"""PDF 解析与切分：按「第 X 条」切，一条规定 = 一个块；表格转成带表头的 Markdown，整块保留。

为什么不用 Dify 的默认切分：PDF 每一行末尾都有换行，按 \\n 切会把一句话拦腰切断，
表格也会被切成脱离表头的碎片（见 docs/notes/day1.md 的基线评测）。

用法：uv run python -m rag.parse data/raw/樱花商事_员工手册.pdf
"""
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

import pymupdf

# 同时兼容中文「第 14 条」和日语「第１４条」（全角数字、汉字数字）
NUM = r"[0-9０-９一二三四五六七八九十百]+"
ARTICLE_RE = re.compile(rf"^第\s*{NUM}\s*条(?=[\s（(]|$)")  # 后面要跟空格或「（」，排除解说里折行开头的「第１２条）。」
CHAPTER_RE = re.compile(rf"^(第\s*{NUM}\s*章|附\s*[则則]$)")  # 「附则 / 附則」也当成一章
# 以下是为日语「モデル就業規則」加的规则（对中文手册没有影响）
TITLE_RE = re.compile(r"^（[^）]{1,40}）$")                         # 条文前单独一行的标题，如「（目的）」
COMMENT_RE = re.compile(rf"^【\s*(第\s*{NUM}\s*条)[^】]*】")         # 解说，如「【第１条  目的】」
PAGE_NO_RE = re.compile(r"^[-－]\s*[0-9０-９]+\s*[-－]$")             # 页眉页码「- 10 -」
MAX_CHARS = 1000                                                    # 超过就按句号再切开


@dataclass
class Chunk:
    id: str
    source: str   # 文件名
    page: int     # 起始页码（从 1 开始）
    chapter: str  # 所属章
    title: str    # 条款标题，如「第 14 条（年假）」
    text: str     # 正文（检索和回答都用它）


def _table_to_markdown(rows: list[list]) -> str:
    rows = [[(c or "").replace("\n", " ").strip() for c in r] for r in rows]
    header, body = rows[0], rows[1:]
    lines = ["| " + " | ".join(header) + " |", "|" + " --- |" * len(header)]
    lines += ["| " + " | ".join(r) + " |" for r in body]
    return "\n".join(lines)


def _page_items(page) -> list[tuple[float, str]]:
    """返回 (y 坐标, 文本) 列表：普通文字按行，表格整块。表格区域内的文字不重复取。"""
    tables = page.find_tables().tables
    boxes = [pymupdf.Rect(t.bbox) for t in tables]
    items = [(t.bbox[1], _table_to_markdown(t.extract())) for t in tables]
    for x0, y0, x1, y1, text, *_ in page.get_text("blocks"):
        if any(pymupdf.Rect(x0, y0, x1, y1).intersects(b) for b in boxes):
            continue
        for i, line in enumerate(text.splitlines()):
            if line.strip():
                items.append((y0 + i * 0.01, line.strip()))
    return sorted(items, key=lambda x: x[0])


def _join(a: str, b: str) -> str:
    """把被排版换行切开的两行接回去：中日文直接拼，英文数字之间补空格。"""
    if a and b and a[-1].isascii() and a[-1].isalnum() and b[0].isascii() and b[0].isalnum():
        return a + " " + b
    return a + b


def _is_toc_page(lines: list[str]) -> bool:
    """目录页：很多行带「……」引导点（连续 2 个以上）。目录里的「第 X 条」不能当成正文。
    注意正文里也有单个「…」（如第２４条「…６時間」），所以只看连续的。"""
    return sum("……" in l for l in lines) >= 2


def _split_long(c: Chunk) -> list[Chunk]:
    """太长的块（主要是解说、长条文）切成不超过 MAX_CHARS 的几段，后面几段开头带上标题。
    优先在「項」的边界切（「。２ 前項…」这种：句号后紧跟项号），这样「ただし…」这样的但书
    不会和它所属的那一项分开；一项本身太长时才退回按句号切。"""
    if len(c.text) <= MAX_CHARS or c.text.lstrip().startswith("|"):
        return [c]
    paras = re.split(r"(?<=[。\n])(?=[２-９]|[１-９][０-９]\s)", c.text)
    units = []
    for p in paras:
        units += [p] if len(p) <= MAX_CHARS else re.split(r"(?<=。)", p)
    parts, buf = [], ""
    for u in units:
        if buf and len(buf) + len(u) > MAX_CHARS:
            parts.append(buf); buf = ""
        buf += u
    if buf:
        parts.append(buf)
    return [Chunk(c.id, c.source, c.page, c.chapter, c.title,
                  t if i == 0 else f"{c.title}（続き）{t}") for i, t in enumerate(parts)]


def parse_pdf(path: str | Path) -> list[Chunk]:
    path = Path(path)
    doc = pymupdf.open(path)
    chunks: list[Chunk] = []
    chapter, cur = "", None  # cur = [page, title, text]
    pending_title = ""       # 条文前单独一行的「（标题）」
    preamble: list[str] = []

    def flush():
        if cur:
            chunks.append(Chunk("", path.name, cur[0], chapter, cur[1], cur[2].strip()))

    for page in doc:
        items = [l for _, l in _page_items(page)]
        if _is_toc_page(items):
            continue
        for line in items:
            if PAGE_NO_RE.match(line) or (len(line) <= 2 and not CHAPTER_RE.match(line)):
                continue  # 页码、竖排图表拆出来的单字
            if TITLE_RE.match(line):
                pending_title = line
                continue
            if CHAPTER_RE.match(line):
                flush()
                chapter = re.sub(r"\s+", " ", line)
                cur = [page.number + 1, f"{chapter} 概要", ""]  # 章开头的说明文字
            elif ARTICLE_RE.match(line):
                flush()
                m = re.match(rf"^(第\s*{NUM}\s*条(?:（[^）]*）)?)", line)
                title = m.group(1)
                if pending_title and "（" not in title:
                    title += pending_title
                    line = pending_title + line
                cur = [page.number + 1, title, line]
            elif COMMENT_RE.match(line):         # 解说单独成块，和条文本身分开
                flush()
                art = re.sub(r"\s+", "", COMMENT_RE.match(line).group(1))
                cur = [page.number + 1, f"{art} 解説", line]
            elif line.startswith("|"):          # 表格：单独成段，保留换行
                if cur:
                    cur[2] += "\n" + line + "\n"
                else:
                    preamble.append(line)
            elif cur:
                cur[2] = cur[2] + line if cur[2].endswith("\n") else _join(cur[2], line)
            else:
                preamble.append(line)
            pending_title = ""
    flush()
    if preamble:  # 文档开头的标题、说明，也作为一块
        chunks.insert(0, Chunk("", path.name, 1, "", "前言", "".join(preamble)))
    chunks = [p for c in chunks if c.text for p in _split_long(c)]
    for i, c in enumerate(chunks):
        c.id = f"{path.stem}#{i}"
    return chunks


def embed_text(c: Chunk) -> str:
    """送去做向量化的文本：在正文前加上「文件 · 章」，让检索知道这段在讲什么。"""
    return f"【{Path(c.source).stem} · {c.chapter}】\n{c.text}"


if __name__ == "__main__":
    for c in parse_pdf(sys.argv[1]):
        print(f"--- {c.id} | p.{c.page} | {c.chapter} | {c.title} | {len(c.text)} 字")
        print(c.text[:300] + ("…" if len(c.text) > 300 else ""))
