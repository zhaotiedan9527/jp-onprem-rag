"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Markdown from "@/components/Markdown";
import NavTabs from "@/components/NavTabs";
import UserBadge from "@/components/UserBadge";
import { errDetail, useI18n, type Key, type UiError } from "@/lib/i18n";
import {
  API_URL,
  cancelRun,
  deleteRun,
  downloadRun,
  fetchDatasets,
  fetchRun,
  fetchRunLog,
  fetchRuns,
  startRun,
  shortModel,
  type Dataset,
  type EvalRun,
  type EvalStatus,
} from "@/lib/api";

const STATUS_CLS: Record<EvalStatus, string> = {
  running: "bg-blue-100 text-blue-800",
  done: "bg-emerald-100 text-emerald-800",
  failed: "bg-red-100 text-red-800",
  cancelled: "bg-slate-200 text-slate-700",
};

// 评测集文件名 → 词典 key（不在这里的文件直接显示文件名）
const DATASET_KEY: Record<string, Key> = {
  "golden_ja.jsonl": "ds_ja",
  "golden_zh.jsonl": "ds_zh",
  "golden_agent.jsonl": "ds_agent",
};

type T = ReturnType<typeof useI18n>["t"];
const dsLabel = (t: T, name: string, n: number | string = "?") => (DATASET_KEY[name] ? t(DATASET_KEY[name], { n }) : name);

const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);

function Badge({ s }: { s: EvalStatus }) {
  const { t } = useI18n();
  return <span className={`rounded-full px-2 py-0.5 text-xs whitespace-nowrap ${STATUS_CLS[s]}`}>{t(`st_${s}`)}</span>;
}

// 历次记录表里的「设置」和「结果」列
function settingsText(t: T, r: EvalRun) {
  const p = r.params;
  const parts = [shortModel(p.model, p.label, p.backend)];
  if (r.kind === "agent" && p.prompt) parts.push(`prompt ${p.prompt}`);
  if (r.kind === "agent") parts.push(t("s_prefetch", { m: p.prefetch === "matrix" ? t("s_matrix") : (p.prefetch ?? "") }));
  if (r.kind === "agent" && p.k && p.k !== 3) parts.push(`K=${p.k}`);
  else parts.push(`K=${p.k}${p.rerank ? ` · Rerank ${p.rerank}→${p.k}` : ""}`);
  if (p.limit) parts.push(t("s_first", { n: p.limit }));
  if (p.retrieval && p.retrieval !== "vector") parts.push(p.retrieval);
  if (p.translate) parts.push(t("s_translate"));
  if (!p.judge) parts.push(t("s_nojudge"));
  else if (p.judge_prompt) parts.push(`judge ${p.judge_prompt}`);
  return parts.join(" · ");
}

function resultText(t: T, r: EvalRun) {
  const m = r.metrics;
  if (r.kind === "rag") return m.n ? `${t("r_acc")} ${pct(m.accuracy)} · Recall ${pct(m.recall)}` : "—";
  if (!m.by_mode) return "—";
  return Object.entries(m.by_mode)
    .map(([mode, s]) => `${mode}: ${t("r_acc")} ${pct(s.accuracy)} · ${t("r_facts")} ${pct(s.facts_ok)} · ${t("r_grounded")} ${pct(s.grounded)}`)
    .join(" / ");
}

