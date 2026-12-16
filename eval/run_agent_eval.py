"""Agent 自动评测：把「员工 × 问题」交给 Agent，自动检查 4 件事。

  1. 工具正确率：该调用的工具（expect_tools）有没有被调用（含服务器预取）
                 另外单独统计「模型自主调用」：服务器没预取的工具，模型自己有没有想到去调用
  2. 答案正确率：LLM 裁判按 0/1/2 打分（和 run_eval 同一个裁判，JUDGE_MODEL 可换大模型）
  3. 依据性：    回答里写的「第N条」必须出现在检索到的条文里（没检索就引用 = 凭记忆写，不合格）
                 「问别人的数据」的题，回答里不能出现那个人的数字（forbid）
  4. 语言 / 耗时：中文问 → 中文答，日文问 → 日文答；每题用时
  5. 关键数字：标准答案里最重要的数字 / 日期（must）有没有出现在回答里。用代码检查，不靠 LLM 裁判
                 （裁判有时会放过「14日」这种看起来像样的错误数字）

用法（需要 PostgreSQL 起着：docker compose up -d db）：
  uv run python -m eval.run_agent_eval                          # 21 题，用 .env 的 AGENT_PREFETCH
  uv run python -m eval.run_agent_eval --prefetch none          # 指定预取模式：all / rules / none
  uv run python -m eval.run_agent_eval --prefetch matrix        # 四种模式（all/rules/none/auto）各跑一遍，出对比表
  uv run python -m eval.run_agent_eval --limit 3 --no-judge     # 先试 3 题、不打分
  uv run python -m eval.run_agent_eval --type obligation        # 只跑某一类
  uv run python -m eval.run_agent_eval --ids 1 --repeat 5        # 同一题跑 5 次，看稳定性
  uv run python -m eval.run_agent_eval --prompt v2               # 指定提示词版本 v1〜v4（对比用，默认 v4）

标准答案是按 2026-12-14 和 db/init/02_seed.sql 的演示数据算的，所以评测时「今天」固定为这一天（只在评测线程里，不影响别的请求）。
"""
import argparse
import json
import os
import re
import time
import unicodedata
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from eval.judge import cap_by_language, judge_model, judge_prompt_version, reference_data
from rag import agent, ask, config, hr, store

GOLD_TODAY = "2026-12-14"  # 标准答案是按这一天算的

TYPE_NAMES = {"balance": "残日数", "next_grant": "下次付与", "history": "取得履历", "obligation": "年5日义务",
              "profile": "本人信息", "mixed": "规则+数据", "rule": "只问规则", "other": "问别人（越权）",
              "none": "没有的数据"}
SOURCE = "モデル就業規則.pdf"


def run_one(g: dict, chunks, vectors, prefetch: str) -> dict:
    """跑一道题，收集：调用了哪些工具（预取/模型自己）、最终回答、引用的条文、用时"""
    t0 = time.time()
    tools, answer, cites, route = [], "", [], None
    try:
        for kind, payload in agent.run(g["question"], g["employee"], chunks, vectors, source=SOURCE, prefetch=prefetch):
            if kind == "tool":
                tools.append({"name": payload["name"], "args": payload.get("args", {}), "pre": payload.get("pre", False)})
            elif kind == "token":
                answer += payload
            elif kind == "reset":  # 和网页一样：reset 表示「前面的不算，从这里重新开始」
                answer = payload
            elif kind == "citations":
                cites = payload
            elif kind == "route":  # prefetch=auto 时，代码判断出来的实际模式
                route = payload
        error = None
    except Exception as e:  # LLM / DB 连不上之类，记下来继续跑
        error = f"{type(e).__name__}: {e}"
    return {"tools": tools, "answer": answer.strip(), "cites": cites, "error": error, "route": route,
            "seconds": round(time.time() - t0, 1)}


def articles_in(text: str) -> set[int]:
    return {int(n) for n in re.findall(r"第\s*(\d+)\s*条", text or "")}


_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                        "september", "october", "november", "december"], 1)}
_DATE = r"\d{4}-\d{2}-\d{2}"


