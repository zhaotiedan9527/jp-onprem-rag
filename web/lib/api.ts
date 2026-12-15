// 和 FastAPI 后端通信。地址可以用环境变量 NEXT_PUBLIC_API_URL 改（默认本机 8080）
// Agent 的预取模式（见 docs/notes/agent_model_comparison.md）
export type Prefetch = "all" | "rules" | "none";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8080";

export type Citation = { source: string; page: number; title: string; score: number; text: string };
export type Timing = { retrieve: number; generate: number; total: number };
export type Source = { source: string; chunks: number };
export type User = { employee_no: string; name: string; department: string; employment_type: string };
export type ToolCall = { name: string; label: string; args: Record<string, unknown> };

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
};

/**
 * 调用 POST /ask/stream，按 Server-Sent Events 格式逐条解析：
 *   event: citations / token / reset / done / error
 *   data: JSON
 * 浏览器自带的 EventSource 只支持 GET，所以这里用 fetch + 读取流 自己解析。
 */
export async function askStream(
  body: { question: string; source?: string; k?: number; rerank?: number; employee_no?: string; prefetch?: Prefetch },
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
      else if (event === "error") throw new Error(payload);
    }
  }
}
