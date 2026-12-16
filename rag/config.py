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


# ---------------- 回答模型的运行时切换（网页 admin → 设置 → モデル） ----------------
# 两种后端：
#   ollama：Mac 上的 Ollama（小模型，开发用）
#   pod   ：RunPod 上的 vLLM（Qwen3-32B）。只要填 Pod ID，地址按 RunPod 的规则拼出来：
#           https://<POD_ID>-8000.proxy.runpod.net/v1（LLM）、-8001（Reranker）
# 切换的是「回答 / 裁判 / Reranker」。Embedding 不切换：索引是用某个 Embedding 服务建的，
# 换了服务就要重建索引（EMB_BASE_URL 仍然以 .env 为准）。
# API Key 是机密，只从 .env（VLLM_API_KEY）读取，不经过网页、也不存数据库。
import re as _re

_POD_RE = _re.compile(r"https://([a-z0-9]+)-\d+\.proxy\.runpod\.net")
_env_pod = _POD_RE.match(LLM_BASE_URL)

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
if os.getenv("IN_DOCKER") == "1":
    OLLAMA_BASE_URL = OLLAMA_BASE_URL.replace("localhost", "host.docker.internal").replace("127.0.0.1", "host.docker.internal")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL") or (LLM_MODEL if not _env_pod else "qwen3:4b-instruct-2507-q4_K_M")
POD_LLM_MODEL = os.getenv("POD_LLM_MODEL") or (LLM_MODEL if _env_pod else "qwen3")

# Pod 上 vLLM 用 --served-model-name qwen3 对外，名字里看不出大小，所以另外写（start_vllm.sh 用的是 Qwen3-32B-AWQ）
POD_LLM_SIZE = os.getenv("POD_LLM_SIZE", "32B")

ENV_BACKEND = "pod" if _env_pod else "ollama"   # .env 里写的是哪种
_state = {"backend": ENV_BACKEND, "pod_id": _env_pod.group(1) if _env_pod else ""}


def pod_urls(pod_id: str) -> tuple[str, str]:
    return f"https://{pod_id}-8000.proxy.runpod.net/v1", f"https://{pod_id}-8001.proxy.runpod.net/v1"


def valid_pod_id(pod_id: str) -> bool:
    return bool(_re.fullmatch(r"[a-z0-9]{8,32}", pod_id or ""))


def current() -> dict:
    """现在用哪个模型：{backend, pod_id, base_url, model, label, rerank_url}"""
    m = _current()
    return {**m, "label": model_label(m["model"], m["backend"])}


def _current() -> dict:
    b, pod = _state["backend"], _state["pod_id"]
    if b == ENV_BACKEND and (b == "ollama" or pod == (_env_pod.group(1) if _env_pod else "")):
        # 和 .env 一致：完全按 .env（包括 RERANK_BASE_URL）
        return {"backend": b, "pod_id": pod, "base_url": LLM_BASE_URL, "model": LLM_MODEL,
                "rerank_url": os.getenv("RERANK_BASE_URL", "")}
    if b == "pod":
        llm, rerank = pod_urls(pod)
        return {"backend": "pod", "pod_id": pod, "base_url": llm, "model": POD_LLM_MODEL, "rerank_url": rerank}
    return {"backend": "ollama", "pod_id": pod, "base_url": OLLAMA_BASE_URL, "model": OLLAMA_MODEL, "rerank_url": ""}


def model_label(name: str, backend: str = "") -> str:
    """界面上显示的短名字 + 参数量：qwen3:4b-instruct-2507-q4_K_M → qwen3 4B，Pod 的 qwen3 → qwen3 32B"""
    low = (name or "").lower()
    base = low.split("/")[-1].split(":")[0].split("-")[0] or "?"
    m = _re.search(r"[:\-_/](\d+(?:\.\d+)?)b(?![a-z])", low)
    size = f"{m.group(1)}B" if m else (POD_LLM_SIZE if backend == "pod" else "")
    return f"{base} {size}".strip()


def set_backend(backend: str, pod_id: str = ""):
    if backend not in ("ollama", "pod"):
        raise ValueError(f"unknown backend: {backend}")
    if backend == "pod" and not valid_pod_id(pod_id):
        raise ValueError("Pod ID の形式が正しくありません（英小文字と数字 8〜32 文字）")
    _state.update(backend=backend, pod_id=pod_id or _state["pod_id"])
