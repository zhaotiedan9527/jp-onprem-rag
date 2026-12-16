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

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from api.auth import JWT_EPHEMERAL, User, current_user, login, require_admin
from eval import jobs
from rag import agent, appdb, config, hr, rerank, store
from rag.ask import answer, chat_stream, messages_for, retrieve

INDEX: dict = {}  # 启动时把索引读进内存，之后每次请求直接用，不用重复读文件


@asynccontextmanager
async def lifespan(app: FastAPI):
    INDEX["chunks"], INDEX["vectors"] = store.load()
    if JWT_EPHEMERAL:
        print("[api] JWT_SECRET 未设置：使用临时密钥（API 重启后需要重新登录）。在 .env 里设置后就不会这样")
    print(f"[api] 索引已加载：{len(INDEX['chunks'])} 块，LLM={config.current()['model']}")
    try:
        if (m := appdb.get_setting("llm")) and m.get("backend"):  # 网页上保存的模型设置
            config.set_backend(m["backend"], m.get("pod_id", ""))
        print(f"[api] 回答モデル：{config.current()['backend']} {config.current()['model']}")
        if n := appdb.fail_stale_runs():
            print(f"[api] 上次没跑完的评测 {n} 件 → 标记为 failed")
    except Exception as e:  # 没建 app 表也能启动，只是历史记录和评测不可用
        print(f"[api] 应用数据库（历史记录/评测）不可用：{e}")
    yield


app = FastAPI(title="jp-onprem-rag API", version="0.1.0",
              description="社内規程 QA（オンプレ RAG）：bge-m3 检索 + 可选 reranker + Qwen3 生成", lifespan=lifespan)

# 允许网页前端（另一个端口，例如 localhost:3000）从浏览器直接调用这个 API
# 开发时前端端口可能是 3000、3001…，也可能用 127.0.0.1 打开，所以本机的任意端口都放行
app.add_middleware(CORSMiddleware,
                   allow_origins=[o for o in os.getenv("CORS_ORIGINS", "").split(",") if o],
                   # 本机 + 局域网（192.168.x.x / 10.x.x.x / 172.16–31.x.x / xxx.local），方便用手机测试
                   allow_origin_regex=r"http://(localhost|127\.0\.0\.1|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+"
                                      r"|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+|[a-z0-9-]+\.local)(:\d+)?",
                   allow_methods=["*"], allow_headers=["*"], expose_headers=["X-Auth-Reason"])


# ---------- 请求 / 响应的数据格式（Pydantic 会自动校验，并显示在 /docs 里） ----------
class AskRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000, examples=["年次有給休暇は何日もらえますか？"])
    source: str | None = Field(None, description="只在这份文档里检索（不填 = 所有文档）",
                               examples=["モデル就業規則.pdf"])
    k: int = Field(config.TOP_K, ge=1, le=10, description="交给大模型的条文块数")
    rerank: int = Field(0, ge=0, le=50, description="先检索 N 块再用 reranker 选出 k 块；0 = 不用")
    act_as: str | None = Field(None, description="admin 用：以哪个员工的身份（只影响历史记录归属）")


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
@app.get("/health", summary="健康检查（不需要登录）")
def health():
    m = config.current()
    return {"status": "ok", "chunks": len(INDEX.get("chunks", [])), "llm": m["model"], "llm_label": m["label"], "backend": m["backend"],
            "reranker": rerank.available(), "prefetch": agent.default_prefetch(), "history": appdb.available()}


# ---------------- 登录 ----------------
class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=200)


@app.post("/auth/login", summary="登录：用户名 + 密码 → token")
def auth_login(req: LoginRequest):
    try:
        token, u = login(req.username, req.password)
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(503, f"アカウント用データベースに接続できません（db/init/04_auth.sql を実行しましたか？）：{e}")
    return {"token": token, "user": u}