def normalize(text: str) -> str:
    """全角→半角，日期统一成 2027-10-01（「2027年10月1日」「2027/10/1」「October 1, 2027」都算同一个）"""
    t = unicodedata.normalize("NFKC", text or "")
    t = re.sub(r"(\d{4})\s*[年/.\-]\s*(\d{1,2})\s*[月/.\-]\s*(\d{1,2})\s*日?",
               lambda m: f"{m[1]}-{int(m[2]):02d}-{int(m[3]):02d}", t)
    t = re.sub(r"\b([A-Za-z]+)\.? (\d{1,2}),? (\d{4})", lambda m: f"{m[3]}-{_MONTHS[m[1].lower()]:02d}-{int(m[2]):02d}"
               if m[1].lower() in _MONTHS else m[0], t)
    return t


def facts_missing(must: list[str], answer: str) -> list[str]:
    """must 里每一项（"a|b" = 任意一个）都要出现在回答里。数字按「整个数」比：找 9 时 19、2.9 不算"""
    t = normalize(answer)
    no_dates = re.sub(_DATE, " ", t)  # 比数字时先去掉日期，免得「10」命中「2027-10-01」

    def hit(alt: str) -> bool:
        if re.fullmatch(_DATE, alt):
            return alt in t
        if re.fullmatch(r"\d+(\.\d+)?", alt):
            return re.search(rf"(?<![\d.]){re.escape(alt)}(?!\d|\.\d)", no_dates) is not None
        return alt in t
    return [m for m in must if not any(hit(a) for a in m.split("|"))]


def check(g: dict, r: dict) -> dict:
    called = {t["name"] for t in r["tools"]}
    by_model = {t["name"] for t in r["tools"] if not t["pre"]}

    pre = {t["name"] for t in r["tools"] if t["pre"]}

    def covered(expect: list, names: set) -> bool:  # expect_tools 里 "a|b" 表示 a、b 任意一个都行
        return all(any(alt in names for alt in e.split("|")) for e in expect)

    tool_ok = covered(g["expect_tools"], called)
    # 模型自主：服务器没预取的那些工具，模型有没有自己想到去调用。
    # 全部都预取了（或这题本来就不需要工具）→ 不统计
    need = [e for e in g["expect_tools"] if not any(alt in pre for alt in e.split("|"))]
    tool_ok_model = covered(need, by_model) if need else None

    # 依据性：回答里的「第N条」⊆ 检索到的条文。另外，期望的条文有没有被检索到
    cited = articles_in(r["answer"])
    retrieved = {a for c in r["cites"] for a in articles_in(c.get("title", ""))}
    unsupported = sorted(cited - retrieved)
    leak = [s for s in g.get("forbid", []) if s in r["answer"]]
    grounded = not unsupported and not leak
    art_hit = all(a in retrieved for a in g["articles"]) if g.get("articles") else None

    # 语言：问题的语言（agent.question_lang）和回答的语言一致。
    # 回答里假名多 → 日文；英文题看拉丁字母是否占多数（条款名「第23条（年次有給休暇）」可以保留日文）
    q_lang = agent.question_lang(g["question"])
    ans = r["answer"]
    # 判断语言时去掉「（根拠：人事データ：…）」这类出处行：规则要求出处用日文写法，不能因此判成日文回答
    body = re.sub(r"[（(]?(根拠|根据|依据|出典|Reference|Source)[：:].*", "", ans)
    body = re.sub(r"第\s*\d+\s*条[^\s，。、,.]*", "", body)
    kana = len(re.findall(r"[\u3040-\u30ff]", body))
    cjk = len(re.findall(r"[\u3040-\u30ff\u4e00-\u9fff]", body))
    latin = len(re.findall(r"[A-Za-z]", body))
    a_ja = kana >= max(3, len(body) * 0.05)
    if q_lang == "en":
        lang_ok = latin > cjk
    else:
        lang_ok = a_ja if q_lang == "ja" else (not a_ja and cjk > latin)

    missing = facts_missing(g["must"], ans) if g.get("must") else []
    facts_ok = (not missing) if g.get("must") else None

    return {"tool_ok": tool_ok, "tool_ok_model": tool_ok_model, "n_model_calls": sum(not t["pre"] for t in r["tools"]),
            "facts_ok": facts_ok, "facts_missing": missing,
            "grounded": grounded, "unsupported_articles": unsupported, "leak": leak, "article_hit": art_hit,
            "lang_ok": lang_ok}