export default function EvalPage() {
  const { t, locale, fmtError } = useI18n();
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [model, setModel] = useState("");
  const [modelLabel, setModelLabel] = useState("");
  const [rerankOk, setRerankOk] = useState(false);
  const [error, setError] = useState<UiError>(null);

  // 设置
  const [dataset, setDataset] = useState("golden_agent.jsonl");
  const [retrieval, setRetrieval] = useState("");
  const [topK, setTopK] = useState(3);
  const [translate, setTranslate] = useState(false);
  const [limit, setLimit] = useState("");
  const [judge, setJudge] = useState(true);
  const [prefetch, setPrefetch] = useState("all");
  const [useRerank, setUseRerank] = useState(false);

  // 正在看的评测
  const [runId, setRunId] = useState<number | null>(null);
  const [run, setRun] = useState<EvalRun | null>(null);
  const [lines, setLines] = useState<string[]>([]);
  const [progress, setProgress] = useState({ done: 0, total: 0, status: "done" as EvalStatus });
  const [tab, setTab] = useState<"log" | "summary">("log");
  const [confirmDel, setConfirmDel] = useState<number | null>(null);
  const offsetRef = useRef(0);
  const logRef = useRef<HTMLDivElement>(null);
  const followRef = useRef(true); // 日志滚到最下面时才自动跟随

  const ds = datasets.find((d) => d.name === dataset);
  const count = (name: string) => datasets.find((d) => d.name === name)?.questions ?? "?";

  const loadRuns = useCallback(
    () =>
      fetchRuns()
        .then((rs) => {
          setRuns(rs);
          return rs;
        })
        .catch((e) => {
          setError({ key: "loadRunsError", ...errDetail(e) });
          return [] as EvalRun[];
        }),
    [],
  );

  useEffect(() => {
    fetchDatasets()
      .then(setDatasets)
      .catch(() => setError({ key: "apiDown", vars: { url: API_URL } }));
    const loadHealth = () =>
      fetch(`${API_URL}/health`)
        .then((r) => r.json())
        .then((h) => {
          setModel(h.llm);
          setModelLabel(h.llm_label ?? "");
          setRerankOk(!!h.reranker);
          if (h.prefetch) setPrefetch(h.prefetch);
        })
        .catch(() => {});
    loadHealth();
    window.addEventListener("model:changed", loadHealth); // admin 在设置里切换了模型
    // 打开页面时，如果有正在跑的评测，直接显示它的进度；否则显示最近一次
    loadRuns().then((rs) => {
      const r = rs.find((x) => x.status === "running") ?? rs[0];
      if (r) setRunId(r.id);
    });
    return () => window.removeEventListener("model:changed", loadHealth);
  }, [loadRuns]);

  // 选中某次评测：先取全部日志；如果还在跑，每秒取一次新日志和进度
  useEffect(() => {
    if (runId === null) return;
    let stop = false;
    let timer: ReturnType<typeof setTimeout>;
    offsetRef.current = 0;
    followRef.current = true;

    async function tick() {
      try {
        const from = offsetRef.current;
        const d = await fetchRunLog(runId!, from);
        if (stop) return;
        offsetRef.current = d.next_offset;
        setLines((ls) => (from === 0 ? d.lines : [...ls, ...d.lines])); // 第一次（offset 0）是整份日志
        setProgress({ done: d.done_count, total: d.total, status: d.status });
        if (d.status === "running") {
          timer = setTimeout(tick, 1000);
        } else {
          const r = await fetchRun(runId!);
          if (stop) return;
          setRun(r);
          loadRuns();
        }
      } catch (e) {
        if (!stop) setError(errDetail(e));
      }
    }
    tick();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, [runId, loadRuns]);

  useEffect(() => {
    if (followRef.current && logRef.current) logRef.current.scrollTop = logRef.current.scrollHeight;
  }, [lines]);

  // 切换要看的评测（先清掉上一次的内容）
  function selectRun(id: number | null) {
    setRun(null);
    setLines([]);
    setRunId(id);
  }

  async function start() {
    setError(null);
    try {
      const { id } = await startRun({
        dataset,
        limit: limit ? Number(limit) : undefined,
        judge,
        prefetch,
        k: topK,
        rerank: useRerank ? 15 : 0,
        retrieval: retrieval || undefined,
        translate,
      });
      setTab("log");
      selectRun(id);
      loadRuns();
    } catch (e) {
      setError(errDetail(e));
    }
  }

  async function remove(id: number) {
    try {
      await deleteRun(id);
      if (id === runId) selectRun(null);
      loadRuns();
    } catch (e) {
      setError(errDetail(e));
    }
    setConfirmDel(null);
  }

  const running = runs.some((r) => r.status === "running");
  const viewing = runs.find((r) => r.id === runId);
  const pctDone = progress.total ? Math.round((progress.done / progress.total) * 100) : 0;

  return (
    <div className="flex h-full flex-col">
      <header className="flex flex-wrap items-center gap-2 border-b border-slate-200 bg-white py-2 pr-14 pl-3 md:gap-4 md:pl-6 lg:py-3 lg:pr-6">
        <NavTabs />
        {/* 手机：顶栏放不下，模型名放到下面「評価を実行」的标题旁 */}
        <p className="ml-auto hidden text-sm whitespace-nowrap text-slate-500 sm:block">
          {t("model")}{" "}
          <span className="font-medium text-slate-700" title={model}>{shortModel(model, modelLabel)}</span>
        </p>
        <div className="ml-auto sm:ml-0">
          <UserBadge />
        </div>
      </header>

      {error && <div className="bg-red-50 px-6 py-2 text-sm text-red-700">{fmtError(error)}</div>}

      {/* 手机：设置在上、结果在下，整页一起滚动；电脑：左右两栏各自滚动 */}
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto md:flex-row md:overflow-hidden">
        {/* ---------- 左：设置 ---------- */}
        <aside className="w-full shrink-0 border-b border-slate-200 bg-white p-4 text-sm md:w-72 md:overflow-y-auto md:border-r md:border-b-0 md:p-5">
          <h2 className="flex items-baseline font-semibold">
            {t("runEval")}
            <span className="ml-auto text-xs font-normal text-slate-500 sm:hidden">
              {t("model")} <span className="font-medium text-slate-700">{shortModel(model, modelLabel)}</span>
            </span>
          </h2>
          <p className="mt-1 text-xs text-slate-500">{t("runEvalHint")}</p>

          <label className="mt-4 block text-xs text-slate-500">{t("dataset")}</label>
          <select value={dataset} onChange={(e) => setDataset(e.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5">
            {datasets.map((d) => (
              <option key={d.name} value={d.name}>
                {dsLabel(t, d.name, d.questions)}
              </option>
            ))}
          </select>

          {ds?.kind === "agent" ? (
            <>
              <label className="mt-4 block text-xs text-slate-500">{t("prefetchMode")}</label>
              <select value={prefetch} onChange={(e) => setPrefetch(e.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5">
                <option value="all">{t("pfAll")}</option>
                <option value="rules">{t("prefetchRules")}</option>
                <option value="none">{t("prefetchNone")}</option>
                <option value="auto">{t("prefetchAuto")}</option>
                <option value="matrix">{t("pfMatrix")}</option>
              </select>
            </>
          ) : (
            <label className={`mt-4 flex items-center gap-2 ${rerankOk ? "" : "opacity-40"}`} title={rerankOk ? "" : t("rerankOff")}>
              <input type="checkbox" disabled={!rerankOk} checked={useRerank} onChange={(e) => setUseRerank(e.target.checked)} />
              {t("rerank15", { k: topK })}
            </label>
          )}

          <label className="mt-4 block text-xs text-slate-500">{t("topK")}</label>
          <div className="mt-1 flex items-center gap-2">
            <input
              type="range"
              min={1}
              max={10}
              value={topK}
              onChange={(e) => setTopK(Number(e.target.value))}
              className="flex-1"
            />
            <input
              type="number"
              min={1}
              max={10}
              value={topK}
              onChange={(e) => setTopK(Math.min(10, Math.max(1, Number(e.target.value) || 1)))}
              className="w-14 rounded-md border border-slate-300 px-2 py-1 text-center"
            />
          </div>
          <p className="mt-1 text-xs text-slate-400">{t("topKHint")}</p>

          <label className="mt-4 block text-xs text-slate-500">{t("retrievalMode")}</label>
          <select value={retrieval} onChange={(e) => setRetrieval(e.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5">
            <option value="">{t("rtDefault")}</option>
            <option value="vector">{t("rtVector")}</option>
            <option value="bm25">BM25</option>
            <option value="hybrid">{t("rtHybrid")}</option>
          </select>
          <label className="mt-2 flex items-center gap-2">
            <input type="checkbox" checked={translate} onChange={(e) => setTranslate(e.target.checked)} />
            {t("translateQ")}
          </label>

          <label className="mt-4 block text-xs text-slate-500">{t("questions", { n: ds ? t("questionsN", { n: ds.questions }) : "" })}</label>
          <input
            type="number"
            min={1}
            value={limit}
            onChange={(e) => setLimit(e.target.value)}
            placeholder={t("limitPlaceholder")}
            className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5"
          />

          <label className="mt-4 flex items-center gap-2">
            <input type="checkbox" checked={judge} onChange={(e) => setJudge(e.target.checked)} />
            {t("judge")}
          </label>
          <p className="mt-1 text-xs text-slate-400">{t("judgeHint")}</p>

          <button
            onClick={start}
            disabled={running || !ds}
            className="mt-5 w-full rounded-lg bg-indigo-600 py-2 text-white disabled:opacity-40"
          >
            {running ? t("alreadyRunning") : t("start")}
          </button>
          <p className="mt-3 text-xs leading-relaxed whitespace-pre-line text-slate-400">{t("evalNotes")}</p>
        </aside>

        {/* ---------- 中：进度 / 日志 / 汇总，下：历次记录 ---------- */}
        <main className="flex min-w-0 flex-1 flex-col p-3 md:overflow-y-auto md:p-6">
          {viewing ? (
            <section className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex flex-wrap items-center gap-3">
                <h2 className="font-semibold">{t("evalN", { id: viewing.id })}</h2>
                <Badge s={progress.status} />
                <span className="text-sm text-slate-500">
                  {dsLabel(t, viewing.dataset, count(viewing.dataset))} · {settingsText(t, viewing)}
                </span>
                <div className="ml-auto flex gap-2 text-sm">
                  {progress.status === "running" ? (
                    <button onClick={() => cancelRun(viewing.id).catch((e) => setError(errDetail(e)))} className="rounded-md bg-slate-200 px-3 py-1">
                      {t("cancel")}
                    </button>
                  ) : (
                    (["md", "jsonl", "log"] as const).map((f) => (
                      <button
                        key={f}
                        onClick={() => downloadRun(viewing.id, f).catch((e) => setError(errDetail(e)))}
                        className="rounded-md border border-slate-300 px-2.5 py-1 hover:bg-slate-50"
                      >
                        ⬇ .{f}
                      </button>
                    ))
                  )}
                </div>
              </div>

              <div className="mt-3 flex items-center gap-3">
                <div className="h-2 flex-1 overflow-hidden rounded-full bg-slate-100">
                  <div className={`h-full ${progress.status === "failed" ? "bg-red-500" : "bg-indigo-500"} transition-all`} style={{ width: `${pctDone}%` }} />
                </div>
                <span className="w-24 text-right text-sm text-slate-500">
                  {progress.done} / {progress.total}
                </span>
              </div>
              {viewing.error && <p className="mt-2 text-sm text-red-600">{viewing.error}</p>}

              <div className="mt-4 flex gap-1 border-b border-slate-200 text-sm">
                {(["log", "summary"] as const).map((k) => (
                  <button
                    key={k}
                    onClick={() => setTab(k)}
                    className={`-mb-px border-b-2 px-3 py-1.5 ${tab === k ? "border-indigo-600 font-medium text-indigo-700" : "border-transparent text-slate-500"}`}
                  >
                    {k === "log" ? t("tabLog") : t("tabSummary")}
                  </button>
                ))}
              </div>

              {tab === "log" ? (
                <div
                  ref={logRef}
                  onScroll={(e) => {
                    const el = e.currentTarget;
                    followRef.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
                  }}
                  className="mt-3 h-[420px] overflow-y-auto rounded-lg bg-slate-900 p-3 font-mono text-xs leading-relaxed text-slate-200"
                >
                  {lines.length === 0 && <p className="text-slate-500">{t("waitingLog")}</p>}
                  {lines.map((l, i) => (
                    <div
                      key={i}
                      className={`whitespace-pre-wrap ${
                        l.startsWith("===") ? "mt-2 font-semibold text-sky-300" : l.includes("❌") ? "text-rose-300" : l.startsWith("#") ? "text-amber-200" : ""
                      }`}
                    >
                      {l || " "}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="mt-3">
                  {run?.summary_md ? <Markdown text={run.summary_md} /> : <p className="text-sm text-slate-400">{t("summaryLater")}</p>}
                </div>
              )}
            </section>
          ) : (
            <p className="text-sm text-slate-400">{t("pickAndStart")}</p>
          )}

          <section className="mt-6">
            <h2 className="text-sm font-semibold text-slate-600">{t("runs")}</h2>
            <p className="text-xs text-slate-400">{t("runsHint")}</p>
            <div className="mt-2 overflow-x-auto rounded-xl border border-slate-200 bg-white">
              <table className="min-w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs text-slate-500">
                  <tr>
                    <th className="px-3 py-2">#</th>
                    <th className="px-3 py-2">{t("colDate")}</th>
                    <th className="px-3 py-2">{t("dataset")}</th>
                    <th className="px-3 py-2">{t("colSettings")}</th>
                    <th className="px-3 py-2">{t("colResult")}</th>
                    <th className="px-3 py-2">{t("colTime")}</th>
                    <th className="px-3 py-2">{t("colStatus")}</th>
                    <th className="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody>
                  {runs.length === 0 && (
                    <tr>
                      <td colSpan={8} className="px-3 py-6 text-center text-xs text-slate-400">
                        {t("noRuns")}
                      </td>
                    </tr>
                  )}
                  {runs.map((r) => (
                    <tr
                      key={r.id}
                      onClick={() => r.id !== runId && selectRun(r.id)}
                      className={`cursor-pointer border-t border-slate-100 ${r.id === runId ? "bg-indigo-50" : "hover:bg-slate-50"}`}
                    >
                      <td className="px-3 py-2 text-slate-400">{r.id}</td>
                      <td className="px-3 py-2 whitespace-nowrap">{new Date(r.started_at).toLocaleString(locale, { dateStyle: "short", timeStyle: "short" })}</td>
                      <td className="px-3 py-2 whitespace-nowrap">{dsLabel(t, r.dataset, count(r.dataset))}</td>
                      <td className="px-3 py-2 text-xs text-slate-600">{settingsText(t, r)}</td>
                      <td className="px-3 py-2 text-xs">{resultText(t, r)}</td>
                      <td className="px-3 py-2 text-xs whitespace-nowrap text-slate-500">
                        {r.metrics.minutes != null ? t("minutes", { n: r.metrics.minutes }) : `${r.done_count}/${r.total}`}
                      </td>
                      <td className="px-3 py-2">
                        <Badge s={r.status} />
                      </td>
                      <td className="px-3 py-2 text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                        {r.status === "running" ? null : confirmDel === r.id ? (
                          <>
                            <button onClick={() => remove(r.id)} className="rounded bg-red-600 px-2 py-0.5 text-xs text-white">
                              {t("delete")}
                            </button>
                            <button onClick={() => setConfirmDel(null)} className="ml-1 rounded bg-slate-200 px-2 py-0.5 text-xs">
                              {t("back")}
                            </button>
                          </>
                        ) : (
                          <button onClick={() => setConfirmDel(r.id)} className="text-xs text-slate-400 hover:text-red-600">
                            {t("delete")}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        </main>
      </div>
    </div>
  );
}