@app.get("/auth/me", summary="现在登录的是谁")
def auth_me(u: User = Depends(current_user)):
    return u


def _history_key(u: User, act_as: str | None) -> str:
    """历史记录归属：普通用户 = 自己的员工号；admin = 切换到的测试员工，没切换就是 admin 自己"""
    if u.role == "admin":
        return act_as or u.username
    return u.employee_no or u.username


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
def ask(req: AskRequest, u: User = Depends(current_user)):
    _check(req)
    t0 = time.time()
    res = answer(req.question, INDEX["chunks"], INDEX["vectors"], k=req.k, source=req.source, rerank_n=req.rerank)
    return AskResponse(
        answer=res["answer"],
        citations=[_citation(h) for h in res["hits"]],
        seconds={"retrieve": round(res["t_retrieve"], 2), "generate": round(res["t_generate"], 2),
                 "total": round(time.time() - t0, 2)},
    )


def _save_history(user_no, mode, question, answer_text, cites, tools, settings, timing) -> dict | None:
    """回答结束后保存到历史记录。数据库没准备好也不影响问答本身"""
    if not answer_text:
        return None
    try:
        settings = {**settings, "model": config.current()["model"]}
        return appdb.save_chat(user_no, mode, question, answer_text, cites, tools, settings, timing["total"])
    except Exception as e:
        print(f"[api] 历史记录保存失败：{e}")
        return None


def _sse(event: str, data) -> str:
    """Server-Sent Events 的格式：每条消息是「event: 名字」+「data: 内容」+ 空行"""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@app.post("/ask/stream", summary="提问（流式）：先返回出处，再一段一段返回回答（SSE）")
def ask_stream(req: AskRequest, u: User = Depends(current_user)):
    """返回 text/event-stream，事件顺序：
    citations（引用的条文）→ token × N（回答的一小段）→ done（耗时）。出错时发 error。"""
    _check(req)

    def gen():
        t0 = time.time()
        try:
            hits = retrieve(req.question, INDEX["chunks"], INDEX["vectors"], req.k, req.source, req.rerank)
            t1 = time.time()
            cites = [_citation(h).model_dump() for h in hits]
            yield _sse("citations", cites)
            text = ""
            for kind, t in chat_stream(messages_for(req.question, hits)):
                text = text + t if kind == "token" else t if kind == "reset" else text
                yield _sse(kind, t)
            timing = {"retrieve": round(t1 - t0, 2), "generate": round(time.time() - t1, 2), "total": round(time.time() - t0, 2)}
            yield _sse("done", timing)
            if saved := _save_history(_history_key(u, req.act_as), "ask", req.question, text, cites, [],
                                      {"source": req.source, "k": req.k, "rerank": req.rerank}, timing):
                yield _sse("saved", saved)
        except Exception as e:  # 流已经开始后不能再改 HTTP 状态码，只能用事件告诉前端
            yield _sse("error", str(e))

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------- Agent：规则 + 人事数据库 ----------------
class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=1000, examples=["私の年休はあと何日残っていますか？"])
    employee_no: str | None = Field(None, description="admin 用：以哪个员工的身份测试。普通用户填了也无效（由登录账号决定）",
                                    examples=["E1001"])
    source: str | None = Field("モデル就業規則.pdf", description="查规则时用哪份文档")
    prefetch: Literal["all", "rules", "none", "auto"] | None = Field(
        None, description="预取模式：all=本人数据+条文都先查好（小模型）/ rules=只强制检索条文（大模型推荐）/ none=全交给模型。不填=服务器默认（AGENT_PREFETCH）")


@app.get("/users", summary="admin 用：可以切换的测试员工（虚构）")
def users(_: User = Depends(require_admin)):
    try:
        return hr.list_employees()
    except Exception as e:
        raise HTTPException(503, f"人事データベースに接続できません：{e}")