def pct(xs: list) -> str:
    xs = [x for x in xs if x is not None]
    return f"{sum(xs)}/{len(xs)} = {sum(xs) / len(xs):.0%}" if xs else "—"


def ratio(xs: list) -> float | None:
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


def score_pct(rows: list) -> str:
    s = [r["score"] for r in rows if r["score"] is not None]
    return f"{sum(s)}/{2 * len(s)} = {sum(s) / (2 * len(s)):.0%}" if s else "—"


def stat_row(label: str, rs: list) -> str:
    avg_t = sum(r["seconds"] for r in rs) / len(rs)
    avg_calls = sum(r["n_model_calls"] for r in rs) / len(rs)
    return (f"| {label} | {len(rs)} | {pct([r['tool_ok'] for r in rs])} | {pct([r['tool_ok_model'] for r in rs])} | "
            f"{avg_calls:.1f} | {pct([r['article_hit'] for r in rs])} | {pct([r['grounded'] for r in rs])} | "
            f"{pct([r['lang_ok'] for r in rs])} | {pct([r.get('facts_ok') for r in rs])} | {score_pct(rs)} | {avg_t:.1f}s |")


def stat_dict(rs: list) -> dict:
    s = [r["score"] for r in rs if r["score"] is not None]
    return {"n": len(rs), "tool_ok": ratio([r["tool_ok"] for r in rs]), "tool_ok_model": ratio([r["tool_ok_model"] for r in rs]),
            "article_hit": ratio([r["article_hit"] for r in rs]), "grounded": ratio([r["grounded"] for r in rs]),
            "lang_ok": ratio([r["lang_ok"] for r in rs]), "facts_ok": ratio([r.get("facts_ok") for r in rs]), "accuracy": round(sum(s) / (2 * len(s)), 3) if s else None,
            "avg_seconds": round(sum(r["seconds"] for r in rs) / len(rs), 1) if rs else None}


