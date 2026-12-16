"""裁判靠不靠谱：拿人工打的分和裁判的分比一比（一致率）。

步骤：
  1. 导出打分表（人来填 human 列，0 / 1 / 2）：
       uv run python -m eval.judge_agreement --export eval/results/all_v4.jsonl
     → eval/results/human_labels.csv（用 Numbers / Excel 打开，填好后另存为 CSV，文件名不变）
  2. 比较（可以放好几个裁判的结果，比如 4B 旧标准、4B 新标准、32B 新标准）：
       uv run python -m eval.judge_agreement eval/results/human_labels.csv \\
           eval/results/all_v4.jsonl eval/results/all_v4.judge_v2_qwen3-4B.jsonl
     → 终端表格 + eval/results/judge_agreement.md

指标：
  完全一致 = 裁判分和人工分一样的比例（越高越好）
  差 1 分以内 = |裁判 - 人工| ≤ 1 的比例
  Kappa = 去掉「碰巧一致」之后的一致程度（Cohen's kappa，0.6 以上算比较可靠）
  偏差 = 裁判平均分 - 人工平均分（负数 = 裁判偏严，正数 = 偏松）
"""
import argparse
import csv
import json
from collections import Counter
from pathlib import Path

GOLDEN = "eval/golden_agent.jsonl"
FIELDS = ["id", "type", "question", "question_zh", "gold", "answer", "human", "note"]


def export(src: str, out: str):
    golden = {}
    if Path(GOLDEN).exists():
        golden = {g["id"]: g for g in map(json.loads, open(GOLDEN, encoding="utf-8")) if g}
    rows = [json.loads(line) for line in open(src, encoding="utf-8") if line.strip()]
    with open(out, "w", encoding="utf-8-sig", newline="") as f:  # utf-8-sig：Excel 打开不乱码
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for r in rows:
            w.writerow({"id": r["id"], "type": r.get("type", ""), "question": r["question"],
                        "question_zh": golden.get(r["id"], {}).get("question_zh", ""),
                        "gold": r["gold"], "answer": r["answer"] or r.get("error") or "", "human": "", "note": ""})
    print(f"已导出 {len(rows)} 题 → {out}\n在 human 列填 0 / 1 / 2（标准和裁判一样：只看问题问到的内容），填完存回同一个文件。")


def kappa(pairs: list[tuple[int, int]]) -> float | None:
    n = len(pairs)
    if not n:
        return None
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in (0, 1, 2)) / (n * n)
    return 1.0 if pe == 1 else (po - pe) / (1 - pe)


def compare(labels: str, judged: list[str]) -> str:
    human = {}
    for r in csv.DictReader(open(labels, encoding="utf-8-sig")):
        if r["human"].strip() in ("0", "1", "2"):
            human[int(r["id"])] = int(r["human"])
    if not human:
        raise SystemExit(f"{labels} 里 human 列还没有填分数")

    lines = [f"# 裁判一致率（人工打分 {len(human)} 题）\n",
             "| 裁判结果 | 裁判 | 完全一致 | 差 1 分以内 | Kappa | 偏差（裁判 - 人工） |",
             "|---|---|---|---|---|---|"]
    details = []
    for path in judged:
        rows = {r["id"]: r for r in map(json.loads, open(path, encoding="utf-8")) if r.get("score") is not None}
        pairs = [(human[i], rows[i]["score"]) for i in human if i in rows]
        if not pairs:
            continue
        n = len(pairs)
        exact = sum(a == b for a, b in pairs)
        near = sum(abs(a - b) <= 1 for a, b in pairs)
        bias = (sum(b for _, b in pairs) - sum(a for a, _ in pairs)) / n
        k = kappa(pairs)
        any_row = next(iter(rows.values()))
        who = f"{any_row.get('judge_model') or '（跑评测时的模型）'} 标准 {any_row.get('judge_prompt') or 'v1'}"
        lines.append(f"| {Path(path).name} | {who} | {exact}/{n}（{exact / n:.0%}） | {near}/{n}（{near / n:.0%}） | "
                     f"{k:.2f} | {bias:+.2f} |")
        diff = [f"- Q{i}：人工 {human[i]} / 裁判 {rows[i]['score']} — {rows[i]['reason'][:80]}"
                for i in sorted(human) if i in rows and rows[i]["score"] != human[i]]
        details.append(f"\n## {Path(path).name}：不一致的题（{len(diff)}）\n" + ("\n".join(diff) or "（没有）"))
    return "\n".join(lines) + "\n" + "\n".join(details) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="*")
    ap.add_argument("--export", metavar="JSONL", help="从这个结果文件导出人工打分表")
    ap.add_argument("--out", default="eval/results/human_labels.csv")
    args = ap.parse_args()
    if args.export:
        export(args.export, args.out)
        return
    if len(args.paths) < 2:
        raise SystemExit("用法：judge_agreement human_labels.csv 结果1.jsonl [结果2.jsonl ...]")
    md = compare(args.paths[0], args.paths[1:])
    print(md)
    Path("eval/results/judge_agreement.md").write_text(md, encoding="utf-8")
    print("已保存 → eval/results/judge_agreement.md")


if __name__ == "__main__":
    main()
