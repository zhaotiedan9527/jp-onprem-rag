"""BM25 关键词检索（混合检索的另一半）。

为什么要关键词检索：
- 向量检索（bge-m3）擅长「意思相近」，但对「具体的词」不敏感。比如「時間単位」「60 時間」「割増」，
  问题里的关键词和条文里一模一样，向量检索却可能把意思相近、但不是这一条的段落排在前面。
- BM25 只看「问题里的词在这段里出现了几次、这个词稀不稀有」，正好补上这一点。

日语怎么分词（BM25 需要先把句子切成词）：
- bigram（默认）：把连续的汉字/假名每 2 个字切一刀，「年次有給休暇」→ 年次 次有 有給 給休 休暇。
  不需要词典，不会因为生僻词切错；中文问题和日语资料也有不少相同的汉字词（年次、育児、解雇），
  所以对中文提问也有一点帮助。
- sudachi：用形態素解析（SudachiPy）按词切，「年次有給休暇」→ 年次 / 有給 / 休暇，更像人理解的「词」。
  需要 uv add sudachipy sudachidict_core，设 BM25_TOKENIZER=sudachi。
"""
import math
import os
import re
import unicodedata
from collections import Counter

TOKENIZER = os.getenv("BM25_TOKENIZER", "bigram")
K1, B = 1.5, 0.75

_CJK = re.compile(r"[぀-ヿ㐀-鿿豈-﫿]+")
_WORD = re.compile(r"[a-z0-9]+(?:\.[0-9]+)?")
_sudachi = None


def _bigrams(text: str) -> list[str]:
    toks = []
    for run in _CJK.findall(text):
        toks += [run] if len(run) == 1 else [run[i:i + 2] for i in range(len(run) - 1)]
    return toks + _WORD.findall(text)


def _sudachi_tokens(text: str) -> list[str]:
    global _sudachi
    if _sudachi is None:
        from sudachipy import Dictionary, SplitMode  # 可选依赖
        _sudachi = (Dictionary().create(), SplitMode.C)
    tok, mode = _sudachi
    out = []
    for m in tok.tokenize(text, mode):
        pos = m.part_of_speech()[0]
        if pos in ("補助記号", "空白", "助詞", "助動詞"):  # 标点和「は・を・です」这类虚词不参与打分
            continue
        out.append(m.normalized_form())
    return out


def tokenize(text: str) -> list[str]:
    text = unicodedata.normalize("NFKC", text).lower()
    return _sudachi_tokens(text) if TOKENIZER == "sudachi" else _bigrams(text)


class BM25:
    def __init__(self, docs: list[str]):
        self.toks = [tokenize(d) for d in docs]
        self.tf = [Counter(t) for t in self.toks]
        self.len = [len(t) for t in self.toks]
        self.avg = sum(self.len) / max(len(self.len), 1)
        df = Counter(w for t in self.tf for w in t)
        n = len(docs)
        self.idf = {w: math.log(1 + (n - c + 0.5) / (c + 0.5)) for w, c in df.items()}

    def scores(self, query: str) -> list[float]:
        q = set(tokenize(query))
        out = []
        for tf, ln in zip(self.tf, self.len):
            s = 0.0
            for w in q:
                f = tf.get(w)
                if f:
                    s += self.idf[w] * f * (K1 + 1) / (f + K1 * (1 - B + B * ln / self.avg))
            out.append(s)
        return out


_index: dict[int, BM25] = {}


def _get(chunks: list[dict]) -> BM25:
    """索引按 chunks 列表缓存（同一份 chunks 只建一次，50 题评测也只建一次）"""
    key = id(chunks)
    if key not in _index:
        _index.clear()
        _index[key] = BM25([f"{c.get('title', '')}\n{c['text']}" for c in chunks])
    return _index[key]


def search(query: str, chunks: list[dict], k: int, source: str | None = None) -> list[dict]:
    sc = _get(chunks).scores(query)
    idx = [i for i in range(len(chunks)) if not source or chunks[i]["source"] == source]
    idx.sort(key=lambda i: -sc[i])
    return [{**chunks[i], "score": sc[i]} for i in idx[:k]]
