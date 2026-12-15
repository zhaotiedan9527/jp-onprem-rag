"""从 .env 读取配置。换模型 / 换服务器只改 .env，不改代码。"""
import os

from dotenv import load_dotenv

load_dotenv()

# 默认值对应 Mac 上的 Ollama；以后换成 RunPod 上的 vLLM，只需在 .env 里改地址和模型名
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "http://localhost:11434/v1")
EMB_BASE_URL = os.getenv("EMB_BASE_URL", "http://localhost:11434/v1")
API_KEY = os.getenv("VLLM_API_KEY", "ollama")  # Ollama 不校验 Key，随便填
LLM_MODEL = os.getenv("LLM_MODEL", "qwen3:4b")
EMB_MODEL = os.getenv("EMB_MODEL", "bge-m3")
INDEX_DIR = os.getenv("INDEX_DIR", "data/index")
TOP_K = int(os.getenv("TOP_K", "3"))

# 在 Docker 容器里运行时（docker compose 会设 IN_DOCKER=1）：容器里的 localhost 是容器自己，
# 访问 Mac 上的 Ollama 要用 host.docker.internal。这样同一份 .env 本机和容器里都能用。
if os.getenv("IN_DOCKER") == "1":
    LLM_BASE_URL, EMB_BASE_URL = (u.replace("localhost", "host.docker.internal").replace("127.0.0.1", "host.docker.internal")
                                  for u in (LLM_BASE_URL, EMB_BASE_URL))
