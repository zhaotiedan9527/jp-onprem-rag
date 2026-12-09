"""最简单的向量库：向量存成 numpy 数组，用余弦相似度找 Top-K。
先用它把原理看清楚；第 2 周后半换成 Qdrant（接口保持一样）。"""
import json
from pathlib import Path

import numpy as np
from openai import OpenAI

from rag import config

_emb = OpenAI(base_url=config.EMB_BASE_URL, api_key=config.API_KEY)


def embed(texts: list[str]) -> np.ndarray:
    """调用 Embedding 接口（Ollama 或 vLLM，都是 OpenAI 兼容），返回归一化后的向量。"""
    vecs = []
    for i in range(0, len(texts), 16):  # 分批发送
        r = _emb.embeddings.create(model=config.EMB_MODEL, input=texts[i:i + 16])
        vecs += [d.embedding for d in r.data]
    v = np.array(vecs, dtype=np.float32)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


def save(chunks: list[dict], vectors: np.ndarray, index_dir: str = config.INDEX_DIR):
    d = Path(index_dir)
    d.mkdir(parents=True, exist_ok=True)
    np.save(d / "vectors.npy", vectors)
    with open(d / "chunks.jsonl", "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")


def load(index_dir: str = config.INDEX_DIR) -> tuple[list[dict], np.ndarray]:
    d = Path(index_dir)
    chunks = [json.loads(line) for line in open(d / "chunks.jsonl", encoding="utf-8")]
    return chunks, np.load(d / "vectors.npy")


def search(query: str, chunks: list[dict], vectors: np.ndarray, k: int = config.TOP_K,
           source: str | None = None) -> list[dict]:
    """source：只在这份文档里找（元数据过滤）。不同公司的规则混在一起检索，会张冠李戴。"""
    q = embed([query])[0]
    scores = vectors @ q  # 向量都已归一化，点积 = 余弦相似度
    if source:
        mask = np.array([c["source"] == source for c in chunks])
        scores = np.where(mask, scores, -np.inf)
    top = np.argsort(-scores)[:k]
    return [{**chunks[i], "score": float(scores[i])} for i in top]
