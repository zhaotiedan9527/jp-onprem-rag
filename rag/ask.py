"""问答：检索 Top-K 条款 → 拼进 prompt → 让 LLM 只根据资料回答，并注明出处。

用法：uv run python -m rag.ask "入职 3 年半有几天年假？"
"""
import contextvars
import functools
import os
import re
import sys
import time

from openai import OpenAI

from rag import bm25, config, rerank as rr, store

# 检索方式（混合检索的对比实验用）：vector = 只用向量（原来的做法）/ bm25 = 只用关键词 / hybrid = 两个结果用 RRF 合并
RETRIEVAL_MODES = ("vector", "bm25", "hybrid")
RETRIEVAL = os.getenv("RETRIEVAL", "hybrid")  # 实测（tuning_log §15）：日语 Top1 86%→93%，中文不变
# 跨语言：中文/英文提问时，先让 LLM 把问题翻成日语再去检索（回答仍然用提问的语言）
QUERY_TRANSLATE = os.getenv("QUERY_TRANSLATE", "0") == "1"
# 评测时临时换检索方式：只对当前线程（网页一键评测的后台线程 / 命令行）生效，不影响同时在用的聊天
_override: contextvars.ContextVar = contextvars.ContextVar("retrieval_override", default=None)


def set_retrieval(mode: str | None = None, translate: bool | None = None, k: int | None = None):
    _override.set((mode, translate, k))


def current_top_k(default: int = config.TOP_K) -> int:
    """Agent 的 search_rules 取几块：评测时可以临时改（网页评测的 Top-K），否则用 .env 的 TOP_K"""
    o = _override.get()
    return o[2] if o and len(o) > 2 and o[2] else default


def current_retrieval() -> tuple[str, bool]:
    """(检索方式, 是否翻译)：set_retrieval 设过就用设的，否则用 .env"""
    mode, tr = (_override.get() or (None, None))[:2]
    return (mode if mode in RETRIEVAL_MODES else RETRIEVAL), (QUERY_TRANSLATE if tr is None else tr)


def retrieval_label() -> str:
    mode, tr = current_retrieval()
    return mode + (" + 翻訳" if tr else "")

@functools.lru_cache(maxsize=4)
def _client_for(base_url: str) -> OpenAI:
    return OpenAI(base_url=base_url, api_key=config.API_KEY)


def llm_client() -> OpenAI:
    """当前的回答模型（网页上可以在 Ollama / Pod 之间切换，所以每次调用时再取）"""
    return _client_for(config.current()["base_url"])

SYSTEM = """你是公司规章制度（员工手册、就业规则）的问答助手。
规则：
1. 只根据【资料】回答，不要编造资料以外的内容。
2. 回答要完整：包括数字、条件和例外情况。
3. 回答末尾用括号注明依据的条款，例如（第14条）。
4. 资料里找不到答案时，只回答"资料中没有相关规定"（日语提问时回答「資料に該当する規定はありません」，英语提问时回答 "The materials contain no relevant provision."）。
5. 必须用提问的语言回答：日语问题用日语回答，中文问题用中文回答，英语问题用英语回答（条款名可以保留日语原文，如「第23条（年次有給休暇）」）。
6. 资料是模板时，数值可能是空白（如「  か月」「月額    円」）：这时说明"规则中未填写，由各公司自行规定"，不要自己补数字。
7. 资料中同一条有多个［例］写法时，分别简要说明。
8. 注意「ただし／但是」后面的例外和扣除规定，以及「〜を超え〜以下」这类范围：先确定适用哪一档，再回答。"""


def build_prompt(question: str, hits: list[dict]) -> str:
    ctx = "\n\n".join(f"[{i + 1}] {h['source']} p.{h['page']} {h['chapter']}\n{h['text']}" for i, h in enumerate(hits))
    # 结尾的 /no_think 是 Qwen3 的开关：关闭思考模式，回答更快
    return f"【资料】\n{ctx}\n\n【问题】\n{question} /no_think"


def _no_think() -> dict:
    """关闭 Qwen3 的思考模式：Ollama 和 vLLM 的写法不一样"""
    if "11434" in config.current()["base_url"]:      # Ollama
        return {"reasoning_effort": "none"}
    return {"extra_body": {"chat_template_kwargs": {"enable_thinking": False}}}  # vLLM


def chat(messages: list[dict], max_tokens: int = 2048, model: str | None = None) -> tuple[str, str]:
    """调用 LLM，返回 (正文, finish_reason)。评测里的「LLM 裁判」也复用这个函数。"""
    r = llm_client().chat.completions.create(
        model=model or config.current()["model"],
        messages=messages,
        temperature=0.1,
        max_tokens=max_tokens,  # 留足余量：万一思考没关掉，思考内容也会占用 token
        **_no_think(),
    )
    choice = r.choices[0]
    text = choice.message.content or ""
    # 万一还是输出了思考过程，去掉：只保留最后一个 </think> 之后的正文
    # （Qwen3 的模板会把开头的 <think> 放在 prompt 里，所以输出里可能只有结尾的 </think>）
    if "</think>" in text:
        text = text.split("</think>")[-1]
    return text.strip(), choice.finish_reason


