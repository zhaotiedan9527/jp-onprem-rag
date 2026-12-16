# jp-onprem-rag

面向日本企业、可本地部署的日语文档问答系统（vLLM + Qwen3 + bge-m3）。作品集项目，按 6 周计划逐步搭建。

员工在网页上用日语或中文提问，系统从就業規則里找依据回答；登录后还能查询本人的年休余额等人事数据（AI Agent + PostgreSQL）。

![Agent 回答示例](docs/images/agent_after_fix_ja.png)

## 成果一览

| 阶段 | 内容 | 效果 | 记录 |
| --- | --- | --- | --- |
| Day 1–2 | Dify 基线 → 自写 RAG（按「第X条」切分、表格整体保留） | 6 题正答率 67% → 100% | [day1.md](docs/notes/day1.md) |
| 第 3 周 | 53 题评测集 + LLM 自动打分；换上 RunPod GPU 上的 Qwen3-32B | 92% → 93%（裁判也更可靠） | [week3_eval.md](docs/notes/week3_eval.md) |
| 第 3 周 | 真实日语文档 モデル就業規則（94 页）50 题；按文档过滤、按「項」切分、reranker | 78% → 93% → 94% / 95%（rerank） | [week3_ja_eval.md](docs/notes/week3_ja_eval.md) |
| 第 4 周 | FastAPI + Web 界面 + PostgreSQL 人事库 + Tool Calling Agent | 4B 小模型也能正确回答本人年休问题；32B 不预取也能自己规划工具调用（6/6） | [week4_api_web_agent.md](docs/notes/week4_api_web_agent.md)、[模型对比](docs/notes/agent_model_comparison.md) |

| Web 界面（RAG 问答 + 根拠条文） | 只读账号防止 AI 改数据 |
| --- | --- |
| ![web](docs/images/web_chat_mac.png) | ![readonly](docs/images/db_readonly_denied.png) |

**调优记录（9 项，每项的工具、调整和效果）**：[docs/notes/tuning_log.md](docs/notes/tuning_log.md)

GPU 部署流程和截图：[docs/runbook_gpu.md](docs/runbook_gpu.md)

## 架构

```
浏览器（Next.js）──SSE──▶ FastAPI ─┬─ RAG：bge-m3 检索（按文档过滤）→ bge-reranker（可选）→ Qwen3 生成
                                   └─ Agent：服务器预取本人数据 + 条文 → Qwen3 组织回答
                                                 │
                                                 ▼
                                   PostgreSQL 17（Docker，只读账号）

模型服务：Mac 上用 Ollama（qwen3:4b + bge-m3）开发 ／ RunPod RTX A6000 上用 vLLM（Qwen3-32B-AWQ + bge-m3 + bge-reranker-v2-m3）
```

## 一条命令启动（Docker）

需要：Docker Desktop，以及大模型服务（Mac 上的 Ollama，或 RunPod 上的 vLLM，地址写在 `.env`）。

```bash
cp .env.example .env                       # 默认连接 Mac 上的 Ollama（容器里会自动换成 host.docker.internal）
docker compose up -d --build               # 数据库 + API + Web 一起启动（第一次构建约 3〜5 分钟）
docker compose run --rm api sh -c "python -m rag.ingest data/raw/*.pdf"   # 第一次：建索引（PDF 放在 data/raw/）
docker compose restart api
open http://localhost:3000                 # 右上角「ログイン」选员工 → 提问
```

| 服务 | 地址 | 内容 |
| --- | --- | --- |
| web | http://localhost:3000 | Next.js 聊天界面 |
| api | http://localhost:8080/docs | FastAPI（Swagger） |
| db | localhost:5433 | PostgreSQL 17（人事数据，AI 用只读账号） |

- 大模型换成 32B：`.env` 改成 RunPod 的地址（见 `.env.example` 的 B 段）→ 重建索引 → `docker compose restart api`
- Agent 预取模式：网页右上角「事前取得」切换（全部 / 条文のみ / なし，登录后可用）；服务器默认值用 `AGENT_PREFETCH` 设置（`all` / `rules` / `none` / `auto`，`auto` = 按问题路由，见 [模型对比](docs/notes/agent_model_comparison.md)）
- 停止：`docker compose stop`　数据库恢复初始数据：`docker compose down -v`

