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
from rag import ask
from rag.ask import answer

TYPE_NAMES = {"lookup": "直接查找", "table": "查表格", "multi": "多条件/计算", "none": "资料里没有", "ja": "日语提问",
              "blank": "模板空白", "comment": "解说", "zh": "中文问日语资料"}


def article_no(title: str) -> int | None:
    m = re.search(r"第\s*(\d+)\s*条", title or "")
    return int(m.group(1)) if m else None


def load_golden(path: str, type_: str | None = None, limit: int | None = None) -> list[dict]:
    golden = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    if type_:
        golden = [g for g in golden if g.get("type") == type_]
    return golden[:limit] if limit else golden


def eval_one(g: dict, chunks, vectors, k: int, rerank: int = 0, no_filter: bool = False, judge_fn=None) -> dict:
    """一道题：检索 → 回答 → 检查检索命中 →（可选）LLM 打分。命令行和网页的一键评测共用。"""
    res = answer(g["question"], chunks, vectors, k=k, source=None if no_filter else g["source"], rerank_n=rerank)
    got = {(h["source"], article_no(h["title"])) for h in res["hits"]}
    gold_arts = g.get("articles", [g["article"]] if "article" in g else [])
    # 需要的条款全部被检索到才算命中；「资料里没有」的题不算检索
    hit = all((g["source"], a) in got for a in gold_arts) if gold_arts else None
    j = judge_fn(g["question"], g["answer"], res["answer"]) if judge_fn else {"score": None, "reason": ""}
    return {"id": g["id"], "type": g.get("type", "-"), "question": g["question"], "gold": g["answer"],
            "answer": res["answer"], "hit": hit, "retrieval": ask.retrieval_label(), "score": j["score"], "reason": j["reason"],
            "retrieved": [h["title"] for h in res["hits"]],
            "retrieved_articles": sorted(a for _, a in got if a),
            "seconds": round(res["t_retrieve"] + res["t_generate"], 1)}


def format_row(r: dict, i: int, n: int) -> str:
    hit_s = "—" if r["hit"] is None else ("✅" if r["hit"] else "❌")
    return (f"\n=== [{i}/{n}] Q{r['id']}（{TYPE_NAMES.get(r['type'], r['type'])}）{r['question']}\n"
            f"标准答案：{r['gold']}\n模型回答：{r['answer']}\n"
            f"检索到：{[f'第{a}条' for a in r['retrieved_articles']]}  命中：{hit_s}  "
            f"得分：{r['score'] if r['score'] is not None else '-'}  {r['reason']}  （{r['seconds']}s）")


def _stat(rs):
    h = [r["hit"] for r in rs if r["hit"] is not None]
    s = [r["score"] for r in rs if r["score"] is not None]
    rec = f"{sum(h)}/{len(h)} = {sum(h) / len(h):.0%}" if h else "—"
    acc = f"{sum(s)}/{2 * len(s)} = {sum(s) / (2 * len(s)):.0%}" if s else "—"
    m = {"n": len(rs), "recall": round(sum(h) / len(h), 3) if h else None,
         "accuracy": round(sum(s) / (2 * len(s)), 3) if s else None}
    return rec, acc, m


def summarize(rows: list[dict], k: int, rerank: int, no_filter: bool, minutes: float) -> tuple[str, dict]:
    """按题型汇总 → (Markdown 表格, 数字指标)"""
    by_type = defaultdict(list)
    for r in rows:
        by_type[r["type"]].append(r)
    lines = [f"# 评测结果 {datetime.now():%Y-%m-%d %H:%M}",
             f"模型 {config.current()['model']} · 检索 {ask.retrieval_label()} · Top-K {k} · {f'Rerank {rerank}→{k}' if rerank else '无 Rerank'} · {'不过滤' if no_filter else '按文档过滤'} · {len(rows)} 题 · 用时 {minutes:.1f} 分钟", "",
             "| 题型 | 题数 | Recall@K | 正答率（0/1/2 打分） |", "| --- | --- | --- | --- |"]
    for t in list(TYPE_NAMES) + [t for t in by_type if t not in TYPE_NAMES]:
        if t in by_type:
            rec, acc, _ = _stat(by_type[t])
            lines.append(f"| {TYPE_NAMES.get(t, t)} | {len(by_type[t])} | {rec} | {acc} |")
    rec, acc, metrics = _stat(rows)
    lines.append(f"| **合计** | {len(rows)} | {rec} | {acc} |")
    wrong = [r for r in rows if r["score"] is not None and r["score"] < 2]
    if wrong:
        lines += ["", "## 没拿满分的题（请人工抽查）", ""]
        for r in wrong:
            miss = "检索没找到" if r["hit"] is False else "检索找到了，回答有问题"
            lines.append(f"- Q{r['id']}（{r['score']} 分，{miss}）{r['question']}：{r['reason']}")
    metrics["minutes"] = round(minutes, 1)
    return "\n".join(lines), metrics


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
    ap.add_argument("--retrieval", choices=ask.RETRIEVAL_MODES, help="检索方式：vector / bm25 / hybrid（默认 .env 的 RETRIEVAL）")
    ap.add_argument("--translate", action="store_true", help="中文/英文提问先翻成日语再检索")
    args = ap.parse_args()
    if args.retrieval or args.translate:
        ask.set_retrieval(args.retrieval, True if args.translate else None)

    golden = load_golden(args.path, args.type, args.limit)
    judge_fn = None
    if not args.no_judge:
        from eval.judge import judge as judge_fn

    chunks, vectors = store.load()
    rows, t_start = [], time.time()
    for i, g in enumerate(golden, 1):
        rows.append(eval_one(g, chunks, vectors, args.k, args.rerank, args.no_filter, judge_fn))
        print(format_row(rows[-1], i, len(golden)))

    summary, _ = summarize(rows, args.k, args.rerank, args.no_filter, (time.time() - t_start) / 60)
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
