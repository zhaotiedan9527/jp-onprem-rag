// 和 FastAPI 后端通信。地址可以用环境变量 NEXT_PUBLIC_API_URL 改。
// 不设置时：用「打开这个网页的主机名」的 8080 端口。这样局域网里的手机用 http://192.168.x.x:3000 打开时，
// API 也会去 http://192.168.x.x:8080，而不是手机自己的 localhost
// Agent 的预取模式（见 docs/notes/agent_model_comparison.md）
export type Prefetch = "all" | "rules" | "none" | "auto";

export const API_URL =
  process.env.NEXT_PUBLIC_API_URL ||
  (typeof window !== "undefined" ? `${window.location.protocol}//${window.location.hostname}:8080` : "http://localhost:8080");

export type Citation = { source: string; page: number; title: string; score: number; text: string };
export type Timing = { retrieve: number; generate: number; total: number };
export type Source = { source: string; chunks: number };
export type User = { employee_no: string; name: string; department: string; employment_type: string };
export type ToolCall = { name: string; label: string; args: Record<string, unknown>; pre?: boolean };
export type HistoryItem = { id: number; mode: "ask" | "agent"; question: string; created_at: string };
export type HistoryDetail = HistoryItem & {
  user_no: string;
  answer: string;
  citations: Citation[];
  tools: ToolCall[];
  settings: Record<string, unknown>;
  seconds: number | null;
};

// ---------------- 登录 token ----------------
// 登录成功后后端给一个 token（JWT），存在浏览器里；之后每个请求都放进 Authorization 请求头
const TOKEN_KEY = "auth-token";
export const getToken = () => (typeof window === "undefined" ? null : window.localStorage.getItem(TOKEN_KEY));
export const setToken = (t: string | null) =>
  t ? window.localStorage.setItem(TOKEN_KEY, t) : window.localStorage.removeItem(TOKEN_KEY);

function authHeaders(extra?: Record<string, string>): Record<string, string> {
  const t = getToken();
  return { ...(extra ?? {}), ...(t ? { Authorization: `Bearer ${t}` } : {}) };
}

// 401（没登录 / 过期）→ 通知 AuthProvider 退出并跳到登录页
// X-Auth-Reason: replaced = 同じアカウントで別の場所からログインされた（こちらは追い出された）
function check401(r: Response) {
  if (r.status === 401 && typeof window !== "undefined")
    window.dispatchEvent(new CustomEvent("auth:expired", { detail: r.headers.get("X-Auth-Reason") }));
}

async function errorOf(r: Response): Promise<Error> {
  const detail = await r.json().then((j) => j.detail).catch(() => r.statusText);
  return new Error(typeof detail === "string" ? detail : `${r.status}`);
}

export type Me = { username: string; role: "admin" | "user"; employee_no: string | null; display_name: string };

