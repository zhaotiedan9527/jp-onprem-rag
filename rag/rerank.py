"""Reranker（重排序）：向量检索先粗筛出 N 块，再用 bge-reranker-v2-m3 精细打分，只留最好的 K 块。

为什么更准：
- 向量检索（bge-m3）是「问题一个向量、条文一个向量」分别算好再比距离，快但粗。
- Reranker 是把「问题 + 条文」拼在一起读一遍再打分（Cross-Encoder），能看出
  「这段是不是真的在回答这个问题」，慢但准。所以只对粗筛后的十几块用它。

两种运行方式（.env 里二选一）：
- RERANK_BASE_URL=https://<POD_ID>-8001.proxy.runpod.net/v1   → 调 Pod 上 vLLM 的 /v1/rerank
- RERANK_LOCAL=1  → 在 Mac 上本地跑（需要先 uv add sentence-transformers，第一次会下载约 2GB 模型）
"""
import json
import os
import urllib.request

from rag import config

RERANK_MODEL = os.getenv("RERANK_MODEL", "bge-reranker")          # vLLM 的 served-model-name
RERANK_LOCAL = os.getenv("RERANK_LOCAL", "") == "1"
_local = None


def _url() -> str:
    return config.current()["rerank_url"]   # .env 的 RERANK_BASE_URL，或者网页上选的 Pod 的 8001


def available() -> bool:
    return bool(_url()) or RERANK_LOCAL


def scores(query: str, docs: list[str]) -> list[float]:
    """返回每个 doc 和 query 的相关度分数（越大越相关），顺序与 docs 相同。"""
    if url := _url():
        req = urllib.request.Request(
            f"{url}/rerank",
            data=json.dumps({"model": RERANK_MODEL, "query": query, "documents": docs}).encode(),
            headers={"Authorization": f"Bearer {config.API_KEY}", "Content-Type": "application/json",
                     # RunPod 的代理（Cloudflare）会拦截 Python 默认的 User-Agent「Python-urllib」→ 403
                     "User-Agent": "jp-onprem-rag/0.1"})
        with urllib.request.urlopen(req, timeout=60) as r:
            data = json.load(r)
        out = [0.0] * len(docs)
        for item in data["results"]:
            out[item["index"]] = item["relevance_score"]
        return out
    if RERANK_LOCAL:
        global _local
        if _local is None:
            from sentence_transformers import CrossEncoder
            _local = CrossEncoder("BAAI/bge-reranker-v2-m3", max_length=1024)
        return [float(s) for s in _local.predict([(query, d) for d in docs])]
    raise RuntimeError("没有配置 reranker：在 .env 里设 RERANK_BASE_URL 或 RERANK_LOCAL=1")


def rerank(query: str, hits: list[dict], k: int) -> list[dict]:
    """hits 是向量检索的粗筛结果；按 reranker 分数重新排序后取前 k 个。
    原来的向量分数保留在 vec_score 里，方便对比。"""
    s = scores(query, [h["text"] for h in hits])
    for h, sc in zip(hits, s):
        h["vec_score"], h["score"] = h["score"], sc
    return sorted(hits, key=lambda h: -h["score"])[:k]
