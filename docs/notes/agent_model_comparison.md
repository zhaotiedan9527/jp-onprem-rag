# Agent 模型对比实验：4B vs 32B × 预取 开 / 关

日期：2026-12-15 · 项目：社内規程 QA（さくらテック、虚构人事数据）

## 1. 要回答的问题

人事 Agent 需要查询员工本人的年休数据（PostgreSQL）和就業規則，才能正确回答。
12-14 发现 4B 小模型**不调用工具就编数字**，于是加了「确定性预取」：服务器先把数据查好，再交给模型。

> **大模型够强的话，还需要服务器替它预取吗？能不能交给模型自己规划工具调用？**

## 2. 实验设置

| 项目 | 内容 |
| --- | --- |
| 小模型 | Qwen3-4B-Instruct-2507（Q4_K_M），Mac 上的 Ollama |
| 大模型 | Qwen3-32B-AWQ，RunPod RTX A6000 上的 vLLM 0.35.0（`--enable-auto-tool-choice --tool-call-parser hermes`） |
| Embedding | bge-m3（与 LLM 同一环境） |
| 数据库 | PostgreSQL 17（Docker，只读账号），基准日固定为 `DEMO_TODAY=2026-12-14` |
| 工具 | `search_rules` / `get_my_profile` / `get_my_leave_balance` / `get_my_leave_history`（都没有员工 ID 参数，查谁由登录用户决定） |
| 开关 | `AGENT_PREFETCH=1`（默认）：服务器先执行 4 个工具，把结果放进对话<br>`AGENT_PREFETCH=0`：不预取，模型自己决定调用什么 |
| 其他条件 | 提示词、温度 0.1、回答语言判断都相同；只改变「模型」和「预取开关」 |

## 3. 测试题（中日混合，都有标准答案）

| # | 员工 | 问题 | 标准答案 | 需要的数据 |
| --- | --- | --- | --- | --- |
| 1 | 佐藤（正社員，勤続 3 年 8 か月） | 次に年休が付与されるのはいつで、何日もらえますか？ | 2027-10-01，16 日 | 余额（下次发放） |
| 2 | 佐藤 | 我还剩几天年假？ | 22.5 日 | 余额 |
| 3 | 伊藤（入社 3 か月） | 我现在还有几天年假？ | 0 日，2027-03-01 发 10 日 | 余额 |
| 4 | 伊藤 | 今年はあと何日年休を取らないといけませんか？ | 没有年休，不适用年 5 日义务 | 资料 + 余额 |
| 5 | 田中（パート，週 3 日） | 我今年休了几天年假？ | 3 次，合计 2.36 日（含时间单位 2 小时） | 取得履历 |
| 6 | 鈴木（勤続 7 年以上） | 私の年休はあと何日ありますか？ | 31 日 | 余额 |

## 4. 结果

| | 预取 开 | 预取 关（模型自己决定） |
| --- | --- | --- |
| **4B** | ✅ 正确（12-14，佐藤・伊藤・田中 3 题） | ❌ **全部错误**：7 次提问，工具调用 **0 次** |
| **32B** | ✅ **6/6**，生成 8～11 秒，每题固定查 4 项 | ✅ **6/6**，每题只查需要的 1～2 项 |

### 4B + 预取关：不查就编

服务器日志里 7 次 `POST /chat/stream`，没有一行 `[agent]`（= 一次工具都没调用）。

- 伊藤（应为 0 日）、鈴木（应为 31 日）都答「**10 日**」
- 田中「今年休了几天」答「5 天」（应为 2.36 天）
- 还编出了不存在的规则：「第23条第2項に基づき、年間20日を取得義務」

![4B 预取关](../images/cmp_4b_noprefetch.png)

### 32B + 预取开：全对，回答更丰富

会主动补充前提（「出勤率 8 割以上」）、把鈴木的 31 日拆成两笔发放说明，语言全部跟随提问。

![32B 预取开](../images/cmp_32b_prefetch_a.png)

### 32B + 预取关：自己规划工具调用，全对

服务器日志（`step0` = 模型第 1 轮自己发起的调用）：

```
[agent] E1001 step0 get_my_leave_balance({})          ← 题 1
[agent] E1001 step0 get_my_leave_balance({})          ← 题 2
[agent] E1005 step0 get_my_leave_balance({})          ← 题 3
[agent] E1005 step0 get_my_profile({})                ← 题 4：先查入职日
[agent] E1005 step1 get_my_leave_balance({})          ←       再查余额（两步）
[agent] E1004 step0 get_my_leave_history({'year': 2026})  ← 题 5：自己选了履历，自己填了年份
[agent] E1002 step0 get_my_leave_balance({})          ← 题 6
```

| ① ～ ④ | ⑤ ⑥ |
| --- | --- |
| ![32B 预取关 a](../images/cmp_32b_noprefetch_a.png) | ![32B 预取关 b](../images/cmp_32b_noprefetch_b.png) |

## 5. 分析

1. **工具调用能力取决于模型规模。** 同样的工具说明和提示词，4B 一次都不调用，32B 每次都调用；还能分两步调用、自己填参数。
2. **预取对小模型是必需的，对大模型是可选的。** 32B 关掉预取也全对，查询次数从每题固定 4 次降到平均 1.2 次（7 次 / 6 题）。
3. **「没查却引用」的风险。** 32B 预取关时没有调用 `search_rules`，却写了「第23条第1項」。内容正确，但依据来自模型自身的知识，不是检索到的条文，网页上也没有「根拠」标签。要求「回答必须有文档依据」的场景，规则检索应由代码强制执行。
4. **回答质量**：32B 会主动补充条件和明细；4B 即使数据正确，也会出现「3 回」说成「3 日」之类的小错（已用代码算好合计来解决）。

## 6. 结论与设计方针

| 部署环境 | 推荐模式 | 理由 |
| --- | --- | --- |
| 小模型（成本低，CPU / 小 GPU） | **预取 + 代码计算** | 模型不可靠的「要不要查、怎么算」交给代码，模型只负责组织语言 |
| 大模型（GPU 服务器） | **模型自己规划工具调用** + 规则检索强制执行 | 更灵活、查询更少；合规要求（有依据）由代码保证 |

同一套代码用一个环境变量 `AGENT_PREFETCH` 切换，按成本和精度要求来选。

## 7. 复现步骤

```bash
docker compose up -d                                   # 人事数据库
# 4B：
cp .env.ollama .env && uv run python -m rag.ingest data/raw/*.pdf
AGENT_PREFETCH=0 uv run uvicorn api.main:app --port 8080   # 去掉 AGENT_PREFETCH=0 即为预取开
# 32B（Pod 上先运行 deploy/gpu/start_vllm.sh）：
cp .env.gpu .env && uv run python -m rag.ingest data/raw/*.pdf
AGENT_PREFETCH=0 uv run uvicorn api.main:app --port 8080
cd web && npm run dev                                  # http://localhost:3000，右上角「ログイン」切换员工
```

## 8. 附：部署中遇到的问题

- 旧 Pod 所在机器出现硬件故障（"hardware-related critical error"），Start 后一直卡在 Starting → 新建 Pod，挂载同一个 Global volume `jp-rag`（`/models`），模型无需重新下载，脚本约 10 分钟就绪
- `.env.gpu` / `.env.ollama` 是加数据库之前创建的，缺少 `DATABASE_URL` / `DEMO_TODAY` → 补上后两边结果可对比
