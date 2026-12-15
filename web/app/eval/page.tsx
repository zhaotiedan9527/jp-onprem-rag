"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Markdown from "@/components/Markdown";
import NavTabs from "@/components/NavTabs";
import {
  API_URL,
  cancelRun,
  deleteRun,
  downloadUrl,
  fetchDatasets,
  fetchRun,
  fetchRunLog,
  fetchRuns,
  startRun,
  type Dataset,
  type EvalRun,
  type EvalStatus,
} from "@/lib/api";

const STATUS: Record<EvalStatus, { label: string; cls: string }> = {
  running: { label: "実行中", cls: "bg-blue-100 text-blue-800" },
  done: { label: "完了", cls: "bg-emerald-100 text-emerald-800" },
  failed: { label: "失敗", cls: "bg-red-100 text-red-800" },
  cancelled: { label: "中止", cls: "bg-slate-200 text-slate-700" },
};

const DATASET_LABEL: Record<string, string> = {
  "golden_ja.jsonl": "就業規則 RAG（日本語 50 題）",
  "golden_zh.jsonl": "社員手帳 RAG（中国語 53 題）",
  "golden_agent.jsonl": "Agent（規則＋人事DB 21 題）",
};

const pct = (x: number | null | undefined) => (x == null ? "—" : `${Math.round(x * 100)}%`);

function Badge({ s }: { s: EvalStatus }) {
  return <span className={`rounded-full px-2 py-0.5 text-xs whitespace-nowrap ${STATUS[s].cls}`}>{STATUS[s].label}</span>;
}

// 历次记录表里的「设置」和「结果」列
function settingsText(r: EvalRun) {
  const p = r.params;
  const parts = [p.model ?? "?"];
  if (r.kind === "agent") parts.push(`事前取得 ${p.prefetch === "matrix" ? "3モード比較" : p.prefetch}`);
  else parts.push(`K=${p.k}${p.rerank ? ` · Rerank ${p.rerank}→${p.k}` : ""}`);
  if (p.limit) parts.push(`先頭 ${p.limit} 題`);
  if (!p.judge) parts.push("採点なし");
  return parts.join(" · ");
}

function resultText(r: EvalRun) {
  const m = r.metrics;
  if (r.kind === "rag") return m.n ? `正答率 ${pct(m.accuracy)} · Recall ${pct(m.recall)}` : "—";
  if (!m.by_mode) return "—";
  return Object.entries(m.by_mode)
    .map(([mode, s]) => `${mode}: 正答率 ${pct(s.accuracy)} · 依拠 ${pct(s.grounded)}`)
    .join(" / ");
}

