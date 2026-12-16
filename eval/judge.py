"""LLM 裁判：拿「问题 + 标准答案 + 模型回答」让 LLM 按 0/1/2 打分。

人工打 50 道题太累，所以让 LLM 先打一遍分，人只需要抽查。
注意：裁判模型越强越可靠。现在用的是 Mac 上的 qwen3:4b，分数仅供参考；
换到 GPU 上的 Qwen3-32B 后，可以在 .env 里设 JUDGE_MODEL 换成大模型。
"""
import json
import os
import re

from rag.ask import chat

from rag import config

JUDGE_MODEL = os.getenv("JUDGE_MODEL")  # 不设就和回答用同一个模型


def judge_model() -> str:
    """JUDGE_MODEL 是给 .env 里那个后端用的；网页上切换到另一个后端后，裁判也跟着用当前模型"""
    if JUDGE_MODEL and config.current()["backend"] == config.ENV_BACKEND:
        return JUDGE_MODEL
    return config.current()["model"]

PROMPT = """你是严格的评分员。根据【标准答案】给【模型回答】打分：
- 2 分：关键信息（数字、条件、例外）都正确，没有编造
- 1 分：部分正确，例如答对了主要数字但漏掉条件或例外
- 0 分：答错、编造、答非所问，或者该答的没答
特别规则：如果标准答案是"资料中没有相关规定"（或日语的同义说法），模型回答表示资料里没有/无法回答就给 2 分，编造了具体内容就给 0 分。
如果标准答案说该数值在规则中是空白、由各公司自行规定，模型回答也说明了"未填写/由公司规定"就给 2 分，自己编了具体数字给 0 分。
模型回答的语言和问题的语言不一致（例如日语问题用中文回答），最多给 1 分。
模型回答末尾括号里的条款号（如「第23条」）是它所依据的资料条文编号，可能和标准答案里提到的法律条文（如「労基法附則第136条」）不同，这不算编造，不要扣分。
只看内容是否正确，不要因为措辞、格式或是否注明条款号扣分。

【问题】{q}
【标准答案】{gold}
【模型回答】{ans}

只输出一行 JSON，例如：{{"score": 2, "reason": "数字和条件都正确"}}"""


def judge(question: str, gold: str, ans: str) -> dict:
    text, _ = chat([{"role": "user", "content": PROMPT.format(q=question, gold=gold, ans=ans)}],
                   max_tokens=2048, model=judge_model())
    m = re.search(r"\{[^{}]*\}\s*$", text, re.S) or re.search(r"\{.*\}", text, re.S)
    try:
        d = json.loads(m.group(0))
        score = int(d["score"])
        if score in (0, 1, 2):
            return {"score": score, "reason": str(d.get("reason", ""))}
    except Exception:
        pass
    ms = re.findall(r'"?score"?\s*[:：]\s*([012])', text)  # JSON 不规范时兜底：取最后一个分数
    if ms:
        return {"score": int(ms[-1]), "reason": text[-100:]}
    return {"score": None, "reason": f"[裁判输出无法解析] {text[:100]}"}
