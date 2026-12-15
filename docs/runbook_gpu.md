# GPU（RunPod）使用流程 · 每次照做

架构：Pod 只跑模型服务（Qwen3-32B :8000、bge-m3 :8001）；解析、索引、检索、评测都在 Mac 上跑，通过 https 调 Pod。

## ① 开机（RunPod 网页 + Jupyter，约 10 分钟）
1. RunPod → Pods → 选 Pod → **Start**
   - 弹出 "GPUs are no longer available" → 选 **Automatically migrate** → 会生成**新 Pod（新 ID）**，旧 Pod 之后 Terminate
2. Running 后 → Connect → **Jupyter Lab** → File → New → Terminal
3. 检查：`ls /models/hf && echo $VLLM_API_KEY | cut -c1-3`（有 hub 目录 + 3 个字符即可）
4. 把 Mac 上 `deploy/gpu/start_vllm.sh` 拖进 Jupyter 的 `/workspace`（容器盘每次 Stop 都清空，所以每次都要传）
5. `cd /workspace && bash start_vllm.sh` → 等到 `[ok] 向量接口…测试通过` 和 `[done]`

## ② Mac 切到 GPU（约 2 分钟）
1. `cd ~/study/jp-onprem-rag && git pull`
2. Pod ID 变了才需要：`sed -i '' 's/旧ID/新ID/g' .env.gpu`，再 `grep BASE_URL .env.gpu` 确认
3. `cp .env.gpu .env`
4. `uv run python scripts/smoke_test.py` → 看到「全部通过 ✅」

## ③ 干活
- 切分方式或文档变了 → 必须重建索引：`uv run python -m rag.ingest data/raw/*.pdf`
- 换了 Embedding 服务（Ollama ↔ Pod）→ 也必须重建索引
- 问一个问题：`uv run python -m rag.ask "質問"`
- 评测：`uv run python -m eval.run_eval eval/golden_ja.jsonl`（50 题约 5 分钟）

## ④ 关机（千万别忘）
1. RunPod → Pod → **Stop**（停了就不按 GPU 计费；/models 里的模型不丢）
2. Mac：`cp .env.ollama .env` 切回本地；之后要用本地模型先重建索引

## 常见问题
| 现象 | 原因 / 处理 |
| --- | --- |
| smoke_test 404 / Not Found | 地址里的 Pod ID 不对，或 start_vllm.sh 还没跑完 |
| 401 Unauthorized | Mac `.env.gpu` 里的 VLLM_API_KEY 和 Pod 环境变量不一致 |
| 向量接口 405 | bge-m3 还在启动，等一会儿 |
| Start 时没有 GPU | 选 migrate（见 ①-1） |

## 截图（首次创建 Pod 时的设置）

| 模板覆盖：官方 PyTorch 镜像，开放 8888（Jupyter）/ 8000 / 8001 | 存储：Global volume `jp-rag` 挂到 `/models`，存模型缓存 |
| --- | --- |
| ![template overrides](images/runpod_template_overrides.png) | ![storage](images/runpod_storage_volume.png) |

Pod 运行中（RTX A6000，约 $0.70/小时）：

![pod running](images/runpod_pod_running.png)

Stop 后再 Start 时 GPU 被别人租走的提示 → 选 Automatically migrate（见 ①-1）：

![gpu unavailable](images/runpod_gpu_unavailable.png)
