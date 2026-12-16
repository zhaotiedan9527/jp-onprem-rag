"use client";

import { useEffect, useRef, useState } from "react";
import HistorySidebar from "@/components/HistorySidebar";
import NavTabs from "@/components/NavTabs";
import UserBadge from "@/components/UserBadge";
import { useAuth } from "@/lib/auth";
import { useRerankPref } from "@/lib/prefs";
import { errDetail, useI18n, type Key, type Lang, type UiError } from "@/lib/i18n";

const TOOL_KEYS = { tool_search_rules: 1, tool_get_my_profile: 1, tool_get_my_leave_balance: 1, tool_get_my_leave_history: 1 };
import {
  API_URL,
  askStream,
  fetchHistoryDetail,
  fetchSources,
  fetchUsers,
  type Citation,
  type Prefetch,
  type Source,
  type Timing,
  type ToolCall,
  type User,
} from "@/lib/api";

type Msg = {
  role: "user" | "assistant";
  text: string;
  citations?: Citation[];
  tools?: ToolCall[];
  timing?: Timing;
  savedAt?: string; // 从历史记录打开时：当时的时间
  seconds?: number | null;
  error?: string;
  streaming?: boolean;
};

// 示例问题按界面语言切换（点一下就会用这个语言提问，回答也是这个语言）
const EXAMPLES: Record<Lang, string[]> = {
  ja: [
    "勤続3年6か月で年次有給休暇は何日ですか？",
    "産後何週間は働けませんか？例外はありますか？",
    "副業・兼業はできますか？",
    "1か月60時間を超える時間外労働の割増賃金率は？",
  ],
  zh: ["工龄3年半有几天年假？", "产后几周之内不能上班？有例外吗？", "可以做副业吗？", "每月加班超过60小时的部分，加班费率是多少？"],
  en: [
    "How many days of annual paid leave after 3.5 years of service?",
    "How many weeks after childbirth can't an employee work? Any exceptions?",
    "Are side jobs allowed?",
    "What is the overtime premium for hours beyond 60 per month?",
  ],
};
// 登录后（Agent 模式）的示例：需要「规则 + 本人数据」一起才能回答
const EXAMPLES_ME: Record<Lang, string[]> = {
  ja: [
    "私の年休はあと何日残っていますか？",
    "今年はあと何日年休を取らないといけませんか？",
    "次に年休が付与されるのはいつで、何日もらえますか？",
    "今年は年休を何日取りましたか？",
  ],
  zh: ["我的年假还剩几天？", "今年我还必须休几天年假？", "下次什么时候发年假，发几天？", "我今年休了几天年假？"],
  en: [
    "How many days of paid leave do I have left?",
    "How many more days of leave must I take this year?",
    "When is my next leave grant, and how many days?",
    "How many days of leave have I taken this year?",
  ],
};

// 回答里的 **太字** 只做最简单的渲染，其余保持原样（换行保留）
function RichText({ text }: { text: string }) {
  return (
    <>
      {text.split(/(\*\*[^*]+\*\*)/g).map((p, i) =>
        p.startsWith("**") && p.endsWith("**") ? <strong key={i}>{p.slice(2, -2)}</strong> : <span key={i}>{p}</span>,
      )}
    </>
  );
}

