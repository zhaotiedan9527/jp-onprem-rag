// 和 FastAPI 后端通信。地址可以用环境变量 NEXT_PUBLIC_API_URL 改（默认本机 8080）
// Agent 的预取模式（见 docs/notes/agent_model_comparison.md）
export type Prefetch = "all" | "rules" | "none";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8080";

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

export async function fetchSources(): Promise<Source[]> {
  const r = await fetch(`${API_URL}/sources`);
  if (!r.ok) throw new Error(`GET /sources ${r.status}`);
  return r.json();
}

export async function fetchUsers(): Promise<User[]> {
  const r = await fetch(`${API_URL}/users`);
  if (!r.ok) throw new Error(`GET /users ${r.status}`);
  return r.json();
}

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
  body: { question: string; source?: string; k?: number; rerank?: number; employee_no?: string; prefetch?: Prefetch; user_no?: string },
  h: Handlers,
  signal?: AbortSignal,
) {
  // 选了登录用户 → Agent 接口（规则 + 本人人事数据）；没选 → 普通的规则问答
  const path = body.employee_no ? "/chat/stream" : "/ask/stream";
  const r = await fetch(`${API_URL}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
    signal,
  });
  if (!r.ok || !r.body) {
    const detail = await r.json().then((j) => j.detail).catch(() => r.statusText);
    throw new Error(`${r.status} ${detail}`);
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
    headers: body ? { "Content-Type": "application/json" } : undefined,
    body: body ? JSON.stringify(body) : undefined,
  });
  if (!r.ok) {
    const detail = await r.json().then((j) => j.detail).catch(() => r.statusText);
    throw new Error(typeof detail === "string" ? detail : `${r.status}`);
  }
  return r.json();
}

// ---------------- 聊天历史 ----------------
// 演示阶段用 user（社员番号，未登录 = guest）区分；以后做了登录，改成后端从登录信息里取
export const fetchHistory = (user: string, q?: string) =>
  req<HistoryItem[]>("GET", `/history?user=${encodeURIComponent(user)}${q ? `&q=${encodeURIComponent(q)}` : ""}`);
export const fetchHistoryDetail = (user: string, id: number) =>
  req<HistoryDetail>("GET", `/history/${id}?user=${encodeURIComponent(user)}`);
export const deleteHistory = (user: string, id: number) => req("DELETE", `/history/${id}?user=${encodeURIComponent(user)}`);
export const clearHistory = (user: string) => req<{ deleted: number }>("DELETE", `/history?user=${encodeURIComponent(user)}`);

// ---------------- 一键评测 ----------------
export type Dataset = { name: string; kind: "rag" | "agent"; questions: number };
export type EvalStatus = "running" | "done" | "failed" | "cancelled";
export type ModeStats = {
  n: number;
  tool_ok: number | null;
  tool_ok_model: number | null;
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
  params: { model?: string; judge?: string | null; limit?: number | null; questions?: number; prefetch?: string; k?: number; rerank?: number };
  status: EvalStatus;
  total: number;
  done_count: number;
  metrics: { n?: number; recall?: number | null; accuracy?: number | null; minutes?: number; by_mode?: Record<string, ModeStats> };
  error: string | null;
  started_at: string;
  finished_at: string | null;
  summary_md?: string | null;
};
export type EvalStart = { dataset: string; limit?: number; judge: boolean; prefetch: string; k: number; rerank: number };
export type EvalLog = { lines: string[]; next_offset: number; status: EvalStatus; done_count: number; total: number };

export const fetchDatasets = () => req<Dataset[]>("GET", "/eval/datasets");
export const fetchRuns = () => req<EvalRun[]>("GET", "/eval/runs");
export const fetchRun = (id: number) => req<EvalRun>("GET", `/eval/runs/${id}`);
export const startRun = (body: EvalStart) => req<{ id: number }>("POST", "/eval/runs", body);
export const fetchRunLog = (id: number, offset: number) => req<EvalLog>("GET", `/eval/runs/${id}/log?offset=${offset}`);
export const cancelRun = (id: number) => req("POST", `/eval/runs/${id}/cancel`);
export const deleteRun = (id: number) => req("DELETE", `/eval/runs/${id}`);
export const downloadUrl = (id: number, fmt: "md" | "jsonl" | "log") => `${API_URL}/eval/runs/${id}/download?fmt=${fmt}`;
