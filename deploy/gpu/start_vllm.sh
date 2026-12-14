#!/usr/bin/env bash
# 在 RunPod GPU Pod 里一键启动：LLM（:8000）+ Embedding（:8001）+ Reranker（:8001/v1/rerank），都是 OpenAI 兼容接口。
# 用法：export VLLM_API_KEY=xxx; bash deploy/gpu/start_vllm.sh
set -euo pipefail

: "${VLLM_API_KEY:?请先设置环境变量 VLLM_API_KEY}"

LLM_MODEL="${LLM_MODEL:-Qwen/Qwen3-32B-AWQ}"
EMB_MODEL="${EMB_MODEL:-BAAI/bge-m3}"
RERANK_MODEL="${RERANK_MODEL:-BAAI/bge-reranker-v2-m3}"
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

# 2) LLM：Qwen3-32B AWQ 4bit；打开 Tool Calling（Agent 查数据库要用，Qwen3 用 hermes 格式），占 80% 显存（A6000/A40 不支持 FP8，所以用 AWQ）
nohup vllm serve "$LLM_MODEL" \
  --served-model-name qwen3 \
  --host 0.0.0.0 --port 8000 \
  --api-key "$VLLM_API_KEY" \
  --max-model-len "$MAX_MODEL_LEN" \
  --gpu-memory-utilization 0.80 \
  --enable-prefix-caching \
  --enable-auto-tool-choice --tool-call-parser hermes \
  > "$WS/logs/llm.log" 2>&1 &
wait_ready 8000 "LLM ($LLM_MODEL)"

# 3) Embedding：bge-m3，用剩下的显存
# RunPod 官方 PyTorch 镜像自带 nginx，占用了 8001 并转发到 8000（原本给 VS Code 用）。
# 所以向量服务改在本机 8002 启动，再把 nginx 的 8001 转发目标改成 8002，外部访问地址仍是 8001。
EMB_PORT=8001
if [ -f /etc/nginx/nginx.conf ] && grep -q "listen 8001;" /etc/nginx/nginx.conf; then
  EMB_PORT=8002
  sed -i '/listen 8001;/,/}/ s#proxy_pass http://localhost:[0-9]*;#proxy_pass http://localhost:8002;#' /etc/nginx/nginx.conf
  nginx -s reload
  echo "[info] nginx 占用了 8001，已改为转发到 8002"
fi
nohup vllm serve "$EMB_MODEL" \
  --served-model-name bge-m3 \
  --runner pooling \
  --host 0.0.0.0 --port "$EMB_PORT" \
  --api-key "$VLLM_API_KEY" \
  --gpu-memory-utilization 0.12 \
  > "$WS/logs/emb.log" 2>&1 &
wait_ready "$EMB_PORT" "Embedding ($EMB_MODEL)"
# 用 /v1/embeddings 真正测一次，避免端口被别的程序占用时误报成功
curl -sf -H "Authorization: Bearer $VLLM_API_KEY" -H "Content-Type: application/json" \
  -d '{"model":"bge-m3","input":"test"}' "http://localhost:8001/v1/embeddings" >/dev/null \
  && echo "[ok] 向量接口（外部端口 8001）测试通过" || echo "[error] 向量接口测试失败，请看 $WS/logs/emb.log"

# 4) Reranker：bge-reranker-v2-m3（约 0.6B，很小），本机 8003。
# Pod 只开放了 8000/8001 两个外部端口，所以不新开端口，而是让 nginx 把 8001 上的 /v1/rerank 转给 8003。
RERANK_PORT=8003
nohup vllm serve "$RERANK_MODEL" \
  --served-model-name bge-reranker \
  --runner pooling \
  --host 0.0.0.0 --port "$RERANK_PORT" \
  --api-key "$VLLM_API_KEY" \
  --max-model-len 4096 \
  --gpu-memory-utilization 0.06 \
  > "$WS/logs/rerank.log" 2>&1 &
wait_ready "$RERANK_PORT" "Reranker ($RERANK_MODEL)"
if [ -f /etc/nginx/nginx.conf ] && grep -q "listen 8001;" /etc/nginx/nginx.conf; then
  if ! grep -q "localhost:$RERANK_PORT" /etc/nginx/nginx.conf; then
    sed -i "/listen 8001;/a\\        location /v1/rerank { proxy_pass http://localhost:$RERANK_PORT; proxy_set_header Authorization \$http_authorization; }" /etc/nginx/nginx.conf
  fi
  nginx -t && nginx -s reload
  sleep 3   # reload 后 nginx 要一两秒才换上新配置，马上测会误报失败
  RERANK_TEST_URL="http://localhost:8001/v1/rerank"
else
  RERANK_TEST_URL="http://localhost:$RERANK_PORT/v1/rerank"   # 没有 nginx 的环境：需要自己开放 8003 端口
fi
curl -sf -H "Authorization: Bearer $VLLM_API_KEY" -H "Content-Type: application/json" \
  -d '{"model":"bge-reranker","query":"有給休暇","documents":["年次有給休暇は10日","賞与は年2回"]}' "$RERANK_TEST_URL" >/dev/null \
  && echo "[ok] Reranker 接口（外部 8001/v1/rerank）测试通过" || echo "[error] Reranker 测试失败，请看 $WS/logs/rerank.log"

nvidia-smi --query-gpu=name,memory.used,memory.total --format=csv
echo "[done] 日志: $WS/logs/llm.log, $WS/logs/emb.log, $WS/logs/rerank.log"
