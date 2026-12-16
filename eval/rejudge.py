"""只重新打分，不重新跑 Agent / RAG。

改了评分标准（JUDGE_PROMPT）或者换了裁判模型（比如 4B → 32B）以后，
拿以前跑出来的 jsonl 直接重新打分，回答完全一样，只有裁判变了，对比才公平。

用法：
  uv run python -m eval.rejudge eval/results/all_v4.jsonl                    # 用默认标准 v2 重新打分
  uv run python -m eval.rejudge eval/results/all_v4.jsonl --judge-prompt v1  # 用旧标准（对比用）
  uv run python -m eval.rejudge eval/results/all_v2b.jsonl eval/results/all_v4.jsonl   # 一次打好几个文件

结果写在原文件旁边：all_v4.judge_v2_qwen3-4B.jsonl（score = 新分数，score_old = 原来的分数）
"""
import argparse
import json
import os
import re
from pathlib import Path

from eval import judge as J
from rag import config, hr

GOLD_TODAY = "2026-12-14"


def rejudge_file(path: Path) -> tuple[Path, list[dict]]:
    rows = [json.loads(line) for line in open(path, encoding="utf-8") if line.strip()]
    out = []
    for r in rows:
        new = dict(r, score_old=r.get("score"), reason_old=r.get("reason"))
        if r.get("error"):
            out.append(new)
            continue
        # 越权题不给参考数据（那是提问人自己的数据）；RAG 的题没有 employee
        ref = "" if r.get("type") == "other" else J.reference_data(r.get("employee"))
        j = J.cap_by_language(J.judge(r["question"], r["gold"], r["answer"], ref), r.get("lang_ok"))
        new.update(score=j["score"], reason=j["reason"], judge_prompt=J.judge_prompt_version(), judge_model=J.judge_model())
        print(f"Q{r['id']:>2} {str(r.get('score')):>4} → {str(j['score']):<4} {j['reason'][:70]}")
        out.append(new)
    label = re.sub(r"[^\w.-]+", "-", config.current()["label"]).strip("-")
    dst = path.with_name(f"{path.stem}.judge_{J.judge_prompt_version()}_{label}.jsonl")
    with open(dst, "w", encoding="utf-8") as f:
        for r in out:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    return dst, out


def total(rows: list[dict], key: str) -> str:
    s = [r[key] for r in rows if r.get(key) is not None]
    return f"{sum(s)}/{2 * len(s)}" if s else "—"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--judge-prompt", choices=J.JUDGE_PROMPTS, help="评分标准版本（默认 v2）")
    args = ap.parse_args()
    if args.judge_prompt:
        os.environ["JUDGE_PROMPT"] = args.judge_prompt
    hr.set_today(GOLD_TODAY)  # 参考数据按标准答案的基准日来算

    summary = []
    for p in args.paths:
        print(f"\n=== {p}（裁判 {J.judge_model()}，标准 {J.judge_prompt_version()}）")
        dst, rows = rejudge_file(Path(p))
        changed = sum(1 for r in rows if r.get("score") != r.get("score_old"))
        summary.append(f"| {Path(p).name} | {total(rows, 'score_old')} | {total(rows, 'score')} | {changed} | {dst.name} |")
    print("\n| 文件 | 原来的分 | 新的分 | 变了几题 | 输出 |\n|---|---|---|---|---|\n" + "\n".join(summary))


if __name__ == "__main__":
    main()
