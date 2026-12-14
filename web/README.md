# web：社内規程 QA 聊天界面（Next.js）

左边对话（回答流式显示），右边显示回答所依据的条文原文。后端是仓库根目录的 FastAPI（`api/main.py`）。

```bash
# 1) 另开一个终端，先启动后端（仓库根目录）
uv run uvicorn api.main:app --reload --port 8080

# 2) 前端（本目录）
npm install        # 第一次
npm run dev        # 打开 http://localhost:3000
```

后端地址默认 `http://localhost:8080`，要改的话复制 `.env.example` 为 `.env.local` 再修改。

| 文件 | 作用 |
| --- | --- |
| `app/page.tsx` | 聊天页面（对话、根拠条文面板、文档选择、Reranker 开关） |
| `lib/api.ts` | 调用后端：`/sources`、`/health`、`/ask/stream`（解析 SSE 流） |
| `app/layout.tsx` / `app/globals.css` | 页面框架、字体（Tailwind CSS） |
