"""只测检索（不生成回答）：向量 / BM25 / 混合，× 日语提问 / 中文提问（翻译 or 不翻译），比 Recall@K。

不用生成回答，所以很快：50 题 × 几种方式，几分钟就跑完（中文翻译要调 LLM，每题一次，有缓存）。

用法：
  uv run python -m eval.run_retrieval                         # 默认：全部组合，K=3
  uv run python -m eval.run_retrieval --k 5
  uv run python -m eval.run_retrieval --rerank 15             # 每种组合都再加 Reranker（需要 Pod）
  uv run python -m eval.run_retrieval --no-translate          # 不调 LLM（只比 向量/BM25/混合）

数据：eval/golden_ja.jsonl
  日语提问 = question（中文题 Q44〜46 除外）
  中文提问 = question_zh（Q44〜46 本身就是中文）
  「资料里没有」的题（Q47〜50）没有正确条文，不参与统计。
命中 = 标准答案需要的条文全部在前 K 块里。
结果：eval/results/retrieval_latest_summary.md、retrieval_latest.jsonl
"""
import argparse
import json
import re
import time
from pathlib import Path

from rag import ask, config, store

SOURCE = "モデル就業規則.pdf"


def article_no(title: str) -> int | None:
    m = re.search(r"第\s*(\d+)\s*条", title or "")
    return int(m.group(1)) if m else None


def cases(path: str) -> list[dict]:
    out = []
    for g in map(json.loads, open(path, encoding="utf-8")):
        if not g.get("articles"):
            continue
        if g["type"] == "zh":
            out.append({"id": g["id"], "lang": "zh", "q": g["question"], "articles": g["articles"]})
            continue
        out.append({"id": g["id"], "lang": "ja", "q": g["question"], "articles": g["articles"]})
        if g.get("question_zh"):
            out.append({"id": g["id"], "lang": "zh", "q": g["question_zh"], "articles": g["articles"]})
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default="eval/golden_ja.jsonl")
    ap.add_argument("--k", type=int, default=config.TOP_K)
    ap.add_argument("--rerank", type=int, default=0, help="先取 N 块再用 Reranker 选 K 块（0 = 不用）")
    ap.add_argument("--modes", default="vector,bm25,hybrid")
    ap.add_argument("--no-translate", action="store_true", help="中文提问不做「翻成日语再检索」")
    args = ap.parse_args()

    chunks, vectors = store.load()
    cs = cases(args.path)
    modes = [m for m in args.modes.split(",") if m in ask.RETRIEVAL_MODES]
    combos = [(m, "ja", False) for m in modes] + [(m, "zh", False) for m in modes]
    if not args.no_translate:
        combos += [(m, "zh", True) for m in modes]

    rows, t0 = [], time.time()
    for mode, lang, tr in combos:
        for c in (x for x in cs if x["lang"] == lang):
            hits = ask.retrieve(c["q"], chunks, vectors, args.k, SOURCE, args.rerank, mode=mode, translate=tr)
            got = [article_no(h["title"]) for h in hits]
            first = next((i for i, a in enumerate(got, 1) if a in c["articles"]), None)
            rows.append({"mode": mode, "lang": lang, "translate": tr, "id": c["id"], "q": c["q"],
                         "query_ja": hits[0].get("query_ja") if hits else None, "articles": c["articles"],
                         "got": got, "hit": all(a in got for a in c["articles"]),
                         "top1": bool(got) and got[0] in c["articles"], "rr": 1 / first if first else 0.0})
        done = [r for r in rows if (r["mode"], r["lang"], r["translate"]) == (mode, lang, tr)]
        print(f"{mode:<7} {lang}{'→ja' if tr else '   '}  Recall@{args.k} {sum(r['hit'] for r in done)}/{len(done)}")

    name = {"ja": "日语提问", "zh": "中文提问"}
    lines = [f"# 检索对比（Recall@{args.k}{f'，Rerank {args.rerank}→{args.k}' if args.rerank else ''}）\n",
             f"模型 {config.current()['label']}（翻译用）· 向量 {config.EMB_MODEL} · BM25 分词 {ask.bm25.TOKENIZER} · "
             f"{time.strftime('%Y-%m-%d %H:%M')} · 用时 {(time.time() - t0) / 60:.1f} 分钟\n",
             f"每格：Recall@{args.k} · 第 1 名就对（Top1）· MRR（正确条文排第几名的倒数的平均，1.00 = 每次都排第 1）\n",
             "| 提问 | " + " | ".join(modes) + " |", "|---|" + "---|" * len(modes)]
    for lang, tr in [("ja", False), ("zh", False)] + ([] if args.no_translate else [("zh", True)]):
        cells = []
        for m in modes:
            rs = [r for r in rows if (r["mode"], r["lang"], r["translate"]) == (m, lang, tr)]
            n_ = max(len(rs), 1)
            cells.append(f"{sum(r['hit'] for r in rs) / n_:.0%} · {sum(r['top1'] for r in rs) / n_:.0%} · {sum(r['rr'] for r in rs) / n_:.2f}")
        lines.append(f"| {name[lang]}{' → 翻成日语' if tr else ''} | " + " | ".join(cells) + " |")

    lines.append("\n## 没命中的题")
    for (m, lang, tr) in combos:
        miss = [r for r in rows if (r["mode"], r["lang"], r["translate"]) == (m, lang, tr) and not r["hit"]]
        if miss:
            lines.append(f"\n**{m} · {name[lang]}{' → 日语' if tr else ''}**（{len(miss)}）")
            lines += [f"- Q{r['id']} 需要第{r['articles']}条，检索到 {r['got']}：{r['q']}"
                      + (f" → 「{r['query_ja']}」" if r["query_ja"] else "") for r in miss]
    md = "\n".join(lines) + "\n"
    print("\n" + md)
    out = Path("eval/results")
    out.mkdir(parents=True, exist_ok=True)
    (out / "retrieval_latest_summary.md").write_text(md, encoding="utf-8")
    with open(out / "retrieval_latest.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"汇总：{out / 'retrieval_latest_summary.md'}")


if __name__ == "__main__":
    main()