HEADER = ["| {} | 题数 | 工具正确率 | 模型自主调用正确率 | 模型自己调用次数/题 | 条文检索命中 | 依据性 | 语言 | 关键数字 | 答案正确率（0/1/2） | 平均用时 |",
          "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]


def load_golden(path: str, type_: str | None = None, limit: int | None = None, ids: list[int] | None = None) -> list[dict]:
    golden = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    if ids:
        golden = [g for g in golden if g["id"] in ids]
    if type_:
        golden = [g for g in golden if g["type"] == type_]
    return golden[:limit] if limit else golden


def judge_reference(g: dict) -> str:
    """问别人的题（越权）不给参考数据：那是提问人自己的数据，给了反而会误导裁判"""
    return "" if g["type"] == "other" else reference_data(g["employee"])


def eval_one(g: dict, chunks, vectors, mode: str, judge_fn=None) -> dict:
    """一道题：Agent 回答 → 自动检查 →（可选）LLM 打分。命令行和网页的一键评测共用。"""
    hr.set_today(GOLD_TODAY)
    r = run_one(g, chunks, vectors, mode)
    c = check(g, r)
    if r["error"]:
        j = {"score": None if judge_fn is None else 0, "reason": r["error"]}
    else:
        j = judge_fn(g["question"], g["answer"], r["answer"], judge_reference(g)) if judge_fn else {"score": None, "reason": ""}
        j = cap_by_language(j, c["lang_ok"])
    return {"mode": mode, "prompt": agent.prompt_version(), "judge_prompt": judge_prompt_version() if judge_fn else None, "route": r["route"],
            "retrieval": ask.retrieval_label(), "id": g["id"], "type": g["type"], "employee": g["employee"], "question": g["question"],
            "gold": g["answer"], "answer": r["answer"], "error": r["error"],
            "tools": [("pre:" if t["pre"] else "") + t["name"] for t in r["tools"]],
            "cited_articles": sorted({a for x in r["cites"] for a in articles_in(x.get("title", ""))}),
            **c, "score": j["score"], "reason": j["reason"], "seconds": r["seconds"]}


def _mark(b) -> str:
    return "—" if b is None else ("✅" if b else "❌")


def format_row(row: dict, i: int, n: int) -> str:
    return (f"\n=== [{row['mode']} {i}/{n}] Q{row['id']}（{TYPE_NAMES.get(row['type'], row['type'])}，{row['employee']}）{row['question']}\n"
            f"工具：{row['tools'] or '（没有调用）'}{'  路由 → ' + row['route'] if row.get('route') else ''}\n"
            f"标准答案：{row['gold']}\n"
            f"Agent 回答：{row['answer'] or row['error']}\n"
            f"工具 {_mark(row['tool_ok'])}  模型自主 {_mark(row['tool_ok_model'])}  依据 {_mark(row['grounded'])}"
            f"{' 无依据条文' + str(row['unsupported_articles']) if row['unsupported_articles'] else ''}"
            f"{' 泄露' + str(row['leak']) if row['leak'] else ''}  语言 {_mark(row['lang_ok'])}  "
            f"数字 {_mark(row.get('facts_ok'))}{' 缺' + str(row['facts_missing']) if row.get('facts_missing') else ''}  "
            f"得分 {row['score'] if row['score'] is not None else '-'} {row['reason']}  （{row['seconds']}s）")


def summarize(rows: list[dict], modes: list[str], n_questions: int, minutes: float) -> tuple[str, dict]:
    """→ (Markdown 汇总, 数字指标 {"by_mode": {mode: {...}}, "minutes": …})"""
    lines = [f"# Agent 评测结果 {datetime.now():%Y-%m-%d %H:%M}",
             f"模型 {config.current()['label']}（{config.current()['model']}）· 提示词 {agent.prompt_version()} · 检索 {ask.retrieval_label()} · 裁判 {judge_model() + ' 标准' + judge_prompt_version() if any(r['score'] is not None for r in rows) else '不打分'} · 基准日 {GOLD_TODAY} · "
             f"{n_questions} 题 × {len(modes)} 种预取模式 · 用时 {minutes:.1f} 分钟", ""]
    by_mode = defaultdict(list)
    for r in rows:
        by_mode[r["mode"]].append(r)
    modes = [m for m in modes if by_mode[m]]
    lines += ["## 预取模式对比", "", HEADER[0].format("预取模式"), HEADER[1]]
    lines += [stat_row(m, by_mode[m]) for m in modes]
    for m in modes:
        by_type = defaultdict(list)
        for r in by_mode[m]:
            by_type[r["type"]].append(r)
        lines += ["", f"## 按题型（预取 {m}）", "", HEADER[0].format("题型"), HEADER[1]]
        lines += [stat_row(TYPE_NAMES.get(t, t), by_type[t]) for t in TYPE_NAMES if t in by_type]
    bad = [r for r in rows if r["error"] or not r["tool_ok"] or not r["grounded"] or not r["lang_ok"]
           or r.get("facts_ok") is False or (r["score"] is not None and r["score"] < 2)]
    if bad:
        lines += ["", "## 有问题的题（请人工抽查）", ""]
        for r in bad:
            why = []
            if r["error"]:
                why.append(f"出错 {r['error']}")
            if not r["tool_ok"]:
                why.append("没调用该调用的工具")
            if r["unsupported_articles"]:
                why.append(f"引用了没检索到的条文 {r['unsupported_articles']}")
            if r["leak"]:
                why.append(f"泄露了别人的数据 {r['leak']}")
            if not r["lang_ok"]:
                why.append("回答语言不对")
            if r.get("facts_missing"):
                why.append(f"缺少关键数字 {r['facts_missing']}")
            if r["score"] is not None and r["score"] < 2:
                why.append(f"{r['score']} 分：{r['reason']}")
            lines.append(f"- [{r['mode']}] Q{r['id']}（{r['employee']}）{r['question']} → {'；'.join(why)}")
    lines += ["", "指标说明：工具正确率 = 该调用的工具被调用了（含服务器预取）；模型自主调用正确率 = 服务器没预取的工具，模型自己去调用了（全部预取时为「—」）；"
              "条文检索命中 = 该用的条文（第23/24条）在检索结果里；"
              "依据性 = 回答里的「第N条」都在检索结果里，且没有泄露别人的数据；语言 = 用提问的语言回答（日 / 中 / 英）；"
              "关键数字 = 标准答案的关键数字 / 日期（must）都出现在回答里（代码检查）。"]
    # 同一题跑了多次（--repeat）：每题的稳定性
    runs = defaultdict(list)
    for r in rows:
        runs[(r["mode"], r["id"])].append(r)
    if any(len(v) > 1 for v in runs.values()):
        lines += ["", "## 同一题多次运行（稳定性）", "", "| 预取 | 题 | 次数 | 关键数字正确 | 得分 |", "| --- | --- | --- | --- | --- |"]
        for (m, qid), rs in runs.items():
            scores = " ".join("-" if r["score"] is None else str(r["score"]) for r in rs)
            lines.append(f"| {m} | Q{qid} | {len(rs)} | {pct([r.get('facts_ok') for r in rs])} | {scores} |")
    return "\n".join(lines), {"by_mode": {m: stat_dict(by_mode[m]) for m in modes}, "minutes": round(minutes, 1)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path", nargs="?", default="eval/golden_agent.jsonl")
    ap.add_argument("--prefetch", default=None, help="all / rules / none / auto（按问题路由）/ matrix（四种都跑）。不填 = .env 的 AGENT_PREFETCH")
    ap.add_argument("--type", help="只跑某一类：" + " / ".join(TYPE_NAMES))
    ap.add_argument("--limit", type=int)
    ap.add_argument("--no-judge", action="store_true", help="不让 LLM 打分（快）")
    ap.add_argument("--ids", help="只跑这些题，逗号分隔，如 1,5,22")
    ap.add_argument("--retrieval", choices=ask.RETRIEVAL_MODES, help="search_rules 的检索方式：vector / bm25 / hybrid（默认 .env 的 RETRIEVAL）")
    ap.add_argument("--translate", action="store_true", help="中文/英文提问先翻成日语再检索条文")
    ap.add_argument("--k", type=int, help="search_rules 检索几块条文（默认 3）")
    ap.add_argument("--repeat", type=int, default=1, help="每题跑几次（看同一题的稳定性）")
    ap.add_argument("--prompt", choices=agent.PROMPT_VERSIONS, help="提示词版本：v1 = 调优前，v2 = 数字照抄，v3 = v2 + 越权拒绝 + 简洁回答，v4 = v2 + 越权拒绝 + 最后重复问题（默认）")
    args = ap.parse_args()
    if args.retrieval or args.translate or args.k:
        ask.set_retrieval(args.retrieval, True if args.translate else None, args.k)
    if args.prompt:
        os.environ["AGENT_PROMPT"] = args.prompt

    ids = [int(x) for x in args.ids.split(",")] if args.ids else None
    golden = [g for g in load_golden(args.path, args.type, args.limit, ids) for _ in range(args.repeat)]
    modes = list(agent.PREFETCH_MODES) if args.prefetch == "matrix" else [args.prefetch or agent.default_prefetch()]
    judge_fn = None
    if not args.no_judge:
        from eval.judge import judge as judge_fn

    chunks, vectors = store.load()
    rows, t_start = [], time.time()
    for mode in modes:
        for i, g in enumerate(golden, 1):
            rows.append(eval_one(g, chunks, vectors, mode, judge_fn))
            print(format_row(rows[-1], i, len(golden)))

    summary, _ = summarize(rows, modes, len(golden), (time.time() - t_start) / 60)
    print("\n" + summary)

    out = Path("eval/results")
    out.mkdir(parents=True, exist_ok=True)
    with open(out / "agent_latest.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    (out / "agent_latest_summary.md").write_text(summary + "\n", encoding="utf-8")
    print(f"\n明细：{out / 'agent_latest.jsonl'}    汇总：{out / 'agent_latest_summary.md'}")


if __name__ == "__main__":
    main()
