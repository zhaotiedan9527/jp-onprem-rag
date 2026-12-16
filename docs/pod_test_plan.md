# Pod 一次跑完的测试清单（32B）

目的：一次开 Pod，把所有需要 32B 的对比都跑完，回来再一起整理。预计 **约 1.5 小时**（A6000 按小时计费，跑完马上 Stop）。
开机、切换的步骤见 [runbook_gpu.md](runbook_gpu.md)。

## 0. 开 Pod 之前（Mac，免费，可以先做）

| # | 命令 | 看什么 |
|---|---|---|
| 0-1 | `uv run python -m eval.run_agent_eval --prefetch auto` → `cp eval/results/agent_latest.jsonl eval/results/all_v4_auto.jsonl` | 问题路由：Q17 是否答对（4B） |
| 0-2 | `uv run python -m eval.run_retrieval` → `cp eval/results/retrieval_latest_summary.md eval/results/retrieval_4b.md` | 向量 / BM25 / 混合 × 日语 / 中文 / 中文翻成日语（翻译用 4B） |

## 1. 开机 + 网页切换测试（约 20 分钟）

1. runbook ① 开机，跑 `start_vllm.sh`，等到 `[done]`
2. 网页（还在用 Ollama 的 .env 就行）：右下角齿轮 → RunPod → 填 Pod ID → 接続テスト → 保存して切替
3. 聊天页问一题（如「私の年休は何日残っていますか？」），确认标签显示 **qwen3 32B**；齿轮里 Reranker 可以勾选
4. 评测页：Agent · golden_agent · 事前取得「自動」· 検索方式「ハイブリッド」· 勾「翻訳して検索」→ 実行（23 题，网页一键评测的演示）

## 2. Mac 命令行切到 Pod（runbook ②，重建索引）

`cp .env.gpu .env` → `uv run python scripts/smoke_test.py` → `uv run python -m rag.ingest data/raw/*.pdf`

## 3. 32B 的测试（按顺序，每条跑完把结果 cp 一份）

| # | 命令 | 结果文件（cp 成） | 看什么 |
|---|---|---|---|
| 3-1 | `uv run python -m eval.rejudge eval/results/all_v4.jsonl` | 自动生成 `all_v4.judge_v2_qwen3-32B.jsonl` | 32B 裁判 |
| 3-2 | `uv run python -m eval.judge_agreement eval/labels/v4_reference_labels.csv eval/results/all_v4.jsonl eval/results/all_v4.judge_v2_qwen3-4B.jsonl eval/results/all_v4.judge_v2_qwen3-32B.jsonl` | `judge_agreement.md` | 3 个裁判和参考标注的一致率 |
| 3-3 | `uv run python -m eval.run_agent_eval --prefetch matrix` | `all_32b_matrix.jsonl` | 32B × 4 种预取（all / rules / none / auto），约 20 分钟 |
| 3-4 | `uv run python -m eval.run_retrieval` | `retrieval_32b.md` | 检索对比（翻译用 32B） |
| 3-5 | `uv run python -m eval.run_retrieval --rerank 15` | `retrieval_32b_rerank.md` | 加 Reranker |
| 3-6 | `uv run python -m eval.run_eval eval/golden_ja.jsonl --retrieval vector` | `rag_vector.jsonl` | RAG 50 题，向量（基准） |
| 3-7 | `uv run python -m eval.run_eval eval/golden_ja.jsonl --retrieval hybrid` | `rag_hybrid.jsonl` | RAG 50 题，混合 |
| 3-8 | `uv run python -m eval.run_eval eval/golden_ja.jsonl --retrieval hybrid --rerank 15` | `rag_hybrid_rerank.jsonl` | RAG 50 题，混合 + Reranker |
| 3-9 | `uv run python -m eval.run_agent_eval --prefetch auto --retrieval hybrid --translate` | `all_32b_auto_hybrid.jsonl` | Agent 最终配置（Q23 英文题能否检索到第 24 条） |

RAG 评测的结果文件是 `eval/results/latest.jsonl`，Agent 是 `agent_latest.jsonl`，检索是 `retrieval_latest_summary.md`。

## 4. 关机

1. RunPod → **Stop**
2. `cp .env.ollama .env` → `uv run python -m rag.ingest data/raw/*.pdf`（换回 Ollama 的向量，必须重建索引）
3. 把第 3 步的结果文件全部拖给 Claude
