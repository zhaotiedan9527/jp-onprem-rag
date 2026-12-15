"""RAG 问答 API（FastAPI）。

把 rag/ 里现成的检索 + 生成包装成 HTTP 接口，以后的网页前端、Dify、数据库工具调用都走这里。

启动：uv run uvicorn api.main:app --reload --port 8080
文档：浏览器打开 http://localhost:8080/docs （自动生成，可以直接在页面上试）
"""
import json
import os
import time
from collections import Counter
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from rag import agent, config, hr, rerank, store
from rag.ask import answer, chat_stream, messages_for, retrieve

INDEX: dict = {}  # 启动时把索引读进内存，之后每次请求直接用，不用重复读文件


@asynccontextmanager
async def lifespan(app: FastAPI):
    INDEX["chunks"], INDEX["vectors"] = store.load()
    print(f"[api] 索引已加载：{len(INDEX['chunks'])} 块，LLM={config.LLM_MODEL}")
    yield


app = FastAPI(title="jp-onprem-rag API", version="0.1.0",
              description="社内規程 QA（オンプレ RAG）：bge-m3 检索 + 可选 reranker + Qwen3 生成", lifespan=lifespan)

# 允许网页前端（另一个端口，例如 localhost:3000）从浏览器直接调用这个 API
# 开发时前端端口可能是 3000、3001…，也可能用 127.0.0.1 打开，所以本机的任意端口都放行
app.add_middleware(CORSMiddleware,
                   allow_origins=[o for o in os.getenv("CORS_ORIGINS", "").split(",") if o],
                   allow_origin_regex=r"http://(localhost|127\.0\.0\.1)(:\d+)?",
                   allow_methods=["*"], allow_headers=["*"])


# ---------- 请求 / 响应的数据格式（Pydantic 会自动校验，并显示在 /docs 里） ----------
class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000, examples=["年次有給休暇は何日もらえますか？"])
    source: str | None = Field(None, description="只在这份文档里检索（不填 = 所有文档）",
                               examples=["モデル就業規則.pdf"])
    k: int = Field(config.TOP_K, ge=1, le=10, description="交给大模型的条文块数")
    rerank: int = Field(0, ge=0, le=50, description="先检索 N 块再用 reranker 选出 k 块；0 = 不用")


class Citation(BaseModel):
    source: str
    page: int
    title: str
    score: float
    text: str


class AskResponse(BaseModel):
    answer: str
    citations: list[Citation]
    seconds: dict[str, float]


# ---------- 接口 ----------
@app.get("/health", summary="健康检查")
def health():
    return {"status": "ok", "chunks": len(INDEX.get("chunks", [])), "llm": config.LLM_MODEL,
            "reranker": rerank.available(), "prefetch": agent.default_prefetch()}


@app.get("/sources", summary="可检索的文档列表")
def sources():
    cnt = Counter(c["source"] for c in INDEX["chunks"])
    return [{"source": s, "chunks": n} for s, n in cnt.items()]


def _check(req: "AskRequest"):
    if req.source and req.source not in {c["source"] for c in INDEX["chunks"]}:
        raise HTTPException(404, f"没有这份文档：{req.source}（可用文档见 GET /sources）")
    if req.rerank and not rerank.available():
        raise HTTPException(400, "没有配置 reranker（.env 里的 RERANK_BASE_URL）")


def _citation(h: dict) -> Citation:
    return Citation(source=h["source"], page=h["page"], title=h["title"], score=round(h["score"], 4),
                    text=h["text"][:300])


@app.post("/ask", response_model=AskResponse, summary="提问：检索 → 生成，返回回答和出处")
def ask(req: AskRequest):
    _check(req)
    t0 = time.time()
    res = answer(req.question, INDEX["chunks"], INDEX["vectors"], k=req.k, source=req.source, rerank_n=req.rerank)
    return AskResponse(
        answer=res["answer"],
        citations=[_citation(h) for h in res["hits"]],
        seconds={"retrieve": round(res["t_retrieve"], 2), "generate": round(res["t_generate"], 2),
                 "total": round(time.time() - t0, 2)},
    )


def _sse(event: str, data) -> str:
    """Server-Sent Events 的格式：每条消息是「event: 名字」+「data: 内容」+ 空行"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/ask/stream", summary="提问（流式）：先返回出处，再一段一段返回回答（SSE）")
def ask_stream(req: AskRequest):
    """返回 text/event-stream，事件顺序：
    citations（引用的条文）→ token × N（回答的一小段）→ done（耗时）。出错时发 error。"""
    _check(req)

    def gen():
        t0 = time.time()
        try:
            hits = retrieve(req.question, INDEX["chunks"], INDEX["vectors"], req.k, req.source, req.rerank)
            t1 = time.time()
            yield _sse("citations", [_citation(h).model_dump() for h in hits])
            for kind, text in chat_stream(messages_for(req.question, hits)):
                yield _sse(kind, text)
            yield _sse("done", {"retrieve": round(t1 - t0, 2), "generate": round(time.time() - t1, 2),
                                "total": round(time.time() - t0, 2)})
        except Exception as e:  # 流已经开始后不能再改 HTTP 状态码，只能用事件告诉前端
            yield _sse("error", str(e))

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------- Agent：规则 + 人事数据库 ----------------
class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000, examples=["私の年休はあと何日残っていますか？"])
    employee_no: str = Field(..., description="登录用户的社员番号（演示用；正式系统由登录认证决定）", examples=["E1001"])
    source: str | None = Field("モデル就業規則.pdf", description="查规则时用哪份文档")
    prefetch: Literal["all", "rules", "none"] | None = Field(
        None, description="预取模式：all=本人数据+条文都先查好（小模型）/ rules=只强制检索条文（大模型推荐）/ none=全交给模型。不填=服务器默认（AGENT_PREFETCH）")


@app.get("/users", summary="演示用：可选的登录用户（虚构员工）")
def users():
    try:
        return hr.list_employees()
    except Exception as e:
        raise HTTPException(503, f"人事データベースに接続できません：{e}")


@app.post("/chat/stream", summary="Agent（流式）：模型自己决定查规则还是查本人数据，再回答")
def chat_stream_api(req: ChatRequest):
    """事件：tool（调用了哪个工具）/ token / reset / citations / done / error"""
    if req.source and req.source not in {c["source"] for c in INDEX["chunks"]}:
        raise HTTPException(404, f"没有这份文档：{req.source}")

    def gen():
        t0 = time.time()
        try:
            for kind, data in agent.run(req.question, req.employee_no, INDEX["chunks"], INDEX["vectors"], req.source, req.prefetch):
                if kind == "citations":
                    data = [_citation(h).model_dump() for h in data]
                yield _sse(kind, data)
            yield _sse("done", {"retrieve": 0, "generate": round(time.time() - t0, 2), "total": round(time.time() - t0, 2)})
        except Exception as e:
            yield _sse("error", str(e))

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
