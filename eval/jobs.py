"""网页「一键评测」的后台任务。

评测要跑 10～60 分钟，不能让浏览器等一个 HTTP 请求，所以：
  POST /eval/runs  → 这里开一个后台线程开始跑，马上返回 run_id
  GET  /eval/runs/{id}/log?offset=N → 网页每秒来取一次新日志和进度
每题跑完就写进数据库（app.eval_results），日志同时写到 eval/results/runs/{id}.log，可以下载。
同一时间只允许一个评测：Ollama / GPU 同时跑两个会互相拖慢，计时也不准。
"""
import json
import threading
import time
import traceback
from pathlib import Path

from eval import run_agent_eval, run_eval
from eval.judge import judge_model, judge_prompt_version
from rag import agent, appdb, ask, config

EVAL_DIR = Path("eval")
RUNS_DIR = Path("eval/results/runs")


def datasets() -> list[dict]:
    """eval/golden_*.jsonl 的列表。文件名带 agent 的是 Agent 评测集，其余是 RAG 评测集"""
    out = []
    for p in sorted(EVAL_DIR.glob("golden_*.jsonl")):
        n = sum(1 for line in open(p, encoding="utf-8") if line.strip())
        out.append({"name": p.name, "kind": "agent" if "agent" in p.name else "rag", "questions": n})
    return out


class _Job:
    def __init__(self, run_id: int):
        self.run_id = run_id
        self.lines: list[str] = []
        self.cancel = threading.Event()
        self.log_path = RUNS_DIR / f"{run_id}.log"

    def log(self, text: str):
        for line in text.split("\n"):
            self.lines.append(line)
        with open(self.log_path, "a", encoding="utf-8") as f:
            f.write(text + "\n")


_lock = threading.Lock()
_current: _Job | None = None


def current_run_id() -> int | None:
    return _current.run_id if _current else None


def start(kind: str, dataset: str, chunks, vectors, *, limit: int | None = None, judge: bool = True,
          prefetch: str = "all", k: int = 3, rerank: int = 0, retrieval: str | None = None, translate: bool = False) -> int:
    """开始一次评测，返回 run_id。已经有评测在跑 → RuntimeError"""
    global _current
    if dataset not in {d["name"] for d in datasets()}:
        raise ValueError(f"评测集不存在：{dataset}")
    path = str(EVAL_DIR / dataset)
    golden = (run_agent_eval if kind == "agent" else run_eval).load_golden(path, limit=limit)
    modes = (list(agent.PREFETCH_MODES) if prefetch == "matrix" else [prefetch]) if kind == "agent" else [None]
    params = {"model": config.current()["model"], "label": config.current()["label"], "backend": config.current()["backend"], "judge": judge_model() if judge else None, "judge_prompt": judge_prompt_version() if judge else None,
              "limit": limit, "questions": len(golden), "retrieval": retrieval or ask.RETRIEVAL, "translate": translate}
    params["k"] = k
    if kind == "agent":
        params["prefetch"] = prefetch
        params["prompt"] = agent.prompt_version()
    else:
        params["rerank"] = rerank
    with _lock:
        if _current is not None:
            raise RuntimeError(f"評価 #{_current.run_id} が実行中です。終わるまで待つか、中止してください。")
        run_id = appdb.create_run(kind, dataset, params, len(golden) * len(modes))
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        _current = job = _Job(run_id)
    threading.Thread(target=_run, args=(job, kind, golden, modes, chunks, vectors, judge, k, rerank, retrieval, translate),
                     daemon=True, name=f"eval-{run_id}").start()
    return run_id


def _run(job: _Job, kind, golden, modes, chunks, vectors, judge, k, rerank, retrieval=None, translate=False):
    global _current
    ask.set_retrieval(retrieval, translate, k)  # 只影响这个后台线程（Agent 的 search_rules 也用这个 K）
    judge_fn = None
    if judge:
        from eval.judge import judge as judge_fn
    rows, t0, status, error = [], time.time(), "done", None
    job.log(f"# 評価 #{job.run_id} 開始：{kind} · モデル {config.current()['label']}（{config.current()['model']}） · {len(golden)} 題 × {len(modes)} モード")
    try:
        for mode in modes:
            for i, g in enumerate(golden, 1):
                if job.cancel.is_set():
                    raise InterruptedError
                if kind == "agent":
                    row = run_agent_eval.eval_one(g, chunks, vectors, mode, judge_fn)
                    text = run_agent_eval.format_row(row, i, len(golden))
                    checks = {key: row[key] for key in ("tools", "tool_ok", "tool_ok_model", "n_model_calls", "article_hit",
                                                        "grounded", "unsupported_articles", "leak", "lang_ok", "facts_ok", "facts_missing", "error")}
                else:
                    row = run_eval.eval_one(g, chunks, vectors, k, rerank, False, judge_fn)
                    text = run_eval.format_row(row, i, len(golden))
                    checks = {"hit": row["hit"], "retrieved": row["retrieved"]}
                rows.append(row)
                job.log(text)
                appdb.add_result(job.run_id, row, checks)
    except InterruptedError:
        status = "cancelled"
        job.log("\n## 中止されました（ここまでの結果で集計します）")
    except Exception as e:  # LLM / DB の接続エラーなど
        status, error = "failed", f"{type(e).__name__}: {e}"
        job.log("\n## エラーで停止\n" + traceback.format_exc())
    try:
        summary, metrics = None, None
        if rows:
            minutes = (time.time() - t0) / 60
            if kind == "agent":
                summary, metrics = run_agent_eval.summarize(rows, modes, len(golden), minutes)
            else:
                summary, metrics = run_eval.summarize(rows, k, rerank, False, minutes)
            job.log("\n" + summary)
            with open(RUNS_DIR / f"{job.run_id}.jsonl", "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
        appdb.finish_run(job.run_id, status, metrics, summary, error)
    finally:
        with _lock:
            _current = None


def cancel(run_id: int) -> bool:
    if _current and _current.run_id == run_id:
        _current.cancel.set()
        return True
    return False


def read_log(run_id: int, offset: int = 0) -> list[str]:
    """运行中：从内存取；结束后：从日志文件取"""
    job = _current
    if job and job.run_id == run_id:
        return job.lines[offset:]
    p = RUNS_DIR / f"{run_id}.log"
    if not p.exists():
        return []
    return p.read_text(encoding="utf-8").rstrip("\n").split("\n")[offset:]
