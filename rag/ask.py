"""问答：检索 Top-K 条款 → 拼进 prompt → 让 LLM 只根据资料回答，并注明出处。

用法：uv run python -m rag.ask "入职 3 年半有几天年假？"
"""
import functools
import re
import sys
import time

from openai import OpenAI

from rag import config, rerank as rr, store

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


def retrieve(question: str, chunks, vectors, k: int = config.TOP_K, source: str | None = None,
             rerank_n: int = 0) -> list[dict]:
    """检索：rerank_n > 0 时先向量检索 rerank_n 块，再用 reranker 选出最好的 k 块；0 = 不用 reranker。"""
    if rerank_n:
        return rr.rerank(question, store.search(question, chunks, vectors, rerank_n, source=source), k)
    return store.search(question, chunks, vectors, k, source=source)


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