def chat_stream(messages: list[dict], max_tokens: int = 2048):
    """流式调用 LLM：模型每生成一小段就 yield 一段，网页上就能一个字一个字地显示。
    万一出现了思考过程（</think>），yield ("reset", 之后的正文)，让调用方把前面显示的内容清掉。"""
    stream = llm_client().chat.completions.create(model=config.current()["model"], messages=messages, temperature=0.1,
                                                  max_tokens=max_tokens, stream=True, **_no_think())
    full = ""
    for ev in stream:
        if not ev.choices:
            continue
        delta = ev.choices[0].delta.content or ""
        if not delta:
            continue
        full += delta
        if "</think>" in full and "</think>" not in full[: -len(delta)]:
            yield ("reset", full.split("</think>")[-1].lstrip())
        else:
            yield ("token", delta)


# 第一版在提示词里举了「年次有給休暇、時間外労働…」这些用语，4B 会把这串词原样抄进翻译结果，
# 还会往例子上靠（不孕治疗 → 産前産後休業），召回反而下降。所以只要求「忠实翻译」，不举例。
TRANSLATE_PROMPT = """Translate the question below into natural Japanese, as an employee would ask about their company's work rules (就業規則).
Translate faithfully. Do not add, explain, or answer anything. Output only the Japanese question on one line.

Question: {q}
Japanese:"""


def _is_japanese(text: str) -> bool:
    return bool(re.search(r"[\u3040-\u30ff]", text))  # 有假名 = 日语


@functools.lru_cache(maxsize=512)
def _translate_cached(question: str, model: str) -> str:
    text, _ = chat([{"role": "user", "content": TRANSLATE_PROMPT.format(q=question)}], max_tokens=512)
    line = next((x.strip() for x in text.splitlines() if x.strip()), "")
    return line or question


def translate_query(question: str) -> str:
    """中文 / 英文的问题 → 日语检索用的问题。日语问题原样返回。按（问题, 模型）缓存，评测重复跑不会重复调用。"""
    if _is_japanese(question):
        return question
    return _translate_cached(question, config.current()["model"])


def rrf(lists: list[list[dict]], c: int = 60) -> list[dict]:
    """Reciprocal Rank Fusion：每个结果按「在各个列表里的名次」加分 1/(c+名次)，再合并排序。
    不用管两种分数的尺度（余弦相似度 0〜1，BM25 0〜几十）不一样，只看名次，所以很稳。"""
    score, item = {}, {}
    for lst in lists:
        for rank, h in enumerate(lst, 1):
            score[h["id"]] = score.get(h["id"], 0) + 1 / (c + rank)
            item.setdefault(h["id"], h)
    return [{**item[i], "score": score[i]} for i in sorted(score, key=lambda i: -score[i])]


def retrieve(question: str, chunks, vectors, k: int = config.TOP_K, source: str | None = None,
             rerank_n: int = 0, mode: str | None = None, translate: bool | None = None) -> list[dict]:
    """检索：
    mode：vector / bm25 / hybrid（不填 = .env 的 RETRIEVAL）
    translate：非日语的问题先翻成日语再检索（不填 = .env 的 QUERY_TRANSLATE）
    rerank_n > 0：先取 rerank_n 块，再用 reranker 选出最好的 k 块；0 = 不用 reranker。"""
    cur_mode, cur_tr = current_retrieval()
    mode = mode if mode in RETRIEVAL_MODES else cur_mode
    q = translate_query(question) if (cur_tr if translate is None else translate) else question
    n = rerank_n or k
    if mode == "bm25":
        hits = bm25.search(q, chunks, n, source=source)
    elif mode == "hybrid" and _is_japanese(q):
        pool = max(n, 20)  # 两边各取 20 块再合并，太少的话互相补不上
        hits = rrf([store.search(q, chunks, vectors, pool, source=source), bm25.search(q, chunks, pool, source=source)])[:n]
    elif mode == "hybrid":
        # 查询不是日语（中文/英文没翻译）：BM25 只能靠碰巧相同的汉字，会把向量检索的好结果挤掉
        # （4B 实测：中文提问 向量 45/46 → 混合 38/46），所以只用向量（bge-m3 本身就能跨语言）
        hits = store.search(q, chunks, vectors, n, source=source)
    else:
        hits = store.search(q, chunks, vectors, n, source=source)
    if q != question:
        hits = [{**h, "query_ja": q} for h in hits]
    return rr.rerank(q, hits, k) if rerank_n else hits


def messages_for(question: str, hits: list[dict]) -> list[dict]:
    return [{"role": "system", "content": SYSTEM}, {"role": "user", "content": build_prompt(question, hits)}]


def answer(question: str, chunks=None, vectors=None, k: int = config.TOP_K, source: str | None = None,
           rerank_n: int = 0) -> dict:
    """检索 + 生成，一次性返回完整回答（评测、/ask 接口用）。"""
    if chunks is None:
        chunks, vectors = store.load()
    t0 = time.time()
    hits = retrieve(question, chunks, vectors, k, source, rerank_n)
    t1 = time.time()
    text, finish = chat(messages_for(question, hits))
    if not text:  # 回答为空时给出诊断信息，方便排查
        text = f"[空回答] finish_reason={finish}"
    return {"question": question, "answer": text, "hits": hits,
            "t_retrieve": t1 - t0, "t_generate": time.time() - t1}

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    res = answer(sys.argv[1])
    print(res["answer"])
    print("\n引用：")
    for h in res["hits"]:
        print(f"  {h['score']:.3f}  {h['source']} p.{h['page']}  {h['title']}")
    print(f"\n检索 {res['t_retrieve']:.1f}s，生成 {res['t_generate']:.1f}s")