## 目录
- `deploy/gpu/start_vllm.sh`：GPU Pod 上一键启动 LLM（:8000）+ Embedding（:8001）+ Reranker
- `rag/`：自写 RAG 管线（解析 → 按条切分 → 向量化 → 检索 → 生成），`hr.py` 人事数据，`agent.py` Agent
- `api/`：FastAPI 接口
- `web/`：Next.js 前端
- `db/init/`：PostgreSQL 建表和虚构员工数据
- `Dockerfile`、`web/Dockerfile`、`docker-compose.yml`：容器化（db + api + web）
- `eval/`：评测集与评测脚本
- `docs/notes/`：学习记录，`docs/images/`：截图

## 本地运行（Mac + Ollama）
```
cp .env.example .env
uv sync
uv run python -m rag.parse data/raw/樱花商事_员工手册.pdf     # 看切分结果
uv run python -m rag.ingest data/raw/樱花商事_员工手册.pdf    # 建索引
uv run python -m rag.ask "入职 3 年半有几天年假？"               # 提问
uv run python -m eval.run_eval                                  # 跑评测（53 题 + LLM 自动打分）
uv run python -m eval.run_eval --limit 5                        # 先试 5 题
uv run python -m eval.run_eval --type table                     # 只跑一类：lookup/table/multi/none/ja
uv run python -m rag.ingest data/raw/*.pdf                      # 中文手册 + 日语モデル就業規則 一起建索引
uv run python -m eval.run_eval eval/golden_ja.jsonl             # 日语评测（50 题，多了 blank/comment/zh 三类）
uv run python -m eval.run_agent_eval --prefetch matrix          # Agent 评测（23 题 × 预取 all/rules/none：工具、依据性、语言、正答率）
```
换成 GPU 上的 vLLM 时，只需修改 `.env` 中的地址和模型名。

## API（FastAPI）

```bash
uv run uvicorn api.main:app --reload --port 8080   # 启动
open http://localhost:8080/docs                     # 自动生成的接口文档，可直接试
curl -s localhost:8080/ask -H 'Content-Type: application/json' \
  -d '{"question":"産後何週間は働けませんか？","source":"モデル就業規則.pdf"}'
```

| 接口 | 作用 |
| --- | --- |
| `GET /health` | 健康检查（索引块数、模型名、reranker 是否可用） |
| `GET /sources` | 可检索的文档列表 |
| `POST /ask` | `{question, source?, k?, rerank?}` → `{answer, citations[], seconds}` |

## 人事数据库 + Agent（工具调用）

```bash
docker compose up -d db                     # PostgreSQL（自动建表 + 虚构员工数据，db/init/）
uv run uvicorn api.main:app --reload --port 8080
cd web && npm run dev                       # 右上角「ログイン」选一个员工 → 问「私の年休はあと何日？」
```

**用局域网里的手机 / 其他电脑访问**：两个服务都监听 `0.0.0.0`，再用 Mac 的 IP 打开（前端会自动把 API 地址换成同一个 IP 的 8080；后端 CORS 允许 192.168.x.x / 10.x / 172.16–31.x / xxx.local）。

```bash
uv run uvicorn api.main:app --reload --host 0.0.0.0 --port 8080
cd web && npm run dev -- -H 0.0.0.0
ipconfig getifaddr en0                      # Mac 的局域网 IP → 手机打开 http://<IP>:3000
```

- `rag/hr.py`：数据访问层（只读账号；查谁由登录用户决定，模型无法指定员工 ID）
- `rag/agent.py`：Tool Calling 循环。工具：`search_rules` / `get_my_profile` / `get_my_leave_balance` / `get_my_leave_history`。本人数据和相关条文由服务器先取好（小模型不可靠的环节交给代码，详见 [week4 笔记](docs/notes/week4_api_web_agent.md)）
- `POST /chat/stream`：Agent 的流式接口（事件 `tool` 显示调用了哪个工具）

## 聊天历史 + 网页一键评测

```bash
# 已经有数据库时（不清空数据），执行一次建表；新建的数据库会自动执行
docker compose exec db psql -U hr_admin -d hr -f /docker-entrypoint-initdb.d/03_app.sql
```

