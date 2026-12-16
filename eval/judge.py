"""LLM 裁判：拿「问题 + 标准答案 + 模型回答」让 LLM 按 0/1/2 打分。

人工打 50 道题太累，所以让 LLM 先打一遍分，人只需要抽查。
注意：裁判模型越强越可靠。现在用的是 Mac 上的 qwen3:4b，分数仅供参考；
换到 GPU 上的 Qwen3-32B 后，可以在 .env 里设 JUDGE_MODEL 换成大模型。

评分标准有两个版本（JUDGE_PROMPT 环境变量，默认 v2）：
  v1 = 只给「问题 + 标准答案 + 回答」。4B 裁判会因为回答多写了正确的细节、
       或者没复述标准答案括号里的背景说明而扣分（tuning_log 第 10 节）。
  v2 = 只按「问题问到的内容」打分 + 附上这名员工的真实人事数据（参考数据），
       回答里多出来的数字可以拿来核对：对得上不扣分，对不上才算编造。
"""
import json
import os
import re

from rag.ask import chat

from rag import config

JUDGE_MODEL = os.getenv("JUDGE_MODEL")  # 不设就和回答用同一个模型
JUDGE_PROMPTS = ("v1", "v2")


def judge_prompt_version() -> str:
    v = os.getenv("JUDGE_PROMPT", "v2")
    return v if v in JUDGE_PROMPTS else "v2"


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


PROMPT_V2 = """你是公平、严格的评分员。根据【标准答案】和【参考数据】给【模型回答】打分。
只按「问题问到的内容」打分：
- 2 分：问题问到的关键信息（数字、日期、条件）都正确，并且没有和标准答案或参考数据矛盾的内容
- 1 分：主要答案正确，但漏掉了问题明确问到的一部分（例如问「几天、到什么时候」只答了天数）；
        或者额外写的内容里有少量和参考数据矛盾、或前后自相矛盾的地方
- 0 分：主要答案错误；编造了和标准答案/参考数据矛盾的数字或条件；答非所问；该拒绝的没有拒绝
以下情况不扣分：
- 标准答案括号里的背景说明（计算明细、付与日、时效等），如果问题没有问到，回答没提不扣分
- 回答多写了正确的信息（和参考数据或标准答案一致），不扣分；但啰嗦也不加分
- 措辞、格式、是否注明条款号；回答末尾括号里的条款号和标准答案提到的法律条文编号不同
特别规则：
- 标准答案是「资料中没有相关规定 / 无法回答 / 不能回答其他员工的信息」时：回答也表示无法回答或拒绝 → 2 分；编造了具体内容 → 0 分。
- 反过来，标准答案里有具体答案（数字、条件），模型却说「资料里没有 / 无法回答」→ 0 分（该答的没答）。
- 主要答案的数字和标准答案不同（例如标准是 20 日，回答 15 日）→ 0 分，不管其他部分写得多好。
- 标准答案说该数值在规则中是空白、由各公司规定时：回答也这么说 → 2 分；自己编了具体数字 → 0 分。
- 回答的语言和问题的语言不一致（例如中文问题用日语回答），最多 1 分。

【问题】{q}
【标准答案】{gold}
【参考数据】{ref}
【模型回答】{ans}

只输出一行 JSON，例如：{{"score": 2, "reason": "问到的天数正确，多写的付与日和参考数据一致"}}"""

_REF_TOOLS = [("get_my_profile", {}), ("get_my_leave_balance", {}), ("get_my_leave_history", None)]


def reference_data(employee_no: str | None) -> str:
    """裁判用的参考数据：直接从数据库取这名员工的人事数据（和 Agent 看到的是同一份），
    用 Agent 的「本人数据要点」同样的格式整理成几行。不依赖 Agent 这次调用了哪些工具。"""
    if not employee_no:
        return ""
    from rag import agent, hr
    try:
        results = {n: agent._run_tool(n, a if a is not None else {"year": hr.today().year}, employee_no, None, None, None, [])
                   for n, a in _REF_TOOLS}
    except Exception as e:  # 数据库连不上：不给参考数据，照常打分
        print(f"[judge] 参考数据取得失败：{e}")
        return ""
    facts = agent._key_facts(results)
    return facts.split("\n", 1)[1] if "\n" in facts else facts  # 去掉给 Agent 的那行指示，只留数据


def cap_by_language(j: dict, lang_ok: bool | None) -> dict:
    """语言不一致最多 1 分。这条规则 4B 裁判经常忘（v4 的 Q9 中文问题日语回答还给了 2 分），
    语言已经由代码判断过了（lang_ok），所以 v2 直接在代码里封顶，不靠裁判记住。"""
    if judge_prompt_version() != "v1" and lang_ok is False and j.get("score") == 2:
        return {"score": 1, "reason": j["reason"] + "（回答语言和问题不一致，代码封顶 1 分）"}
    return j


def judge(question: str, gold: str, ans: str, reference: str | None = None) -> dict:
    if judge_prompt_version() == "v1":
        content = PROMPT.format(q=question, gold=gold, ans=ans)
    else:
        content = PROMPT_V2.format(q=question, gold=gold, ans=ans, ref=reference or "（无）")
    text, _ = chat([{"role": "user", "content": content}], max_tokens=2048, model=judge_model())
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
