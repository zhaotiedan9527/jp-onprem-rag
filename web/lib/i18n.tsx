"use client";

// 界面多语言（中文 / 日本語 / English）。
// 只翻译界面文字；回答的语言由提问的语言决定（后端判断），和这里的设置无关。
// 选择保存在浏览器的 localStorage，下次打开还是同一种语言。
import { createContext, useCallback, useContext, useEffect, useSyncExternalStore } from "react";

export type Lang = "ja" | "zh" | "en";
export const LANGS: { code: Lang; label: string }[] = [
  { code: "zh", label: "中文" },
  { code: "ja", label: "日本語" },
  { code: "en", label: "English" },
];
export const LOCALE: Record<Lang, string> = { ja: "ja-JP", zh: "zh-CN", en: "en-US" };

const dict = {
  // ---- 共通 / 导航 ----
  appTitle: { ja: "社内規程 QA", zh: "公司规章问答", en: "Company Rules Q&A" },
  appSubtitle: { ja: "オンプレ RAG · 回答には必ず根拠条文を表示", zh: "本地部署 RAG · 每个回答都附上依据条文", en: "On-prem RAG · every answer cites its source articles" },
  navChat: { ja: "チャット", zh: "聊天", en: "Chat" },
  navEval: { ja: "評価", zh: "评测", en: "Evaluation" },
  settings: { ja: "設定", zh: "设置", en: "Settings" },
  language: { ja: "表示言語", zh: "界面语言", en: "Language" },
  languageNote: {
    ja: "画面の表示だけが変わります。回答は質問と同じ言語になります。",
    zh: "只改变界面文字。回答的语言和提问的语言一致。",
    en: "Changes the interface only. Answers follow the language of your question.",
  },
  apiDown: {
    ja: "API（{url}）に接続できません。uvicorn が起動しているか確認してください。",
    zh: "无法连接 API（{url}）。请确认 uvicorn 是否已启动。",
    en: "Cannot reach the API ({url}). Check that uvicorn is running.",
  },
  model: { ja: "モデル", zh: "模型", en: "Model" },
  delete: { ja: "削除", zh: "删除", en: "Delete" },
  back: { ja: "戻る", zh: "取消", en: "Cancel" },

  // ---- 聊天页 顶栏 ----
  login: { ja: "ログイン", zh: "登录", en: "Sign in" },
  loginTitle: { ja: "デモ用：本番ではログイン（SSO）で決まります", zh: "演示用：正式系统由登录（SSO）决定", en: "Demo only: in production this comes from SSO" },
  notLoggedIn: { ja: "なし（規程QAのみ）", zh: "不选（只问规章）", en: "None (rules Q&A only)" },
  testAs: { ja: "テスト社員", zh: "测试员工", en: "Test as" },
  adminBadge: { ja: "管理者", zh: "管理员", en: "Admin" },
  kickedOut: {
    ja: "同じアカウントで別の場所からログインされたため、ログアウトしました。",
    zh: "该账号已在其他地方登录，你已被下线。",
    en: "You were signed out because this account signed in somewhere else.",
  },
  logout: { ja: "ログアウト", zh: "退出", en: "Sign out" },
  loginHeading: { ja: "ログイン", zh: "登录", en: "Sign in" },
  username: { ja: "ユーザー名", zh: "用户名", en: "Username" },
  password: { ja: "パスワード", zh: "密码", en: "Password" },
  loginButton: { ja: "ログイン", zh: "登录", en: "Sign in" },
  loggingIn: { ja: "ログイン中…", zh: "登录中…", en: "Signing in…" },
  loginHint: {
    ja: "アカウントは管理者がコマンドで作成します（uv run python -m api.users）。",
    zh: "账号由管理员用命令创建（uv run python -m api.users）。",
    en: "Accounts are created by an admin with a command (uv run python -m api.users).",
  },
  collapse: { ja: "閉じる", zh: "收起", en: "Collapse" },
  expand: { ja: "根拠条文を開く", zh: "展开依据条文", en: "Show cited articles" },
  modelSection: { ja: "回答モデル（管理者）", zh: "回答模型（管理员）", en: "Answer model (admin)" },
  backendOllama: { ja: "ローカル（Ollama）", zh: "本地（Ollama）", en: "Local (Ollama)" },
  backendPod: { ja: "リモート（RunPod）", zh: "远程（RunPod）", en: "Remote (RunPod)" },
  podId: { ja: "Pod ID", zh: "Pod ID", en: "Pod ID" },
  podIdHint: { ja: "RunPod コンソールの Pod 名の下の英数字", zh: "RunPod 控制台里 Pod 名字下面的那串字母数字", en: "The ID under the pod name in the RunPod console" },
  testConn: { ja: "接続テスト", zh: "测试连接", en: "Test" },
  save: { ja: "保存して切替", zh: "保存并切换", en: "Save & switch" },
  saved: { ja: "切り替えました", zh: "已切换", en: "Switched" },
  connOk: { ja: "接続OK（{ms}ms）：{models}", zh: "连接成功（{ms}ms）：{models}", en: "OK ({ms}ms): {models}" },
  connFail: { ja: "接続できません：{error}", zh: "连接失败：{error}", en: "Failed: {error}" },
  currentModel: { ja: "現在：{model}", zh: "当前：{model}", en: "Now: {model}" },
  apiKeyMissing: {
    ja: "⚠ .env に VLLM_API_KEY がありません（Pod の接続に必要）",
    zh: "⚠ .env 里没有 VLLM_API_KEY（连接 Pod 需要）",
    en: "⚠ VLLM_API_KEY is not set in .env (needed for the pod)",
  },
  history: { ja: "履歴", zh: "历史记录", en: "History" },
  rerankHint: { ja: "検索 15 件 → 上位 3 件に絞る", zh: "检索 15 段 → 精排取前 3 段", en: "Retrieve 15 → rerank to top 3" },
  rerankPodOnly: { ja: "RunPod 使用時のみ", zh: "仅在使用 RunPod 时可用", en: "Only with RunPod" },
  modelNote: {
    ja: "API キーは .env にのみ保存。検索用 Embedding は切り替わりません。",
    zh: "API Key 只放在 .env 里。检索用的 Embedding 不会切换。",
    en: "The API key stays in .env. Retrieval embeddings are not switched.",
  },
  document: { ja: "対象文書", zh: "检索文档", en: "Document" },
  prefetch: { ja: "事前取得", zh: "预取", en: "Prefetch" },
  prefetchTitle: {
    ja: "Agent の事前取得：全部＝本人データと条文をサーバーが先に取得（小型モデル向け）／条文のみ＝条文検索だけ必須、本人データはモデルが判断（大型モデル推奨）／なし＝すべてモデルに任せる（比較実験用）",
    zh: "Agent 预取：全部＝服务器先取好本人数据和条文（小模型用）／仅条文＝只强制检索条文，本人数据由模型决定（大模型推荐）／不预取＝全部交给模型（对比实验用）",
    en: "Agent prefetch: All = server fetches your data and rules first (small models) / Rules only = rule search is forced, the model decides on personal data (recommended for large models) / None = leave everything to the model (for comparison)",
  },
  prefetchAll: { ja: "全部", zh: "全部", en: "All" },
  prefetchRules: { ja: "条文のみ", zh: "仅条文", en: "Rules only" },
  prefetchNone: { ja: "なし", zh: "不预取", en: "None" },
  topK: { ja: "Top-K（検索で取る条文の数）", zh: "Top-K（检索取几段条文）", en: "Top-K (passages retrieved)" },
  topKHint: { ja: "大きいほど見落としは減るが、ノイズも増える（既定 3）", zh: "越大越不容易漏，但无关内容也越多（默认 3）", en: "Larger = fewer misses but more noise (default 3)" },
  retrievalMode: { ja: "検索方式", zh: "检索方式", en: "Retrieval" },
  rtDefault: { ja: "サーバー既定", zh: "服务器默认", en: "Server default" },
  rtVector: { ja: "ベクトル", zh: "向量", en: "Vector" },
  rtHybrid: { ja: "ハイブリッド（BM25＋ベクトル）", zh: "混合（BM25＋向量）", en: "Hybrid (BM25 + vector)" },
  translateQ: { ja: "日本語以外の質問は日本語に翻訳して検索", zh: "非日语问题先翻成日语再检索", en: "Translate non-Japanese questions before search" },
  s_translate: { ja: "翻訳検索", zh: "翻译检索", en: "translated search" },
  prefetchAuto: { ja: "自動（質問で判定）", zh: "自动（按问题判断）", en: "Auto (by question)" },
  rerankOff: { ja: "reranker 未設定", zh: "未配置 reranker", en: "Reranker not configured" },

  // ---- 聊天页 主体 ----
  emptyTitleMe: { ja: "就業規則とあなたの人事データをもとに回答します", zh: "根据就业规则和你的人事数据回答", en: "Answers are based on the work rules and your HR data" },
  emptyTitle: { ja: "就業規則について質問してください", zh: "请提问关于就业规则的问题", en: "Ask a question about the work rules" },
  emptyHintMe: {
    ja: "「私の年休は？」のような質問は、本人のデータだけを参照して回答します。",
    zh: "像「我的年假还剩几天？」这样的问题，只会查你本人的数据。",
    en: "Questions like “How much leave do I have?” only look at your own data.",
  },
  emptyHint: {
    ja: "日本語・中国語・英語どれでも OK。右上の「テスト社員」を選ぶと、その社員の年休データも使えます。",
    zh: "日语、中文、英语都可以。在右上角「测试员工」里选一个员工，就能查询他的年假数据。",
    en: "Japanese, Chinese or English are all fine. Pick a “Test as” employee at the top right to use their leave data.",
  },
  thinking: { ja: "考え中…", zh: "思考中…", en: "Thinking…" },
  searching: { ja: "条文を検索中…", zh: "正在检索条文…", en: "Searching the rules…" },
  generating: { ja: "回答を生成中…", zh: "正在生成回答…", en: "Writing the answer…" },
  error: { ja: "エラー", zh: "错误", en: "Error" },
  sources: { ja: "根拠", zh: "依据", en: "Sources" },
  timing: { ja: "検索 {r}s · 生成 {g}s", zh: "检索 {r}s · 生成 {g}s", en: "Search {r}s · Generate {g}s" },
  fromHistory: { ja: "履歴", zh: "历史", en: "History" },
  inputPlaceholder: { ja: "質問を入力（Enter で送信、Shift+Enter で改行）", zh: "输入问题（Enter 发送，Shift+Enter 换行）", en: "Type a question (Enter to send, Shift+Enter for a new line)" },
  stop: { ja: "停止", zh: "停止", en: "Stop" },
  send: { ja: "送信", zh: "发送", en: "Send" },
  citedArticles: { ja: "根拠条文", zh: "依据条文", en: "Cited articles" },
  citedEmpty: { ja: "質問すると、検索された条文がここに表示されます。", zh: "提问后，检索到的条文会显示在这里。", en: "Retrieved articles appear here after you ask." },
  tool_search_rules: { ja: "就業規則を検索", zh: "检索就业规则", en: "Search rules" },
  tool_get_my_profile: { ja: "社員情報を取得", zh: "查询员工信息", en: "Get my profile" },
  tool_get_my_leave_balance: { ja: "年休残日数を取得", zh: "查询年假余额", en: "Get leave balance" },
  tool_get_my_leave_history: { ja: "年休取得履歴を取得", zh: "查询请假记录", en: "Get leave history" },
  relevance: { ja: "関連度", zh: "相关度", en: "Relevance" },
  historyOpenError: { ja: "履歴を開けません", zh: "无法打开历史记录", en: "Cannot open this history item" },

  // ---- 左侧历史 ----
  newChat: { ja: "＋ 新しい会話", zh: "＋ 新对话", en: "＋ New chat" },
  searchHistory: { ja: "履歴を検索", zh: "搜索历史", en: "Search history" },
  historyLoadError: { ja: "履歴を読み込めません", zh: "无法读取历史记录", en: "Cannot load history" },
  notFound: { ja: "見つかりません", zh: "没有找到", en: "No matches" },
  noHistory: { ja: "まだ履歴はありません", zh: "还没有历史记录", en: "No history yet" },
  today: { ja: "今日", zh: "今天", en: "Today" },
  yesterday: { ja: "昨日", zh: "昨天", en: "Yesterday" },
  last7: { ja: "過去7日間", zh: "最近 7 天", en: "Previous 7 days" },
  older: { ja: "それ以前", zh: "更早", en: "Older" },
  clearAll: { ja: "履歴を全部削除", zh: "清空全部历史", en: "Delete all history" },
  clearConfirm: { ja: "全部削除しますか？", zh: "确定全部删除吗？", en: "Delete everything?" },
  yes: { ja: "はい", zh: "是", en: "Yes" },
  no: { ja: "いいえ", zh: "否", en: "No" },

  // ---- 評価页 ----
  runEval: { ja: "評価を実行", zh: "运行评测", en: "Run an evaluation" },
  runEvalHint: { ja: "評価セットの質問を順に回答させ、自動でチェック・採点します。", zh: "让模型依次回答评测集里的问题，自动检查并打分。", en: "The model answers each question in the set; answers are checked and scored automatically." },
  dataset: { ja: "評価セット", zh: "评测集", en: "Dataset" },
  ds_ja: { ja: "就業規則 RAG（日本語 {n} 題）", zh: "就业规则 RAG（日语 {n} 题）", en: "Work rules RAG ({n} Japanese Qs)" },
  ds_zh: { ja: "社員手帳 RAG（中国語 {n} 題）", zh: "员工手册 RAG（中文 {n} 题）", en: "Handbook RAG ({n} Chinese Qs)" },
  ds_agent: { ja: "Agent（規則＋人事DB {n} 題）", zh: "Agent（规则＋人事库 {n} 题）", en: "Agent (rules + HR DB, {n} Qs)" },
  prefetchMode: { ja: "事前取得モード", zh: "预取模式", en: "Prefetch mode" },
  pfAll: { ja: "全部（本人データ＋条文）", zh: "全部（本人数据＋条文）", en: "All (personal data + rules)" },
  pfMatrix: { ja: "4モードを比較（時間 4 倍）", zh: "4 种模式对比（时间 ×4）", en: "Compare all 4 modes (4× time)" },
  rerank15: { ja: "Reranker（15 → {k}）", zh: "Reranker（15 → {k}）", en: "Reranker (15 → {k})" },
  questions: { ja: "題数（空欄 = 全部{n}）", zh: "题数（留空 = 全部{n}）", en: "Questions (blank = all{n})" },
  questionsN: { ja: " {n} 題", zh: " {n} 题", en: " {n}" },
  limitPlaceholder: { ja: "例：3（まず試す）", zh: "例：3（先试一下）", en: "e.g. 3 (quick try)" },
  judge: { ja: "LLM で採点（0/1/2）", zh: "用 LLM 打分（0/1/2）", en: "Score with an LLM judge (0/1/2)" },
  judgeHint: { ja: "オフにすると速いが、数字が正しいかは判定しない。", zh: "关闭会更快，但不判断数字是否正确。", en: "Faster when off, but numbers are not checked." },
  start: { ja: "開始", zh: "开始", en: "Start" },
  alreadyRunning: { ja: "実行中の評価があります", zh: "已有评测在运行", en: "An evaluation is running" },
  evalNotes: {
    ja: "・同時に実行できる評価は 1 つ（モデルの負荷・計測のため）。\n・ページを閉じても評価は続きます。\n・Agent 評価は人事DB（docker compose up -d db）が必要。",
    zh: "・同一时间只能运行 1 个评测（模型负载和计时准确）。\n・关闭页面评测也会继续。\n・Agent 评测需要人事数据库（docker compose up -d db）。",
    en: "• Only one evaluation at a time (model load and timing).\n• It keeps running if you close the page.\n• Agent evaluation needs the HR database (docker compose up -d db).",
  },
  evalN: { ja: "評価 #{id}", zh: "评测 #{id}", en: "Run #{id}" },
  cancel: { ja: "中止", zh: "中止", en: "Cancel" },
  tabLog: { ja: "ログ", zh: "日志", en: "Log" },
  tabSummary: { ja: "集計", zh: "汇总", en: "Summary" },
  waitingLog: { ja: "ログを待っています…", zh: "等待日志…", en: "Waiting for log…" },
  summaryLater: { ja: "評価が終わると集計表がここに表示されます。", zh: "评测结束后，汇总表会显示在这里。", en: "The summary appears here when the run finishes." },
  pickAndStart: { ja: "左で評価セットを選んで「開始」を押してください。", zh: "请在左侧选择评测集，然后点击「开始」。", en: "Pick a dataset on the left and press Start." },
  runs: { ja: "評価の記録", zh: "评测记录", en: "Past runs" },
  runsHint: { ja: "チューニングのたびに実行して、数字の変化を比べます。", zh: "每次调优后运行一次，对比数字的变化。", en: "Run after each tuning change and compare the numbers." },
  colDate: { ja: "日時", zh: "时间", en: "Date" },
  colSettings: { ja: "設定", zh: "设置", en: "Settings" },
  colResult: { ja: "結果", zh: "结果", en: "Result" },
  colTime: { ja: "所要", zh: "用时", en: "Time" },
  colStatus: { ja: "状態", zh: "状态", en: "Status" },
  noRuns: { ja: "まだ記録はありません", zh: "还没有记录", en: "No runs yet" },
  minutes: { ja: "{n} 分", zh: "{n} 分钟", en: "{n} min" },
  st_running: { ja: "実行中", zh: "运行中", en: "Running" },
  st_done: { ja: "完了", zh: "完成", en: "Done" },
  st_failed: { ja: "失敗", zh: "失败", en: "Failed" },
  st_cancelled: { ja: "中止", zh: "已中止", en: "Cancelled" },
  s_prefetch: { ja: "事前取得 {m}", zh: "预取 {m}", en: "prefetch {m}" },
  s_matrix: { ja: "全モード比較", zh: "全部模式对比", en: "all-mode comparison" },
  s_first: { ja: "先頭 {n} 題", zh: "前 {n} 题", en: "first {n}" },
  s_nojudge: { ja: "採点なし", zh: "不打分", en: "no scoring" },
  r_acc: { ja: "正答率", zh: "正答率", en: "Accuracy" },
  r_facts: { ja: "数字", zh: "关键数字", en: "Facts" },
  r_grounded: { ja: "依拠", zh: "依据性", en: "Grounded" },
  loadRunsError: { ja: "評価記録を読み込めません", zh: "无法读取评测记录", en: "Cannot load past runs" },
} satisfies Record<string, Record<Lang, string>>;