@app.post("/chat/stream", summary="Agent（流式）：模型自己决定查规则还是查本人数据，再回答")
def chat_stream_api(req: ChatRequest, u: User = Depends(current_user)):
    """事件：tool（调用了哪个工具）/ token / reset / citations / done / error
    查谁的数据由服务器决定：普通用户 = 账号绑定的员工；admin = 请求里指定的测试员工"""
    emp = req.employee_no if u.role == "admin" else u.employee_no
    if not emp:
        raise HTTPException(400, "社員に紐づいていないアカウントです" if u.role != "admin" else "テストする社員を選んでください")
    prefetch = req.prefetch if u.role == "admin" else None  # 预取模式只有 admin 能改
    if req.source and req.source not in {c["source"] for c in INDEX["chunks"]}:
        raise HTTPException(404, f"没有这份文档：{req.source}")

    def gen():
        t0 = time.time()
        text, cites, tools = "", [], []
        try:
            for kind, data in agent.run(req.question, emp, INDEX["chunks"], INDEX["vectors"], req.source, prefetch):
                if kind == "citations":
                    data = cites = [_citation(h).model_dump() for h in data]
                elif kind == "tool":
                    tools.append(data)
                elif kind == "token":
                    text += data
                elif kind == "reset":
                    text = data
                yield _sse(kind, data)
            timing = {"retrieve": 0, "generate": round(time.time() - t0, 2), "total": round(time.time() - t0, 2)}
            yield _sse("done", timing)
            if saved := _save_history(emp, "agent", req.question, text, cites, tools,
                                      {"source": req.source, "prefetch": prefetch or agent.default_prefetch()}, timing):
                yield _sse("saved", saved)
        except Exception as e:
            yield _sse("error", str(e))

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ---------------- 聊天历史（app.chat_history） ----------------
# 是谁的历史由登录信息决定；admin 可以用 as=E1001 查看切换到的测试员工的历史。
def _app_db(f, *a):
    try:
        return f(*a)
    except Exception as e:
        raise HTTPException(503, f"アプリ用データベースに接続できません（db/init/03_app.sql を実行しましたか？）：{e}")


@app.get("/history", summary="历史记录一览（新的在前），q=关键词搜索")
def history_list(q: str | None = Query(None, max_length=200), limit: int = Query(100, le=500),
                 as_: str | None = Query(None, alias="as"), u: User = Depends(current_user)):
    return _app_db(appdb.list_chats, _history_key(u, as_), q or None, limit)


@app.get("/history/{chat_id}", summary="一条历史记录的详细（回答、引用、工具）")
def history_get(chat_id: int, as_: str | None = Query(None, alias="as"), u: User = Depends(current_user)):
    r = _app_db(appdb.get_chat, _history_key(u, as_), chat_id)
    if not r:
        raise HTTPException(404, "履歴が見つかりません")
    return r


@app.delete("/history/{chat_id}", summary="删除一条历史记录")
def history_delete(chat_id: int, as_: str | None = Query(None, alias="as"), u: User = Depends(current_user)):
    if not _app_db(appdb.delete_chat, _history_key(u, as_), chat_id):
        raise HTTPException(404, "履歴が見つかりません")
    return {"deleted": chat_id}


@app.delete("/history", summary="清空这个用户的全部历史记录")
def history_clear(as_: str | None = Query(None, alias="as"), u: User = Depends(current_user)):
    return {"deleted": _app_db(appdb.clear_chats, _history_key(u, as_))}


