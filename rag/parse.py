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
ARTICLE_RE = re.compile(rf"^第\s*{NUM}\s*条")
CHAPTER_RE = re.compile(rf"^(第\s*{NUM}\s*章|附\s*则$)")  # 「附则」也当成一章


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


def parse_pdf(path: str | Path) -> list[Chunk]:
    path = Path(path)
    doc = pymupdf.open(path)
    chunks: list[Chunk] = []
    chapter, cur = "", None  # cur = [page, title, text]
    preamble: list[str] = []

    def flush():
        if cur:
            n = len(chunks) + 1
            chunks.append(Chunk(f"{path.stem}#{n}", path.name, cur[0], chapter, cur[1], cur[2].strip()))

    for page in doc:
        for _, line in _page_items(page):
            if CHAPTER_RE.match(line):
                flush(); cur = None
                chapter = line
            elif ARTICLE_RE.match(line):
                flush()
                m = re.match(rf"^(第\s*{NUM}\s*条(?:（[^）]*）)?)", line)
                cur = [page.number + 1, m.group(1), line]
            elif line.startswith("|"):          # 表格：单独成段，保留换行
                if cur:
                    cur[2] += "\n" + line + "\n"
                else:
                    preamble.append(line)
            elif cur:
                cur[2] = cur[2] + line if cur[2].endswith("\n") else _join(cur[2], line)
            else:
                preamble.append(line)
    flush()
    if preamble:  # 文档开头的标题、说明，也作为一块
        chunks.insert(0, Chunk(f"{path.stem}#0", path.name, 1, "", "前言", "".join(preamble)))
    return chunks


def embed_text(c: Chunk) -> str:
    """送去做向量化的文本：在正文前加上「文件 · 章」，让检索知道这段在讲什么。"""
    return f"【{Path(c.source).stem} · {c.chapter}】\n{c.text}"


if __name__ == "__main__":
    for c in parse_pdf(sys.argv[1]):
        print(f"--- {c.id} | p.{c.page} | {c.chapter} | {c.title} | {len(c.text)} 字")
        print(c.text[:300] + ("…" if len(c.text) > 300 else ""))
