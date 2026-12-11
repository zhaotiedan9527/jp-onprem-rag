"""评测：对 golden 集里的每道题「检索 → 回答 → LLM 打分」，按题型统计 Recall@K 和正答率。

用法：
  uv run python -m eval.run_eval                     # 全部 53 题
  uv run python -m eval.run_eval --type table        # 只跑某一类：lookup / table / multi / none / ja
  uv run python -m eval.run_eval --limit 5           # 只跑前 5 题（先试一下）
  uv run python -m eval.run_eval --no-judge          # 不打分，只看检索和回答

题型：
  lookup 直接查找    table 查表格    multi 多条件/计算/例外
  none   资料里没有（考模型会不会编造）    ja 日语提问
"""
import argparse
import json
import re
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from rag import config, store
from rag.ask import answer

TYPE_NAMES = {"lookup": "直接查找", "table": "查表格", "multi": "多条件/计算", "none": "资料里没有", "ja": "日语提问",
              "blank": "模板空白", "comment": "解说", "zh": "中文问日语资料"}


def article_no(title: str) -> int | None:
    m = re.search(r"第\s*(\d+)\s*条", title or "")
    return int(m.group(1)) if m else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default="eval/golden_zh.jsonl")
    ap.add_argument("--type", help="只跑某一类题")
    ap.add_argument("--limit", type=int, help="只跑前 N 题")
    ap.add_argument("--no-judge", action="store_true", help="不用 LLM 打分")
    ap.add_argument("--k", type=int, default=config.TOP_K, help="检索 Top-K（默认取 .env 的 TOP_K）")
    ap.add_argument("--rerank", type=int, default=0, metavar="N",
                    help="先向量检索 N 块，再用 reranker 选出 K 块（如 --rerank 15）；默认 0 = 不用")
    ap.add_argument("--no-filter", action="store_true", help="不按文档过滤，在所有文档里一起检索（对比用）")
    args = ap.parse_args()

    golden = [json.loads(l) for l in open(args.path, encoding="utf-8") if l.strip()]
    if args.type:
        golden = [g for g in golden if g.get("type") == args.type]
    if args.limit:
        golden = golden[: args.limit]
    if not args.no_judge:
        from eval.judge import judge

    chunks, vectors = store.load()
    rows, t_start = [], time.time()
    for i, g in enumerate(golden, 1):
        res = answer(g["question"], chunks, vectors, k=args.k, source=None if args.no_filter else g["source"], rerank_n=args.rerank)
        got = {(h["source"], article_no(h["title"])) for h in res["hits"]}
        gold_arts = g.get("articles", [g["article"]] if "article" in g else [])
        # 需要的条款全部被检索到才算命中；「资料里没有」的题不算检索
        hit = all((g["source"], a) in got for a in gold_arts) if gold_arts else None
        j = judge(g["question"], g["answer"], res["answer"]) if not args.no_judge else {"score": None, "reason": ""}
        rows.append({"id": g["id"], "type": g.get("type", "-"), "question": g["question"], "gold": g["answer"],
                     "answer": res["answer"], "hit": hit, "score": j["score"], "reason": j["reason"],
                     "retrieved": [h["title"] for h in res["hits"]],
                     "seconds": round(res["t_retrieve"] + res["t_generate"], 1)})
        r = rows[-1]
        print(f"\n=== [{i}/{len(golden)}] Q{g['id']}（{TYPE_NAMES.get(r['type'], r['type'])}）{g['question']}")
        print(f"标准答案：{g['answer']}")
        print(f"模型回答：{res['answer']}")
        hit_s = "—" if hit is None else ("✅" if hit else "❌")
        print(f"检索到：{[f'第{a}条' if a else '-' for _, a in sorted(got, key=lambda x: x[1] or 0)]}  命中：{hit_s}  "
              f"得分：{r['score'] if r['score'] is not None else '-'}  {r['reason']}  （{r['seconds']}s）")

    # ---- 按题型汇总 ----
    by_type = defaultdict(list)
    for r in rows:
        by_type[r["type"]].append(r)
    lines = [f"# 评测结果 {datetime.now():%Y-%m-%d %H:%M}",
             f"模型 {config.LLM_MODEL} · Top-K {args.k} · {f'Rerank {args.rerank}→{args.k}' if args.rerank else '无 Rerank'} · {'不过滤' if args.no_filter else '按文档过滤'} · {len(rows)} 题 · 用时 {(time.time() - t_start) / 60:.1f} 分钟", "",
             "| 题型 | 题数 | Recall@K | 正答率（0/1/2 打分） |", "| --- | --- | --- | --- |"]

    def stat(rs):
        h = [r["hit"] for r in rs if r["hit"] is not None]
        s = [r["score"] for r in rs if r["score"] is not None]
        rec = f"{sum(h)}/{len(h)} = {sum(h) / len(h):.0%}" if h else "—"
        acc = f"{sum(s)}/{2 * len(s)} = {sum(s) / (2 * len(s)):.0%}" if s else "—"
        return rec, acc

    for t in list(TYPE_NAMES) + [t for t in by_type if t not in TYPE_NAMES]:
        if t in by_type:
            rec, acc = stat(by_type[t])
            lines.append(f"| {TYPE_NAMES.get(t, t)} | {len(by_type[t])} | {rec} | {acc} |")
    rec, acc = stat(rows)
    lines.append(f"| **合计** | {len(rows)} | {rec} | {acc} |")
    wrong = [r for r in rows if r["score"] is not None and r["score"] < 2]
    if wrong:
        lines += ["", "## 没拿满分的题（请人工抽查）", ""]
        for r in wrong:
            miss = "检索没找到" if r["hit"] is False else "检索找到了，回答有问题"
            lines.append(f"- Q{r['id']}（{r['score']} 分，{miss}）{r['question']}：{r['reason']}")
    summary = "\n".join(lines)
    print("\n" + summary)

    out = Path("eval/results")
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "latest.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out / "latest_summary.md").write_text(summary + "\n", encoding="utf-8")
    print(f"\n明细：{out / 'latest.jsonl'}    汇总：{out / 'latest_summary.md'}")


if __name__ == "__main__":
    main()