# ---------------- 一键评测（后台任务，eval/jobs.py） ----------------
class EvalRequest(BaseModel):
    dataset: str = Field(..., examples=["golden_agent.jsonl"], description="GET /eval/datasets 里的文件名")
    limit: int | None = Field(None, ge=1, description="只跑前 N 题（不填 = 全部）")
    judge: bool = Field(True, description="是否用 LLM 裁判打分")
    prefetch: Literal["all", "rules", "none", "auto", "matrix"] = Field("all", description="Agent 评测的预取模式；auto = 按问题路由；matrix = 四种都跑")
    k: int = Field(config.TOP_K, ge=1, le=10, description="Top-K：RAG 评测检索几块；Agent 评测时是 search_rules 取几块")
    rerank: int = Field(0, ge=0, le=50, description="RAG 评测：先检索 N 块再 rerank；0 = 不用")
    retrieval: Literal["vector", "bm25", "hybrid"] | None = Field(None, description="检索方式（不填 = .env 的 RETRIEVAL）")
    translate: bool = Field(False, description="中文/英文提问先翻成日语再检索")


@app.get("/eval/datasets", summary="可用的评测集")
def eval_datasets(_: User = Depends(require_admin)):
    return jobs.datasets()


@app.post("/eval/runs", summary="开始一次评测（后台运行，马上返回 id）")
def eval_start(req: EvalRequest, _: User = Depends(require_admin)):
    ds = {d["name"]: d for d in jobs.datasets()}.get(req.dataset)
    if not ds:
        raise HTTPException(404, f"评测集不存在：{req.dataset}")
    if req.rerank and not rerank.available():
        raise HTTPException(400, "没有配置 reranker（.env 里的 RERANK_BASE_URL）")
    try:
        run_id = jobs.start(ds["kind"], req.dataset, INDEX["chunks"], INDEX["vectors"], limit=req.limit, judge=req.judge,
                            prefetch=req.prefetch if req.prefetch else "all", k=req.k, rerank=req.rerank,
                            retrieval=req.retrieval, translate=req.translate)
    except RuntimeError as e:
        raise HTTPException(409, str(e))
    except Exception as e:
        raise HTTPException(503, f"評価を開始できません：{e}")
    return {"id": run_id}


@app.get("/eval/runs", summary="评测记录一览（新的在前）")
def eval_runs(limit: int = Query(50, le=200), _: User = Depends(require_admin)):
    return _app_db(appdb.list_runs, limit)


@app.get("/eval/runs/{run_id}", summary="一次评测的详细（汇总表 + 每题结果）")
def eval_run(run_id: int, _: User = Depends(require_admin)):
    r = _app_db(appdb.get_run, run_id)
    if not r:
        raise HTTPException(404, "評価が見つかりません")
    r["results"] = appdb.run_results(run_id)
    return r


@app.get("/eval/runs/{run_id}/log", summary="运行日志（offset 之后的新行）+ 进度。网页每秒来取一次")
def eval_log(run_id: int, offset: int = Query(0, ge=0), _: User = Depends(require_admin)):
    r = _app_db(appdb.get_run, run_id)
    if not r:
        raise HTTPException(404, "評価が見つかりません")
    lines = jobs.read_log(run_id, offset)
    return {"lines": lines, "next_offset": offset + len(lines), "status": r["status"],
            "done_count": r["done_count"], "total": r["total"]}


@app.post("/eval/runs/{run_id}/cancel", summary="中止正在运行的评测（当前这题跑完后停止）")
def eval_cancel(run_id: int, _: User = Depends(require_admin)):
    if not jobs.cancel(run_id):
        raise HTTPException(409, "この評価は実行中ではありません")
    return {"cancelling": run_id}


@app.delete("/eval/runs/{run_id}", summary="删除评测记录（连同每题结果和日志文件）")
def eval_delete(run_id: int, _: User = Depends(require_admin)):
    if jobs.current_run_id() == run_id:
        raise HTTPException(409, "実行中の評価は削除できません。先に中止してください。")
    if not _app_db(appdb.delete_run, run_id):
        raise HTTPException(404, "評価が見つかりません")
    for ext in ("log", "jsonl"):
        (jobs.RUNS_DIR / f"{run_id}.{ext}").unlink(missing_ok=True)
    return {"deleted": run_id}


