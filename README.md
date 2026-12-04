# jp-onprem-rag

面向日本企业、可本地部署的日语文档问答系统（vLLM + Qwen3 + bge-m3）。作品集项目，按 6 周计划逐步搭建。

## 第 1 周：跑通推理

1. GPU Pod 上：`export VLLM_API_KEY=...; bash deploy/gpu/start_vllm.sh`
2. 本地：`cp .env.example .env`（填好地址和 Key），然后 `uv run scripts/smoke_test.py`