export default function ChatPage() {
  const { t, lang, locale, fmtError } = useI18n();
  const { me: account, isAdmin } = useAuth();
  // 工具名按界面语言显示（词典里没有的工具用后端给的名字）
  const toolLabel = (tl: ToolCall) => {
    const k = `tool_${tl.name}`;
    return k in TOOL_KEYS ? t(k as Key) : tl.label;
  };
  const [sources, setSources] = useState<Source[]>([]);
  const [source, setSource] = useState("");
  const [useRerank] = useRerankPref(); // 右下角设置里切换（使用 RunPod 时才可用）
  const [rerankOk, setRerankOk] = useState(false);
  const [prefetch, setPrefetch] = useState<Prefetch>("all"); // Agent の事前取得モード（/health のサーバー既定値で初期化）
  const [users, setUsers] = useState<User[]>([]);
  // admin：用下拉切换「以哪个员工的身份测试」（空 = 只问规章）。普通用户：固定为自己账号的员工
  const [actAs, setActAs] = useState("");
  const me = isAdmin ? actAs : (account?.employee_no ?? "");
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [selected, setSelected] = useState<number | null>(null); // 右侧面板显示哪条回答的出处
  const [focusCite, setFocusCite] = useState<number | null>(null);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [apiError, setApiError] = useState<UiError>(null);
  const [historyOk, setHistoryOk] = useState(true);
  const [historyKey, setHistoryKey] = useState(0); // +1 → 左侧历史重新读取
  const [activeHistory, setActiveHistory] = useState<number | null>(null);
  const historyAs = isAdmin && actAs ? actAs : undefined; // admin 切换员工时看那个员工的历史
  // 右侧「依据条文」抽屉：开 / 关记在浏览器里（页面只在登录后的浏览器里渲染，可以直接读 localStorage）
  const [citesOpen, setCitesOpen] = useState(() => window.localStorage.getItem("cites-open") !== "0");
  // 手机用：左侧历史抽屉、顶栏的测试设置、底部弹出的依据条文
  const [histOpen, setHistOpen] = useState(false);
  const [ctlOpen, setCtlOpen] = useState(false);
  const [sheetOpen, setSheetOpen] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  // 读取 /health：reranker 是否可用等（admin 切换模型后也会重新读取）
  useEffect(() => {
    const load = () =>
      fetch(`${API_URL}/health`)
        .then((r) => r.json())
        .then((h) => {
          setRerankOk(!!h.reranker);
          setHistoryOk(h.history !== false);
          if (h.prefetch) setPrefetch(h.prefetch);
        })
        .catch(() => {});
    load();
    window.addEventListener("model:changed", load);
    return () => window.removeEventListener("model:changed", load);
  }, []);

  const toggleCites = (open: boolean) => {
    setCitesOpen(open);
    window.localStorage.setItem("cites-open", open ? "1" : "0");
  };

  // 启动时读取文档列表（admin 还要读可切换的测试员工）
  useEffect(() => {
    fetchSources()
      .then((s) => {
        setSources(s);
        const ja = s.find((x) => x.source.includes("就業規則"));
        setSource((ja ?? s[0])?.source ?? "");
      })
      .catch(() => setApiError({ key: "apiDown", vars: { url: API_URL } }));
    if (isAdmin)
      fetchUsers()
        .then(setUsers)
        .catch(() => {}); // 数据库没启动时，只是不能切换员工，规则问答照常可用
  }, [isAdmin]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [msgs]);

  // 更新最后一条（正在生成的）回答
  const patchLast = (f: (m: Msg) => Msg) => setMsgs((ms) => [...ms.slice(0, -1), f(ms[ms.length - 1])]);

  function newChat() {
    setMsgs([]);
    setSelected(null);
    setActiveHistory(null);
  }

  // admin 切换测试员工：清空画面（不能让下一个人看到上一个人的对话）
  function changeUser(no: string) {
    setActAs(no);
    newChat();
  }

  async function openHistory(id: number) {
    try {
      const h = await fetchHistoryDetail(historyAs, id);
      setMsgs([
        { role: "user", text: h.question },
        { role: "assistant", text: h.answer, citations: h.citations, tools: h.tools, savedAt: h.created_at, seconds: h.seconds },
      ]);
      setSelected(1);
      setFocusCite(null);
      setActiveHistory(id);
    } catch (e) {
      setApiError({ key: "historyOpenError", ...errDetail(e) });
    }
  }

  async function send(q: string) {
    const question = q.trim();
    if (!question || busy) return;
    setInput("");
    setBusy(true);
    const idx = msgs.length + 1; // 这次回答在列表里的位置
    setMsgs((ms) => [...ms, { role: "user", text: question }, { role: "assistant", text: "", streaming: true }]);
    setSelected(idx);
    setFocusCite(null);
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    try {
      await askStream(
        {
          question,
          source: source || undefined,
          k: 3,
          rerank: isAdmin && rerankOk && useRerank ? 15 : 0,
          agent: !!me, // 有对应员工 → Agent（规则 + 本人数据）
          employee_no: isAdmin ? me || undefined : undefined, // 普通用户由服务器根据账号决定
          prefetch: isAdmin && me ? prefetch : undefined,
          act_as: historyAs,
        },
        {
          onTool: (t) => patchLast((m) => ({ ...m, tools: [...(m.tools ?? []), t] })),
          onCitations: (c) => patchLast((m) => ({ ...m, citations: c })),
          onToken: (t) => patchLast((m) => ({ ...m, text: m.text + t })),
          onReset: (t) => patchLast((m) => ({ ...m, text: t })),
          onDone: (t) => patchLast((m) => ({ ...m, timing: t })),
          onSaved: (h) => {
            setActiveHistory(h.id);
            setHistoryKey((k) => k + 1);
          },
        },
        ctrl.signal,
      );
    } catch (e) {
      if (!ctrl.signal.aborted) patchLast((m) => ({ ...m, error: String(e instanceof Error ? e.message : e) }));
    } finally {
      patchLast((m) => ({ ...m, streaming: false }));
      setBusy(false);
    }
  }

  const panel = selected !== null ? msgs[selected] : undefined;

  // 依据条文的列表（电脑的右侧抽屉和手机的底部弹窗共用）
  const citeList = (prefix: string) => (
    <>
            {!panel?.citations && <p className="mt-3 text-sm text-slate-400">{t("citedEmpty")}</p>}
            <div className="mt-3 flex flex-col gap-3">
              {panel?.citations?.map((c, j) => (
                <div
                  key={j}
                  id={`${prefix}-${j}`}
                  className={`rounded-lg border p-3 text-sm ${focusCite === j ? "border-indigo-400 bg-indigo-50" : "border-slate-200"}`}
                >
                  <div className="flex items-baseline justify-between gap-2">
                    <span className="font-medium">
                      [{j + 1}] {c.title}
                    </span>
                    <span className="shrink-0 text-xs text-slate-400">p.{c.page}</span>
                  </div>
                  <div className="mt-1 flex items-center gap-2 text-xs text-slate-400">
                    <span className="truncate">{c.source}</span>
                    <span className="ml-auto">{t("relevance")} {c.score.toFixed(2)}</span>
                  </div>
                  <p className="mt-2 leading-relaxed whitespace-pre-wrap text-slate-600">{c.text}…</p>
                </div>
              ))}
            </div>
    </>
  );

  return (
    <div className="flex h-full flex-col">
      {/* ---------- 顶栏 ---------- */}
      {/* 手机・平板：一行放 [历史] 規 [タブ] … [用户]，admin 的测试设置折叠到第二行 */}
      <header className="flex flex-wrap items-center gap-x-2 gap-y-2 border-b border-slate-200 bg-white py-2 pr-14 pl-3 md:pl-6 lg:gap-4 lg:py-3 lg:pr-6">
        {historyOk && (
          <button
            onClick={() => setHistOpen(true)}
            aria-label={t("history")}
            title={t("history")}
            className="-ml-1 rounded-md p-1.5 text-slate-500 hover:bg-slate-100 md:hidden"
          >
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" className="h-5 w-5">
              <path d="M4 6h16M4 12h16M4 18h16" />
            </svg>
          </button>
        )}
        <NavTabs />
        <div className="ml-auto lg:order-last lg:ml-0">
          <UserBadge />
        </div>
        {isAdmin && (
          <button
            onClick={() => setCtlOpen((o) => !o)}
            aria-expanded={ctlOpen}
            className="flex w-full items-center gap-2 rounded-md bg-slate-50 px-2 py-1 text-left text-xs text-slate-600 lg:hidden"
          >
            <span className="text-slate-400">{t("testAs")}</span>
            <span className="min-w-0 flex-1 truncate font-medium">
              {users.find((u) => u.employee_no === me)?.name ?? t("notLoggedIn")}
              {me && ` · ${prefetch === "all" ? t("prefetchAll") : prefetch === "rules" ? t("prefetchRules") : prefetch === "auto" ? t("prefetchAuto") : t("prefetchNone")}`}
            </span>
            <span className="text-slate-400">{ctlOpen ? "▴" : "▾"}</span>
          </button>
        )}
        {isAdmin && (
        <div
          className={`${ctlOpen ? "flex" : "hidden"} w-full flex-col gap-2 text-sm sm:flex-row sm:flex-wrap sm:items-center lg:ml-auto lg:flex lg:w-auto lg:gap-4`}
        >
          <label className="flex items-center gap-2" title={t("loginTitle")}>
            <span className="w-20 shrink-0 whitespace-nowrap text-slate-500 sm:w-auto">{t("testAs")}</span>
            <select
              value={me}
              onChange={(e) => changeUser(e.target.value)}
              disabled={users.length === 0}
              className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-2 py-1 disabled:opacity-40 sm:flex-none"
            >
              <option value="">{t("notLoggedIn")}</option>
              {users.map((u) => (
                <option key={u.employee_no} value={u.employee_no}>
                  {u.name}（{u.department}・{u.employment_type}）
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-2">
            <span className="w-20 shrink-0 whitespace-nowrap text-slate-500 sm:w-auto">{t("document")}</span>
            <select
              value={source}
              onChange={(e) => setSource(e.target.value)}
              className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-2 py-1 sm:flex-none"
            >
              {sources.map((s) => (
                <option key={s.source} value={s.source}>
                  {s.source.replace(/\.pdf$/, "")}（{s.chunks}）
                </option>
              ))}
            </select>
          </label>
          <label
            className={`flex items-center gap-2 ${me ? "" : "opacity-40"}`}
            title={t("prefetchTitle")}
          >
            <span className="w-20 shrink-0 whitespace-nowrap text-slate-500 sm:w-auto">{t("prefetch")}</span>
            <select
              value={prefetch}
              onChange={(e) => setPrefetch(e.target.value as Prefetch)}
              disabled={!me}
              className="min-w-0 flex-1 rounded-md border border-slate-300 bg-white px-2 py-1 disabled:opacity-60 sm:flex-none"
            >
              <option value="all">{t("prefetchAll")}</option>
              <option value="rules">{t("prefetchRules")}</option>
              <option value="none">{t("prefetchNone")}</option>
              <option value="auto">{t("prefetchAuto")}</option>
            </select>
          </label>
        </div>
        )}
      </header>

      {apiError && <div className="bg-red-50 px-6 py-2 text-sm text-red-700">{fmtError(apiError)}</div>}

      <div className="flex min-h-0 flex-1">
        {/* ---------- 左：历史记录 ---------- */}
        {historyOk && (
          <HistorySidebar
            asUser={historyAs}
            refreshKey={historyKey}
            activeId={activeHistory}
            disabled={busy}
            onOpen={(id) => {
              setHistOpen(false);
              openHistory(id);
            }}
            onNew={() => {
              setHistOpen(false);
              newChat();
            }}
            open={histOpen}
            onClose={() => setHistOpen(false)}
            onDeleted={(id) => {
              if (id === "all" || id === activeHistory) newChat();
            }}
          />
        )}

        {/* ---------- 中：对话 ---------- */}
        <main className="flex min-w-0 flex-1 flex-col">
          <div className="flex-1 overflow-y-auto px-3 py-4 md:px-6 md:py-6">
            {msgs.length === 0 && (
              <div className="mx-auto mt-6 max-w-xl text-center md:mt-16">
                <p className="text-lg font-medium">
                  {me ? t("emptyTitleMe") : t("emptyTitle")}
                </p>
                <p className="mt-1 text-sm text-slate-500">
                  {me ? t("emptyHintMe") : t("emptyHint")}
                </p>
                <div className="mt-6 grid gap-2 sm:grid-cols-2">
                  {(me ? EXAMPLES_ME : EXAMPLES)[lang].map((q) => (
                    <button
                      key={q}
                      onClick={() => send(q)}
                      className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-left text-sm hover:border-indigo-400 hover:bg-indigo-50"
                    >
                      {q}
                    </button>
                  ))}
                </div>
              </div>
            )}
            <div className="mx-auto flex max-w-3xl flex-col gap-4">
              {msgs.map((m, i) =>
                m.role === "user" ? (
                  <div key={i} className="max-w-[88%] self-end rounded-2xl md:max-w-[80%] rounded-br-sm bg-indigo-600 px-4 py-2 text-white whitespace-pre-wrap">
                    {m.text}
                  </div>
                ) : (
                  <div
                    key={i}
                    onClick={() => setSelected(i)}
                    className={`max-w-full cursor-pointer self-start md:max-w-[90%] rounded-2xl rounded-bl-sm border bg-white px-4 py-3 shadow-sm ${
                      selected === i ? "border-indigo-300" : "border-slate-200"
                    }`}
                  >
                    {m.tools && m.tools.length > 0 && (
                      <div className="mb-2 flex flex-wrap gap-1.5">
                        {m.tools.map((tl, j) => (
                          <span key={j} className="rounded-md bg-amber-50 px-2 py-0.5 text-xs text-amber-800 ring-1 ring-amber-200">
                            🔧 {toolLabel(tl)}
                            {typeof tl.args.query === "string" ? `：${tl.args.query}` : ""}
                          </span>
                        ))}
                      </div>
                    )}
                    {m.streaming && !m.text && !m.citations && !m.tools && <p className="text-sm text-slate-400">{me ? t("thinking") : t("searching")}</p>}
                    {m.streaming && !m.text && m.tools && <p className="text-sm text-slate-400">{t("thinking")}</p>}
                    {m.streaming && !m.text && m.citations && <p className="text-sm text-slate-400">{t("generating")}</p>}
                    <div className="leading-relaxed whitespace-pre-wrap">
                      <RichText text={m.text} />
                      {m.streaming && m.text && <span className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-slate-400 align-middle" />}
                    </div>
                    {m.error && <p className="mt-2 text-sm text-red-600">{t("error")}：{m.error}</p>}
                    {m.citations && m.citations.length > 0 && (
                      <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2">
                        <span className="text-xs text-slate-400">{t("sources")}</span>
                        {m.citations.map((c, j) => (
                          <button
                            key={j}
                            onClick={(e) => {
                              e.stopPropagation();
                              setSelected(i);
                              setFocusCite(j);
                              // 电脑：打开右侧抽屉；手机（窄屏没有右侧栏）：从底部弹出
                              const wide = window.matchMedia("(min-width: 1024px)").matches;
                              if (wide) toggleCites(true);
                              else setSheetOpen(true);
                              const id = wide ? `cite-${j}` : `mcite-${j}`;
                              setTimeout(() => document.getElementById(id)?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 50);
                            }}
                            className="rounded-full bg-slate-100 px-2 py-0.5 text-xs text-slate-700 hover:bg-indigo-100"
                          >
                            [{j + 1}] {c.title.split("（")[0]} · p.{c.page}
                          </button>
                        ))}
                        {m.timing && (
                          <span className="ml-auto text-xs text-slate-400">
                            {t("timing", { r: m.timing.retrieve, g: m.timing.generate })}
                          </span>
                        )}
                        {m.savedAt && (
                          <span className="ml-auto text-xs text-slate-400">
                            {t("fromHistory")} · {new Date(m.savedAt).toLocaleString(locale)}
                            {m.seconds != null && ` · ${m.seconds}s`}
                          </span>
                        )}
                      </div>
                    )}
                  </div>
                ),
              )}
              <div ref={bottomRef} />
            </div>
          </div>

          {/* ---------- 输入框 ---------- */}
          <div className="border-t border-slate-200 bg-white px-3 pt-2 pb-[max(0.5rem,env(safe-area-inset-bottom))] md:px-6 md:py-3">
            <div className="mx-auto flex max-w-3xl items-end gap-2">
              <textarea
                value={input}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={(e) => {
                  // 日语输入法正在变换（isComposing）时按 Enter 是确定候选词，不能发送
                  if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
                    e.preventDefault();
                    send(input);
                  }
                }}
                rows={2}
                enterKeyHint="send"
                placeholder={t("inputPlaceholder")}
                className="flex-1 resize-none rounded-xl border border-slate-300 px-3 py-2 focus:border-indigo-400 focus:outline-none"
              />
              {busy ? (
                <button onClick={() => abortRef.current?.abort()} className="rounded-xl bg-slate-200 px-4 py-2 text-sm">
                  {t("stop")}
                </button>
              ) : (
                <button
                  onClick={() => send(input)}
                  disabled={!input.trim()}
                  className="rounded-xl bg-indigo-600 px-4 py-2 text-sm text-white disabled:opacity-40"
                >
                  {t("send")}
                </button>
              )}
            </div>
          </div>
        </main>

        {/* ---------- 右：根拠条文（可以展开 / 收起的抽屉） ---------- */}
        <aside
          className={`hidden shrink-0 border-l border-slate-200 bg-white transition-[width] duration-200 lg:flex lg:flex-col ${
            citesOpen ? "w-[380px]" : "w-11"
          }`}
        >
          {citesOpen ? (
            <>
              <div className="flex items-center justify-between px-5 pt-4 pb-2">
                <h2 className="text-sm font-semibold text-slate-600">
                  {t("citedArticles")}
                  {panel?.citations?.length ? <span className="ml-1.5 text-slate-400">{panel.citations.length}</span> : null}
                </h2>
                <button
                  onClick={() => toggleCites(false)}
                  title={t("collapse")}
                  aria-label={t("collapse")}
                  className="rounded-md px-1.5 py-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                >
                  »
                </button>
              </div>
              <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-16">
                {citeList("cite")}
              </div>
            </>
          ) : (
            <button
              onClick={() => toggleCites(true)}
              title={t("expand")}
              aria-label={t("expand")}
              className="flex h-full flex-col items-center gap-2 pt-4 text-slate-500 hover:bg-slate-50 hover:text-indigo-600"
            >
              <span>«</span>
              <span className="text-xs [writing-mode:vertical-rl]">{t("citedArticles")}</span>
              {panel?.citations?.length ? (
                <span className="rounded-full bg-indigo-100 px-1.5 text-xs text-indigo-700">{panel.citations.length}</span>
              ) : null}
            </button>
          )}
        </aside>
      </div>

      {/* ---------- 手机：依据条文从底部弹出 ---------- */}
      {sheetOpen && (
        <div className="fixed inset-0 z-40 flex flex-col justify-end bg-black/30 lg:hidden" onClick={() => setSheetOpen(false)}>
          <div
            onClick={(e) => e.stopPropagation()}
            className="flex max-h-[75dvh] flex-col rounded-t-2xl bg-white pb-[env(safe-area-inset-bottom)] shadow-xl"
          >
            <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3">
              <h2 className="text-sm font-semibold text-slate-600">
                {t("citedArticles")}
                {panel?.citations?.length ? <span className="ml-1.5 text-slate-400">{panel.citations.length}</span> : null}
              </h2>
              <button onClick={() => setSheetOpen(false)} aria-label={t("collapse")} className="rounded-md px-2 text-lg text-slate-400 hover:bg-slate-100">
                ×
              </button>
            </div>
            <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4">{citeList("mcite")}</div>
          </div>
        </div>
      )}
    </div>
  );
}