export default function EvalPage() {
  const [datasets, setDatasets] = useState<Dataset[]>([]);
  const [runs, setRuns] = useState<EvalRun[]>([]);
  const [model, setModel] = useState("");
  const [rerankOk, setRerankOk] = useState(false);
  const [error, setError] = useState("");

  // 设置
  const [dataset, setDataset] = useState("golden_agent.jsonl");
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

  const loadRuns = useCallback(
    () =>
      fetchRuns()
        .then((rs) => {
          setRuns(rs);
          return rs;
        })
        .catch((e) => {
          setError(`評価記録を読み込めません：${e instanceof Error ? e.message : e}`);
          return [] as EvalRun[];
        }),
    [],
  );

  useEffect(() => {
    fetchDatasets()
      .then(setDatasets)
      .catch(() => setError(`API（${API_URL}）に接続できません。uvicorn が起動しているか確認してください。`));
    fetch(`${API_URL}/health`)
      .then((r) => r.json())
      .then((h) => {
        setModel(h.llm);
        setRerankOk(!!h.reranker);
        if (h.prefetch) setPrefetch(h.prefetch);
      })
      .catch(() => {});
    // 打开页面时，如果有正在跑的评测，直接显示它的进度；否则显示最近一次
    loadRuns().then((rs) => {
      const r = rs.find((x) => x.status === "running") ?? rs[0];
      if (r) setRunId(r.id);
    });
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
        if (!stop) setError(e instanceof Error ? e.message : String(e));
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
    setError("");
    try {
      const { id } = await startRun({
        dataset,
        limit: limit ? Number(limit) : undefined,
        judge,
        prefetch,
        k: 3,
        rerank: useRerank ? 15 : 0,
      });
      setTab("log");
      selectRun(id);
      loadRuns();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }

  async function remove(id: number) {
    try {
      await deleteRun(id);
      if (id === runId) selectRun(null);
      loadRuns();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
    setConfirmDel(null);
  }

  const running = runs.some((r) => r.status === "running");
  const viewing = runs.find((r) => r.id === runId);
  const pctDone = progress.total ? Math.round((progress.done / progress.total) * 100) : 0;

  return (
    <div className="flex h-full flex-col">
      <header className="flex flex-wrap items-center gap-4 border-b border-slate-200 bg-white px-6 py-3">
        <NavTabs />
        <p className="ml-auto text-sm text-slate-500">
          モデル <span className="font-medium text-slate-700">{model || "—"}</span>
        </p>
      </header>

      {error && <div className="bg-red-50 px-6 py-2 text-sm text-red-700">{error}</div>}

      <div className="flex min-h-0 flex-1">
        {/* ---------- 左：设置 ---------- */}
        <aside className="w-72 shrink-0 overflow-y-auto border-r border-slate-200 bg-white p-5 text-sm">
          <h2 className="font-semibold">評価を実行</h2>
          <p className="mt-1 text-xs text-slate-500">評価セットの質問を順に回答させ、自動でチェック・採点します。</p>

          <label className="mt-4 block text-xs text-slate-500">評価セット</label>
          <select value={dataset} onChange={(e) => setDataset(e.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5">
            {datasets.map((d) => (
              <option key={d.name} value={d.name}>
                {DATASET_LABEL[d.name] ?? `${d.name}（${d.questions} 題）`}
              </option>
            ))}
          </select>

          {ds?.kind === "agent" ? (
            <>
              <label className="mt-4 block text-xs text-slate-500">事前取得モード</label>
              <select value={prefetch} onChange={(e) => setPrefetch(e.target.value)} className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5">
                <option value="all">全部（本人データ＋条文）</option>
                <option value="rules">条文のみ</option>
                <option value="none">なし</option>
                <option value="matrix">3モードを比較（時間 3 倍）</option>
              </select>
            </>
          ) : (
            <label className={`mt-4 flex items-center gap-2 ${rerankOk ? "" : "opacity-40"}`} title={rerankOk ? "" : "reranker 未設定"}>
              <input type="checkbox" disabled={!rerankOk} checked={useRerank} onChange={(e) => setUseRerank(e.target.checked)} />
              Reranker（15 → 3）
            </label>
          )}

          <label className="mt-4 block text-xs text-slate-500">題数（空欄 = 全部{ds ? ` ${ds.questions} 題` : ""}）</label>
          <input
            type="number"
            min={1}
            value={limit}
            onChange={(e) => setLimit(e.target.value)}
            placeholder="例：3（まず試す）"
            className="mt-1 w-full rounded-md border border-slate-300 px-2 py-1.5"
          />

          <label className="mt-4 flex items-center gap-2">
            <input type="checkbox" checked={judge} onChange={(e) => setJudge(e.target.checked)} />
            LLM で採点（0/1/2）
          </label>
          <p className="mt-1 text-xs text-slate-400">オフにすると速いが、数字が正しいかは判定しない。</p>

          <button
            onClick={start}
            disabled={running || !ds}
            className="mt-5 w-full rounded-lg bg-indigo-600 py-2 text-white disabled:opacity-40"
          >
            {running ? "実行中の評価があります" : "開始"}
          </button>
          <p className="mt-3 text-xs leading-relaxed text-slate-400">
            ・同時に実行できる評価は 1 つ（モデルの負荷・計測のため）。<br />
            ・ページを閉じても評価は続きます。<br />
            ・Agent 評価は人事DB（docker compose up -d db）が必要。
          </p>
        </aside>

        {/* ---------- 中：进度 / 日志 / 汇总，下：历次记录 ---------- */}
        <main className="flex min-w-0 flex-1 flex-col overflow-y-auto p-6">
          {viewing ? (
            <section className="rounded-xl border border-slate-200 bg-white p-4">
              <div className="flex flex-wrap items-center gap-3">
                <h2 className="font-semibold">評価 #{viewing.id}</h2>
                <Badge s={progress.status} />
                <span className="text-sm text-slate-500">
                  {DATASET_LABEL[viewing.dataset] ?? viewing.dataset} · {settingsText(viewing)}
                </span>
                <div className="ml-auto flex gap-2 text-sm">
                  {progress.status === "running" ? (
                    <button onClick={() => cancelRun(viewing.id).catch((e) => setError(String(e)))} className="rounded-md bg-slate-200 px-3 py-1">
                      中止
                    </button>
                  ) : (
                    (["md", "jsonl", "log"] as const).map((f) => (
                      <a key={f} href={downloadUrl(viewing.id, f)} className="rounded-md border border-slate-300 px-2.5 py-1 hover:bg-slate-50">
                        ⬇ .{f}
                      </a>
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
                {(["log", "summary"] as const).map((t) => (
                  <button
                    key={t}
                    onClick={() => setTab(t)}
                    className={`-mb-px border-b-2 px-3 py-1.5 ${tab === t ? "border-indigo-600 font-medium text-indigo-700" : "border-transparent text-slate-500"}`}
                  >
                    {t === "log" ? "ログ" : "集計"}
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
                  {lines.length === 0 && <p className="text-slate-500">ログを待っています…</p>}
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
                  {run?.summary_md ? <Markdown text={run.summary_md} /> : <p className="text-sm text-slate-400">評価が終わると集計表がここに表示されます。</p>}
                </div>
              )}
            </section>
          ) : (
            <p className="text-sm text-slate-400">左で評価セットを選んで「開始」を押してください。</p>
          )}

          <section className="mt-6">
            <h2 className="text-sm font-semibold text-slate-600">評価の記録</h2>
            <p className="text-xs text-slate-400">チューニングのたびに実行して、数字の変化を比べます。</p>
            <div className="mt-2 overflow-x-auto rounded-xl border border-slate-200 bg-white">
              <table className="min-w-full text-sm">
                <thead className="bg-slate-50 text-left text-xs text-slate-500">
                  <tr>
                    <th className="px-3 py-2">#</th>
                    <th className="px-3 py-2">日時</th>
                    <th className="px-3 py-2">評価セット</th>
                    <th className="px-3 py-2">設定</th>
                    <th className="px-3 py-2">結果</th>
                    <th className="px-3 py-2">所要</th>
                    <th className="px-3 py-2">状態</th>
                    <th className="px-3 py-2"></th>
                  </tr>
                </thead>
                <tbody>
                  {runs.length === 0 && (
                    <tr>
                      <td colSpan={8} className="px-3 py-6 text-center text-xs text-slate-400">
                        まだ記録はありません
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
                      <td className="px-3 py-2 whitespace-nowrap">{new Date(r.started_at).toLocaleString("ja-JP", { dateStyle: "short", timeStyle: "short" })}</td>
                      <td className="px-3 py-2 whitespace-nowrap">{DATASET_LABEL[r.dataset] ?? r.dataset}</td>
                      <td className="px-3 py-2 text-xs text-slate-600">{settingsText(r)}</td>
                      <td className="px-3 py-2 text-xs">{resultText(r)}</td>
                      <td className="px-3 py-2 text-xs whitespace-nowrap text-slate-500">
                        {r.metrics.minutes != null ? `${r.metrics.minutes} 分` : `${r.done_count}/${r.total}`}
                      </td>
                      <td className="px-3 py-2">
                        <Badge s={r.status} />
                      </td>
                      <td className="px-3 py-2 text-right whitespace-nowrap" onClick={(e) => e.stopPropagation()}>
                        {r.status === "running" ? null : confirmDel === r.id ? (
                          <>
                            <button onClick={() => remove(r.id)} className="rounded bg-red-600 px-2 py-0.5 text-xs text-white">
                              削除
                            </button>
                            <button onClick={() => setConfirmDel(null)} className="ml-1 rounded bg-slate-200 px-2 py-0.5 text-xs">
                              戻る
                            </button>
                          </>
                        ) : (
                          <button onClick={() => setConfirmDel(r.id)} className="text-xs text-slate-400 hover:text-red-600">
                            削除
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
