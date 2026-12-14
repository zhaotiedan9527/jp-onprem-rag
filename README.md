# jp-onprem-rag

面向日本企业、可本地部署的日语文档问答系统（vLLM + Qwen3 + bge-m3）。作品集项目，按 6 周计划逐步搭建。

## 目录
- `deploy/gpu/start_vllm.sh`：GPU Pod 上一键启动 LLM（:8000）+ Embedding（:8001）
- `rag/`：自写 RAG 管线（解析 → 按条切分 → 向量化 → 检索 → 生成）
- `eval/`：评测集与评测脚本
- `docs/notes/`：学习记录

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
