"""把自写解析器切好的块导出成一个文本文件，块与块之间用「###」分隔，
方便上传到 Dify：在 Dify 里把「分段标识符」设成 ### ，就能得到和我们完全一样的切分。

用法：uv run python -m rag.export_chunks data/raw/樱花商事_员工手册.pdf
输出：data/export/<文件名>_按条切分.txt
"""
import sys
from pathlib import Path

from rag.parse import embed_text, parse_pdf

SEP = "\n###\n"

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    src = Path(sys.argv[1])
    chunks = parse_pdf(src)
    out = Path("data/export") / f"{src.stem}_按条切分.txt"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(SEP.join(embed_text(c) for c in chunks), encoding="utf-8")
    print(f"导出 {len(chunks)} 块 → {out}")
