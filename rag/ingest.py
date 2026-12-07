"""建索引：解析 PDF → 切分 → 向量化 → 保存到 data/index/。

用法：uv run python -m rag.ingest data/raw/樱花商事_员工手册.pdf [更多 PDF ...]
"""
import sys
import time
from dataclasses import asdict

from rag import store
from rag.parse import embed_text, parse_pdf


def main(paths: list[str]):
    chunks = []
    for p in paths:
        cs = parse_pdf(p)
        print(f"[parse] {p}: {len(cs)} 块")
        chunks += cs
    t0 = time.time()
    vectors = store.embed([embed_text(c) for c in chunks])
    print(f"[embed] {len(chunks)} 块，向量维度 {vectors.shape[1]}，耗时 {time.time() - t0:.1f}s")
    store.save([asdict(c) for c in chunks], vectors)
    print("[save] 已保存到 data/index/")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    main(sys.argv[1:])
