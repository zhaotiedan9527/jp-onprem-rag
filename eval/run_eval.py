"""评测：对 golden 集里的每道题检索 + 回答，统计 Recall@K，并把回答和标准答案并排打印出来供人工打分。
（第 3 周会加上 LLM 自动打分）

用法：uv run python -m eval.run_eval [eval/golden_zh.jsonl]
"""
import json
import re
import sys
from pathlib import Path

from rag import config, store
from rag.ask import answer


def article_no(title: str) -> int | None:
    m = re.search(r"第\s*(\d+)\s*条", title or "")
    return int(m.group(1)) if m else None


def main(path: str):
    golden = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    chunks, vectors = store.load()
    hit_count = 0
    rows = []
    for g in golden:
        res = answer(g["question"], chunks, vectors)
        got = [(h["source"], article_no(h["title"])) for h in res["hits"]]
        hit = (g["source"], g["article"]) in got
        hit_count += hit
        rows.append((g, res, hit))
        print(f"\n=== Q{g['id']}: {g['question']}")
        print(f"标准答案：{g['answer']}（第 {g['article']} 条）")
        print(f"模型回答：{res['answer']}")
        print(f"检索到：{[f'第{a}条' if a else '-' for _, a in got]}  命中正确条款：{'✅' if hit else '❌'}  "
              f"耗时 {res['t_retrieve'] + res['t_generate']:.1f}s")
    print(f"\n==== Recall@{config.TOP_K}: {hit_count}/{len(golden)} = {hit_count / len(golden):.0%}")

    out = Path("eval/results")
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "latest.jsonl", "w", encoding="utf-8") as f:
        for g, res, hit in rows:
            f.write(json.dumps({"id": g["id"], "question": g["question"], "gold": g["answer"],
                                "answer": res["answer"], "hit": hit,
                                "retrieved": [h["title"] for h in res["hits"]]}, ensure_ascii=False) + "\n")
    print(f"结果已保存到 {out / 'latest.jsonl'}，请对照标准答案按 0/1/2 打分")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "eval/golden_zh.jsonl")