@app.get("/eval/runs/{run_id}/download", summary="下载：md=汇总表 / jsonl=每题明细 / log=运行日志")
def eval_download(run_id: int, fmt: Literal["md", "jsonl", "log"] = "md", _: User = Depends(require_admin)):
    r = _app_db(appdb.get_run, run_id)
    if not r:
        raise HTTPException(404, "評価が見つかりません")
    if fmt == "md":
        body = r["summary_md"] or "（まだ集計されていません）"
    elif fmt == "jsonl":
        body = "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in appdb.run_results(run_id))
    else:
        body = "\n".join(jobs.read_log(run_id)) + "\n"
    name = f"eval_{run_id}_{r['kind']}.{fmt}"
    media = {"md": "text/markdown", "jsonl": "application/x-ndjson", "log": "text/plain"}[fmt]
    return PlainTextResponse(body, media_type=f"{media}; charset=utf-8",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------- admin：回答模型的切换（Ollama ⇄ RunPod） ----------------
class ModelSetting(BaseModel):
    backend: Literal["ollama", "pod"]
    pod_id: str = Field("", max_length=32, description="RunPod 的 Pod ID（控制台里 Pod 名字下面那串，如 hjd2kzkkrxzy2g）")


def _model_view() -> dict:
    m = config.current()
    return {"backend": m["backend"], "pod_id": m["pod_id"], "model": m["model"], "label": m["label"], "base_url": m["base_url"],
            "reranker": rerank.available(), "ollama_model": config.OLLAMA_MODEL, "pod_model": config.POD_LLM_MODEL,
            "ollama_label": config.model_label(config.OLLAMA_MODEL, "ollama"),
            "pod_label": config.model_label(config.POD_LLM_MODEL, "pod"),
            "api_key_set": config.API_KEY not in ("", "ollama"),  # 只告诉有没有设置，不返回 Key 本身
            "embedding": config.EMB_BASE_URL}


@app.get("/admin/model", summary="现在的回答模型设置")
def admin_model(_: User = Depends(require_admin)):
    return _model_view()


@app.put("/admin/model", summary="切换回答模型（保存到数据库，API 重启后也保持）")
def admin_model_set(req: ModelSetting, u: User = Depends(require_admin)):
    pod_id = req.pod_id.strip().lower()
    try:
        config.set_backend(req.backend, pod_id)
    except ValueError as e:
        raise HTTPException(400, str(e))
    try:
        appdb.set_setting("llm", {"backend": req.backend, "pod_id": pod_id or config.current()["pod_id"]}, u.username)
    except Exception as e:
        print(f"[api] 模型设置保存失败（只在本次运行中有效）：{e}")
    print(f"[api] {u.username} が回答モデルを切り替え：{config.current()['backend']} {config.current()['model']}")
    return _model_view()


@app.post("/admin/model/test", summary="连接测试：请求模型服务的 /models")
def admin_model_test(req: ModelSetting, _: User = Depends(require_admin)):
    import urllib.request

    pod_id = req.pod_id.strip().lower()
    if req.backend == "pod":
        if not config.valid_pod_id(pod_id):
            raise HTTPException(400, "Pod ID の形式が正しくありません（英小文字と数字 8〜32 文字）")
        url = config.pod_urls(pod_id)[0]
    else:
        url = config.OLLAMA_BASE_URL
    t0 = time.time()
    try:
        r = urllib.request.Request(f"{url}/models", headers={"Authorization": f"Bearer {config.API_KEY}",
                                                             "User-Agent": "jp-onprem-rag/0.1"})  # RunPod 的 Cloudflare 会拦默认 UA
        with urllib.request.urlopen(r, timeout=10) as resp:
            models = [m["id"] for m in json.load(resp).get("data", [])]
        return {"ok": True, "url": url, "models": models, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {"ok": False, "url": url, "error": f"{type(e).__name__}: {e}"[:300], "ms": int((time.time() - t0) * 1000)}