export async function apiLogin(username: string, password: string): Promise<{ token: string; user: Me }> {
  const r = await fetch(`${API_URL}/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!r.ok) throw await errorOf(r);
  return r.json();
}

export const fetchSources = () => req<Source[]>("GET", "/sources");
export const fetchUsers = () => req<User[]>("GET", "/users"); // admin のみ：テスト用に切り替えられる社員
export const fetchMe = () => req<Me>("GET", "/auth/me");

type Handlers = {
  onTool?: (t: ToolCall) => void; // Agent 调用了哪个工具（只有 /chat/stream 会发）
  onCitations: (c: Citation[]) => void;
  onToken: (t: string) => void;
  onReset: (t: string) => void; // 模型输出了思考过程时，用 </think> 之后的正文替换掉已显示的内容
  onDone: (t: Timing) => void;
  onSaved?: (h: HistoryItem) => void; // 回答结束后后端保存到历史记录
};

/**
 * 调用 POST /ask/stream，按 Server-Sent Events 格式逐条解析：
 *   event: citations / token / reset / done / error
 *   data: JSON
 * 浏览器自带的 EventSource 只支持 GET，所以这里用 fetch + 读取流 自己解析。
 */
export async function askStream(
  body: { question: string; source?: string; k?: number; rerank?: number; employee_no?: string; prefetch?: Prefetch; act_as?: string; agent?: boolean },
  h: Handlers,
  signal?: AbortSignal,
) {
  // 有对应员工 → Agent 接口（规则 + 本人人事数据）；没有 → 普通的规则问答
  const path = body.agent ? "/chat/stream" : "/ask/stream";
  const r = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: authHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok || !r.body) {
    check401(r);
    throw await errorOf(r);
  }
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n\n")) >= 0) {
      const block = buf.slice(0, i);
      buf = buf.slice(i + 2);
      const event = block.match(/^event: (.*)$/m)?.[1];
      const data = block.match(/^data: (.*)$/m)?.[1];
      if (!event || data === undefined) continue;
      const payload = JSON.parse(data);
      if (event === "citations") h.onCitations(payload);
      else if (event === "token") h.onToken(payload);
      else if (event === "reset") h.onReset(payload);
      else if (event === "done") h.onDone(payload);
      else if (event === "tool") h.onTool?.(payload);
      else if (event === "saved") h.onSaved?.(payload);
      else if (event === "error") throw new Error(payload);
    }
  }
}

// ---------------- 共通 ----------------
async function req<T>(method: string, path: string, body?: unknown): Promise<T> {
  const r = await fetch(`${API_URL}${path}`, {
    method,
    headers: authHeaders(body ? { "Content-Type": "application/json" } : undefined),
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    check401(r);
    throw await errorOf(r);
  }
  return r.json();
}

// ---------------- 聊天历史 ----------------
// 是谁的历史由登录信息决定（后端）。admin 切换了测试员工时，用 as=E1001 看那个员工的历史
const asQ = (as?: string) => (as ? `as=${encodeURIComponent(as)}` : "");
export const fetchHistory = (as?: string, q?: string) =>
  req<HistoryItem[]>("GET", `/history?${[asQ(as), q ? `q=${encodeURIComponent(q)}` : ""].filter(Boolean).join("&")}`);
export const fetchHistoryDetail = (as: string | undefined, id: number) => req<HistoryDetail>("GET", `/history/${id}?${asQ(as)}`);
export const deleteHistory = (as: string | undefined, id: number) => req("DELETE", `/history/${id}?${asQ(as)}`);
export const clearHistory = (as?: string) => req<{ deleted: number }>("DELETE", `/history?${asQ(as)}`);

// ---------------- 一键评测 ----------------
export type Dataset = { name: string; kind: "rag" | "agent"; questions: number };
export type EvalStatus = "running" | "done" | "failed" | "cancelled";
export type ModeStats = {
  n: number;
  tool_ok: number | null;
  tool_ok_model: number | null;
  facts_ok?: number | null;
  article_hit: number | null;
  grounded: number | null;
  lang_ok: number | null;
  accuracy: number | null;
  avg_seconds: number | null;
};
export type EvalRun = {
  id: number;
  kind: "rag" | "agent";
  dataset: string;
  params: { model?: string; label?: string; backend?: string; judge?: string | null; judge_prompt?: string | null; retrieval?: string; translate?: boolean; limit?: number | null; questions?: number; prefetch?: string; prompt?: string; k?: number; rerank?: number };
  status: EvalStatus;
  total: number;
  done_count: number;
  metrics: { n?: number; recall?: number | null; accuracy?: number | null; minutes?: number; by_mode?: Record<string, ModeStats> };
  error: string | null;
  started_at: string;
  finished_at: string | null;
  summary_md?: string | null;
};
export type EvalStart = { dataset: string; limit?: number; judge: boolean; prefetch: string; k: number; rerank: number; retrieval?: string; translate?: boolean };
export type EvalLog = { lines: string[]; next_offset: number; status: EvalStatus; done_count: number; total: number };

export const fetchDatasets = () => req<Dataset[]>("GET", "/eval/datasets");
export const fetchRuns = () => req<EvalRun[]>("GET", "/eval/runs");
export const fetchRun = (id: number) => req<EvalRun>("GET", `/eval/runs/${id}`);
export const startRun = (body: EvalStart) => req<{ id: number }>("POST", "/eval/runs", body);
export const fetchRunLog = (id: number, offset: number) => req<EvalLog>("GET", `/eval/runs/${id}/log?offset=${offset}`);
export const cancelRun = (id: number) => req("POST", `/eval/runs/${id}/cancel`);
export const deleteRun = (id: number) => req("DELETE", `/eval/runs/${id}`);
// 下载也要带 token，所以不能用普通的 <a href>：先取成 Blob，再让浏览器保存
export async function downloadRun(id: number, fmt: "md" | "jsonl" | "log") {
  const r = await fetch(`${API_URL}/eval/runs/${id}/download?fmt=${fmt}`, { headers: authHeaders() });
  if (!r.ok) {
    check401(r);
    throw await errorOf(r);
  }
  const name = r.headers.get("Content-Disposition")?.match(/filename="(.+)"/)?.[1] ?? `eval_${id}.${fmt}`;
  const url = URL.createObjectURL(await r.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  URL.revokeObjectURL(url);
}

// ---------------- admin：回答模型 ----------------
export type ModelInfo = {
  backend: "ollama" | "pod";
  pod_id: string;
  model: string;
  label: string;
  base_url: string;
  reranker: boolean;
  ollama_model: string;
  pod_model: string;
  ollama_label: string;
  pod_label: string;
  api_key_set: boolean;
  embedding: string;
};
export type ModelTest = { ok: boolean; url: string; models?: string[]; error?: string; ms: number };
export const fetchModel = () => req<ModelInfo>("GET", "/admin/model");
export const saveModel = (backend: string, pod_id: string) => req<ModelInfo>("PUT", "/admin/model", { backend, pod_id });
export const testModel = (backend: string, pod_id: string) => req<ModelTest>("POST", "/admin/model/test", { backend, pod_id });

// 界面上显示的模型名只取主名：qwen3:4b-instruct-2507-q4_K_M → qwen3、Qwen/Qwen3-32B-AWQ → qwen3（完整名放在 title 里）
// 界面上显示的模型名：短名字 + 参数量（"qwen3 4B" / "qwen3 32B"）。后端给了 label 就直接用；
// 旧的评测记录没有 label，就从全名里找 "4b" 这样的大小，Pod（名字只有 qwen3）默认 32B
export function shortModel(name?: string | null, label?: string | null, backend?: string | null) {
  if (label) return label;
  if (!name) return "—";
  const low = name.toLowerCase();
  const base = (low.split("/").pop() ?? low).split(":")[0].split("-")[0];
  const m = low.match(/[:\-_/](\d+(?:\.\d+)?)b(?![a-z])/);
  const size = m ? `${m[1]}B` : backend === "pod" ? "32B" : "";
  return size ? `${base} ${size}` : base;
}