- **聊天历史**（チャット页左侧）：每次问答结束后由后端自动保存到 `app.chat_history`，按登录员工分开（未登录 = guest）。可以搜索、点开回看（回答 + 引用 + 工具调用）、删除一条或全部。切换登录用户时清空画面。
- **一键评测**（評価页）：选评测集（日语 RAG 50 题 / 中文 53 题 / Agent 23 题）、预取模式（可选 3 种对比）、Reranker、题数、是否打分 →「開始」。
  - 后台线程运行（`eval/jobs.py`），关掉页面也继续；同一时间只允许 1 个（Ollama / GPU 负载和计时准确）
  - 页面每秒取一次新日志和进度；可以中止（当前题跑完后停止，已完成的部分照常汇总）
  - 每题结果存 `app.eval_results`，汇总表存 `app.eval_runs`，日志存 `eval/results/runs/{id}.log`；可下载 `.md`（汇总）/ `.jsonl`（每题明细）/ `.log`（日志）
  - 「評価の記録」表：历次评测的模型、设置、正答率、依据性 / Recall，调优前后直接对比
- 命令行评测（`eval.run_eval` / `eval.run_agent_eval`）和网页用的是同一套函数（`eval_one` / `summarize`）。
- 数据库权限分开：`rag_reader` 只读人事数据（public），`app_rw` 只能读写 `app`（历史 / 评测），互相访问不到。

| 表 | 内容 |
| --- | --- |
| `app.chat_history` | 一问一答：user_no、mode（ask/agent）、question、answer、citations、tools、settings、seconds、created_at |
| `app.eval_runs` | 每次评测：kind、dataset、params、status、total / done_count、metrics、summary_md、error、时间 |
| `app.eval_results` | 每题：run_id（删评测时级联删除）、mode、qid、type、question、gold、answer、checks、score、reason、seconds |

接口：`GET/DELETE /history`、`GET/DELETE /history/{id}`、`GET /eval/datasets`、`POST/GET /eval/runs`、`GET /eval/runs/{id}`、`GET /eval/runs/{id}/log?offset=`、`POST /eval/runs/{id}/cancel`、`DELETE /eval/runs/{id}`、`GET /eval/runs/{id}/download?fmt=md|jsonl|log`（详见 http://localhost:8080/docs）。

## 界面多语言（中文 / 日本語 / English）

- 右下角齿轮按钮 → 「表示言語」切换。选择保存在浏览器（localStorage），刷新后保持；`<html lang>` 同步变化。
- 词典在 `web/lib/i18n.tsx`（`useI18n()` 返回 `t(key)`）；工具名、状态、错误信息也跟着切换。员工姓名、文档名、条文原文是数据，不翻译。
- 回答语言和界面语言无关，跟提问语言一致：后端 `agent.question_lang()` 判断日 / 中 / 英，并在生成前追加语言指示（小模型也能遵守）。Agent 评测集里有 2 道英文题检查这一点。

## 登录与权限 / 网页上切换模型

```bash
docker compose exec db psql -U hr_admin -d hr -f /docker-entrypoint-initdb.d/04_auth.sql   # 已有数据库时执行一次
docker compose exec db psql -U hr_admin -d hr -f /docker-entrypoint-initdb.d/05_session.sql   # 同一账号只能一处登录（已有数据库时执行一次）
uv run python -m api.users add admin --role admin    # 创建管理员（终端里输入密码，只保存哈希）
uv run python -m api.users demo                      # 5 个演示员工账号 sato / suzuki / takahashi / tanaka / ito（共用一个密码）
uv run python -m api.users list
```

| 角色 | 能做什么 |
| --- | --- |
| admin | 聊天 +「テスト社員」下拉切换员工测试、预取模式、Reranker、評価页、右下角设置里切换回答模型 |
| 一般用户 | 只能聊天；查的永远是自己账号绑定的员工（服务器根据 token 决定，前端改不了） |

- 登录：`POST /auth/login` → JWT（HS256，`JWT_SECRET`）；之后请求头 `Authorization: Bearer <token>`。密码用 scrypt 加盐哈希存在 `app.users`（不放人事表：Agent 用的只读账号看不到）。
- 权限在后端检查：`/eval/*`、`/users`、`/admin/*` 只有 admin；`/chat/stream` 的员工号对一般用户无效。
- 回答模型切换（admin）：右下角齿轮 → 「回答モデル」→ 本地 Ollama / RunPod（填 Pod ID）→ 接続テスト → 保存して切替。保存在 `app.settings`，API 重启后保持。API Key 只在 `.env`，不经过网页。切换的是回答 / 裁判 / Reranker，Embedding（索引）不变。
- 右侧「根拠条文」是可收起的抽屉，开关状态记在浏览器里。
