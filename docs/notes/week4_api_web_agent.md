# 第 4 周：API + Web 界面 + 人事数据库 + Agent（2026-12-14）

一天之内把"命令行里的 RAG"变成了"员工能在网页上用、还能查自己人事数据的 AI 助手"。

```
浏览器（Next.js）
   │  SSE 流式
   ▼
FastAPI（api/main.py）
   ├─ /ask/stream  ── RAG：检索就業規則（bge-m3 + 可选 reranker）→ Qwen3 生成
   └─ /chat/stream ── Agent：服务器先取本人数据 + 条文 → Qwen3 组织回答（需要时再调工具）
                         │
                         ▼
               PostgreSQL 17（Docker，只读账号 rag_reader）
```

## 1. FastAPI：把 RAG 变成服务

| 接口 | 作用 |
| --- | --- |
| `GET /health` | 索引块数、模型名、reranker 是否可用 |
| `GET /sources` | 可检索的文档列表 |
| `POST /ask` | 一次性返回 `{answer, citations[], seconds}` |
| `POST /ask/stream` | SSE 流式：`citations` → `token`… → `done` |
| `GET /users` | 演示用登录员工列表 |
| `POST /chat/stream` | Agent 流式：多了 `tool` 事件（调用了哪个工具） |

- Pydantic 做参数校验（错误的 source → 404，空问题 → 422）
- Swagger 自动生成文档：`http://localhost:8080/docs`，可以直接试

![Swagger /ask](../images/api_swagger_ask.png)

## 2. Web 界面（web/，Next.js 16 + React 19 + Tailwind 4）

- 回答逐字流式显示，每个回答下方显示「根拠」条文标签，点击后右侧面板滚动到对应条文
- 右上角选择对象文档、是否用 Reranker
- 日语输入法确认时按 Enter 不会误发送（IME 处理）

![Web 聊天界面](../images/web_chat_mac.png)

踩坑：要用 `http://localhost:3000` 打开。用局域网 IP（192.168.x.x）打开时，会被 CORS 和 Next.js 开发服务器的跨域保护拦住，文档下拉框会是空的。

## 3. 人事数据库（PostgreSQL 17 + Docker）

- 选型：面向日本求职，选 Python 生态里最常用、又自带向量扩展（pgvector）的 PostgreSQL
- `docker compose up -d db` 自动执行 `db/init/` 下的建表和初始数据脚本
- 3 张表：`employees`（员工）、`leave_grants`（年休发放）、`leave_usages`（年休取得：全日 / 半日 / 时间单位）
- 虚构公司「さくらテック」5 名员工，各自代表一种情况：

| 员工 | 情况 | 演示日 2026-12-14 时的余额 |
| --- | --- | --- |
| E1001 佐藤 | 正社員，有两笔未过期发放，年 5 日取得义务还差 1.5 日 | 22.5 日 |
| E1002 鈴木 | 老员工，满额 20 日 | 31 日 |
| E1003 高橋 | 2026 年入职，刚拿到第一笔 | 9 日 |
| E1004 田中 | パートタイム（周 3 日），比例发放，用过时间单位 | 11.64 日 |
| E1005 伊藤 | 入职未满 6 个月，还没有年休 | 0 日 |

**安全设计（最小权限）**：AI 用的账号 `rag_reader` 只有 SELECT 权限。即使模型被诱导去改数据，数据库也会拒绝：

| DBeaver 连接成功 | 用只读账号改数据 → 被拒绝 |
| --- | --- |
| ![connected](../images/db_dbeaver_connected.png) | ![denied](../images/db_readonly_denied.png) |

需要改数据时，另外建一个 `hr_admin` 连接。数据改乱了，用 `docker compose down -v && docker compose up -d` 恢复初始数据。

## 4. Agent（Tool Calling）

工具：`search_rules`（查就業規則）/ `get_my_profile` / `get_my_leave_balance` / `get_my_leave_history`。

- **工具没有"员工 ID"参数**：查谁的数据，由服务器根据登录用户决定，模型没法越权
- 年休余额按发放先后消化（FIFO），2 年时效、下次发放日和天数（第23条的表）、8 成出勤条件、年 5 日取得义务，全部在代码里计算（`rag/hr.py`）

### 4B 小模型的问题和解决（这一节是面试重点）

用 Mac 上的 Ollama `qwen3:4b-instruct` 测试，第一版几乎全错：

![修复前](../images/agent_before_fix.png)

余额 22.5 日是对的，但"下次发放"答成了「2027年12月31日、5日」（正确是 2027-10-01、16 日），而且根据里直接写了工具名。

| 现象 | 原因 | 对策 |
| --- | --- | --- |
| 不调用工具，直接编数字 | 小模型自己决定"要不要查"时不可靠；Ollama 会忽略 `tool_choice=required` | **确定性预取**：每次提问，服务器先查好本人资料、余额、今年的取得记录和相关条文，再交给模型 |
| 下次发放的天数算错 | 让模型查表推算 | 发放日和天数在代码里按第23条的表算好，直接返回 |
| 「取得 3 回」说成「3 日」 | 让模型自己数和加 | 工具直接返回「取得回数」「取得日数合計」 |
| 中文问却用日语答 | 小模型不遵守提示词里的语言规则 | 用代码判断语言（有汉字、没有假名 → 中文），在生成前的最后一条消息里再提醒一次 |
| 根据里写 `get_my_leave_balance` | 提示词没约束 | 规定写成「第23条」「人事データ：年休残日数」 |

修复后，3 名员工的回答全部正确，每个回答上方的 🔧 标签显示查了哪些数据：

![修复后（日语）](../images/agent_after_fix_ja.png)

中文提问，用中文回答（伊藤 0 日；田中 3 次，合计 2.36 日）：

![修复后（中文）](../images/agent_after_fix_zh.png)

问别人的信息会拒绝：

![拒绝](../images/agent_refuse_other_employee.png)

**结论**：用小模型做 Agent 时，查数据、算数字、判断语言这类必须准确的事交给代码，模型只负责理解问题和组织语言。这样即使用 4B，回答也可靠；换成 32B 后，可以把更多判断交还给模型。

## 用到的技术

FastAPI · Pydantic · SSE · CORS · Next.js / React / Tailwind · PostgreSQL · Docker Compose · SQL（参数化查询，防注入）· 只读账号（最小权限）· OpenAI 兼容 Tool Calling · DBeaver

## 下一步

- 在 Pod 上用 32B 跑同样的问题，对比 4B
- 生成环节的错误（Q30/Q36/Q44）：试"先引用原文、再回答"
- 整套系统用 docker compose 一键启动
