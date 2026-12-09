#!/usr/bin/env bash
# 在 RunPod GPU Pod 里一键启动：LLM（:8000）+ Embedding（:8001），都是 OpenAI 兼容接口。
# 用法：export VLLM_API_KEY=xxx; bash deploy/gpu/start_vllm.sh
set -euo pipefail

: "${VLLM_API_KEY:?请先设置环境变量 VLLM_API_KEY}"

LLM_MODEL="${LLM_MODEL:-Qwen/Qwen3-32B-AWQ}"
EMB_MODEL="${EMB_MODEL:-BAAI/bge-m3}"
MAX_MODEL_LEN="${MAX_MODEL_LEN:-16384}"
WS="${WORKSPACE:-/workspace}"          # venv、日志放这里（容器盘，读写快）
VENV="$WS/venv"
# 模型文件放持久硬盘：挂了 Global volume（/models）就存那里，停机不丢、下次不用重新下载
if [ -d /models ]; then MODEL_DIR=/models; else MODEL_DIR="$WS"; fi

export HF_HOME="${HF_HOME:-$MODEL_DIR/hf}"   # 模型缓存
export UV_CACHE_DIR="$WS/.uv-cache"
echo "[info] 模型缓存目录: $HF_HOME"
mkdir -p "$WS/logs"

# 1) 第一次运行时把 vLLM 装进 Volume 上的 venv，之后直接复用
if [ ! -x "$VENV/bin/vllm" ]; then
  echo "[setup] 安装 vLLM 到 $VENV（只有第一次需要，约 3–5 分钟）"
  command -v uv >/dev/null || pip install -q uv
  uv venv "$VENV" --python 3.12
  uv pip install --python "$VENV/bin/python" vllm
fi
# shellcheck disable=SC1091
source "$VENV/bin/activate"
echo "[info] vLLM 版本: $(python -c 'import vllm; print(vllm.__version__)')"

wait_ready () {  # 等接口可用
  local port=$1 name=$2
  echo "[wait] 等待 $name 启动（首次要下载模型，可能 10–20 分钟）..."
  until curl -sf -H "Authorization: Bearer $VLLM_API_KEY" "http://localhost:$port/v1/models" >/dev/null; do
    sleep 10
  done
  echo "[ok] $name 已就绪: http://localhost:$port"
}

# 2) LLM：Qwen3-32B AWQ 4bit，占 80% 显存（A6000/A40 不支持 FP8，所以用 AWQ）
nohup vllm serve "$LLM_MODEL" \
  --served-model-name qwen3 \
  --host 0.0.0.0 --port 8000 \
  --api-key "$VLLM_API_KEY" \
  --max-model-len "$MAX_MODEL_LEN" \
  --gpu-memory-utilization 0.80 \
  --enable-prefix-caching \
  > "$WS/logs/llm.log" 2>&1 &
wait_ready 8000 "LLM ($LLM_MODEL)"

# 3) Embedding：bge-m3，用剩下的显存
nohup vllm serve "$EMB_MODEL" \
  --served-model-name bge-m3 \
  --runner pooling \
  --host 0.0.0.0 --port 8001 \
  --api-key "$VLLM_API_KEY" \
  --gpu-memory-utilization 0.12 \
  > "$WS/logs/emb.log" 2>&1 &
wait_ready 8001 "Embedding ($EMB_MODEL)"

nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv
echo "[done] 日志: $WS/logs/llm.log, $WS/logs/emb.log"
