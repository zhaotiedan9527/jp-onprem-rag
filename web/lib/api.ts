// 和 FastAPI 后端通信。地址可以用环境变量 NEXT_PUBLIC_API_URL 改（默认本机 8080）
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8080";

export type Citation = { source: string; page: number; title: string; score: number; text: string };
export type Timing = { retrieve: number; generate: number; total: number };
export type Source = { source: string; chunks: number };

export async function fetchSources(): Promise<Source[]> {
  const r = await fetch(`${API_URL}/sources`);
  if (!r.ok) throw new Error(`GET /sources ${r.status}`);
  return r.json();
}

type Handlers = {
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
  body: { question: string; source?: string; k?: number; rerank?: number },
  h: Handlers,
  signal?: AbortSignal,
) {
  const r = await fetch(`${API_URL}/ask/stream`, {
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
      else if (event === "error") throw new Error(payload);
    }
  }
}