export type Key = keyof typeof dict;

// ---- 当前语言：存 localStorage，用 useSyncExternalStore 读（服务器渲染时先用日语）----
const STORAGE_KEY = "ui-lang";
const listeners = new Set<() => void>();

function readLang(): Lang {
  const v = typeof window === "undefined" ? null : window.localStorage.getItem(STORAGE_KEY);
  return v === "zh" || v === "en" || v === "ja" ? v : "ja";
}

function subscribe(cb: () => void) {
  listeners.add(cb);
  window.addEventListener("storage", cb); // 其他标签页改了也同步
  return () => {
    listeners.delete(cb);
    window.removeEventListener("storage", cb);
  };
}

export function setLang(l: Lang) {
  window.localStorage.setItem(STORAGE_KEY, l);
  listeners.forEach((cb) => cb());
}

// 错误信息：存「词典 key + 服务器原文」，显示时再翻译 → 切换语言后错误信息也跟着变
export type UiError = { key?: Key; vars?: Record<string, string | number>; detail?: string } | null;
export const errDetail = (e: unknown) => ({ detail: e instanceof Error ? e.message : String(e) });

type Ctx = {
  lang: Lang;
  t: (k: Key, vars?: Record<string, string | number>) => string;
  locale: string;
  fmtError: (e: UiError) => string;
};
const I18nContext = createContext<Ctx | null>(null);

export function I18nProvider({ children }: { children: React.ReactNode }) {
  const lang = useSyncExternalStore(subscribe, readLang, () => "ja" as Lang);
  const t = useCallback(
    (k: Key, vars?: Record<string, string | number>) => {
      let s: string = dict[k][lang];
      for (const [name, v] of Object.entries(vars ?? {})) s = s.replaceAll(`{${name}}`, String(v));
      return s;
    },
    [lang],
  );
  // <html lang> 也跟着变（屏幕阅读器、浏览器翻译会用到）
  useEffect(() => {
    document.documentElement.lang = lang === "zh" ? "zh-CN" : lang;
  }, [lang]);
  const fmtError = useCallback(
    (e: UiError) => (e ? [e.key ? t(e.key, e.vars) : "", e.detail ?? ""].filter(Boolean).join("：") : ""),
    [t],
  );
  return <I18nContext.Provider value={{ lang, t, locale: LOCALE[lang], fmtError }}>{children}</I18nContext.Provider>;
}

export function useI18n(): Ctx {
  const c = useContext(I18nContext);
  if (!c) throw new Error("useI18n must be used inside <I18nProvider>");
  return c;
}
