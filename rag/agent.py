"""Agent：大模型自己决定调用哪些「工具」（查规则 / 查本人人事数据），再综合回答。

流程（OpenAI 兼容的 Tool Calling）：
  0. 先由服务器确定性地取好本人数据 + 相关条文（不依赖小模型"想起来"去查）
  1. 把问题 + 已取得的数据 + 工具说明发给模型
  2. 模型如果回 tool_calls（"我要调用 get_my_leave_balance"），我们就在服务器上执行，把结果发回去
  3. 重复，直到模型直接给出回答（最多 MAX_STEPS 轮）

安全：工具没有「员工 ID」参数。查谁的数据由服务器根据登录用户（employee_no）决定，模型无法越权。
"""
import json
import os
import re
from collections.abc import Iterator

from rag import config, hr
from rag.ask import _no_think, current_top_k, llm_client, retrieve

MAX_STEPS = 5

SYSTEM = """あなたは「さくらテック株式会社」の社内アシスタントです。今日は {today}。いま話している相手（ログイン中の社員）は {name}（{dept}）です。
ルール：
0. 質問と同じ言語で答える。中国語の質問には必ず中国語で、英語の質問には英語で答える。
1. 規則・制度の質問は search_rules で就業規則を検索し、その内容だけに基づいて答える。推測しない。
2. 「私の」「自分の」など本人の状況（残日数、次回付与日・日数、勤続年数、取得履歴など）は、必ず get_my_profile / get_my_leave_balance / get_my_leave_history で本人のデータを取得してから答える。ツールで取得していない日付や日数を答えてはいけない。
3. 本人の状況についての質問は、必要なら規則とデータの両方を使い、計算の根拠も示す。
4. ツールは本人のデータしか取得できない。他の社員の情報を求められたら「他の社員の情報はお答えできません」と答える。
5. 回答の末尾に根拠を括弧で示す。条文は「第23条」、データは「人事データ：年休残日数」のように書き、ツール名（get_my_… など）は書かない。
6. 質問と同じ言語で答える（日本語の質問には日本語、中国語の質問には中国語、英語の質問には英語）。"""

# v2 で追加（4B が付与日数表から自分で計算して「14日」と答えた／入社日を作った問題への対策）
SYSTEM_V2_RULE = """
7. 残日数・付与日数・日付・回数などの数字は、人事データ（ツールの結果）に書いてある値をそのまま使う。就業規則の付与日数表から自分で計算し直さない。データにない値（入社日など）を作らない。"""

# v3 で追加（v2 は聞かれていない人事データまで全部並べて、回答が長く読みにくかった）
# v4 で変更：「最初の1文で答える」をやめた。v3 では 4B が「データの要点」の1行目（残日数）だけを書いて、
# 何を聞かれても「残日数は22.5日です」と答えてしまった（Q5/Q8/Q9/Q12/Q15/Q17）
SYSTEM_V4_RULE = """
8. 質問に直接答える。質問に関係するデータだけを使い、聞かれていない人事データは書かない。"""

SYSTEM_V3_RULE = """
8. 質問されたことだけに答える。最初の1文で質問に直接答え、必要なら条件や根拠を1〜2文で補足する。聞かれていない人事データ（入社日、取得明細、次回付与、年5日取得義務など）は書かない。"""

# 他の社員について聞かれたとき（v3）：モデルに任せず、コードで断る。
# 4B も v2 も「鈴木さんの残日数は？」に自分（佐藤）のデータを並べて答えてしまった（評価 Q19/Q20）
_NAME_VARIANTS = str.maketrans({"铃": "鈴", "桥": "橋", "诚": "誠"})  # 中国語の簡体字 → 日本の字
REFUSE = {
    "ja": "申し訳ありませんが、他の社員（{name}さん）の情報はお答えできません。ご本人の情報についてのみお答えできます。",
    "zh": "抱歉，不能提供其他员工（{name}）的信息，只能查询您本人的信息。",
    "en": "Sorry, I can't share information about other employees ({name}). I can only answer questions about your own records.",
}


def other_employee(question: str, employee_no: str) -> str | None:
    """问题里出现了「别的员工」的名字（姓 或 全名）→ 返回问题里写的那个名字，否则 None。
    自己的名字（「佐藤ですが…」）不算。"""
    q = question.translate(_NAME_VARIANTS).replace(" ", "").replace("　", "")
    for e in hr.list_employees():
        if e["employee_no"] == employee_no:
            continue
        full = e["name"].replace(" ", "").replace("　", "")
        surname = e["name"].split()[0]
        if full in q or surname in q:
            # 只回显用户自己写的部分（写了姓就只说姓），不要顺便把全名告诉对方
            return e["name"] if full in q else surname
    return None

TOOLS = [
    {"type": "function", "function": {
        "name": "search_rules",
        "description": "就業規則（社内規程）を検索して、関連する条文を返す。規則・制度・手続きの質問に使う。",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "検索したい内容（例：年次有給休暇の付与日数）"}},
            "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "get_my_profile",
        "description": "ログイン中の本人の社員情報（部署、雇用区分、入社日、勤続年数、週所定労働日数など）を取得する。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get_my_leave_balance",
        "description": "ログイン中の本人の年次有給休暇の残日数・付与日・時効・次回付与日と次回付与日数・年5日取得義務の状況を取得する。",
        "parameters": {"type": "object", "properties": {}}}},
    {"type": "function", "function": {
        "name": "get_my_leave_history",
        "description": "ログイン中の本人の年次有給休暇の取得履歴を取得する。",
        "parameters": {"type": "object", "properties": {
            "year": {"type": "integer", "description": "年で絞り込む場合（例：2026）。省略すると全期間。"}}}}},
]

TOOL_LABELS = {"search_rules": "就業規則を検索", "get_my_profile": "社員情報を取得",
               "get_my_leave_balance": "年休残日数を取得", "get_my_leave_history": "年休取得履歴を取得"}


def _run_tool(name: str, args: dict, employee_no: str, source: str | None, chunks, vectors, cites: list) -> str:
    """在服务器上执行工具。employee_no 来自登录信息，不来自模型。"""
    if name == "search_rules":
        hits = retrieve(args.get("query", ""), chunks, vectors, k=current_top_k(3), source=source)
        cites.extend(h for h in hits if h["id"] not in {c["id"] for c in cites})
        return "\n\n".join(f"[{h['title']}]（p.{h['page']}）\n{h['text']}" for h in hits)
    if name == "get_my_profile":
        return json.dumps(hr.get_profile(employee_no), ensure_ascii=False)
    if name == "get_my_leave_balance":
        return json.dumps(hr.get_leave_balance(employee_no), ensure_ascii=False)
    if name == "get_my_leave_history":
        rows = hr.get_leave_history(employee_no, args.get("year"))
        # 合計は代码算好再给模型：小模型容易把「取得 3 回」说成「3 日」
        total = round(sum(r["日数"] or 0 for r in rows), 2)
        return json.dumps({"対象年": args.get("year") or "全期間", "取得回数": len(rows), "取得日数合計": total,
                           "明細": rows}, ensure_ascii=False)
    return f"未知のツール：{name}"


PREFETCH_MODES = ("all", "rules", "none", "auto")

# 问题路由（prefetch=auto）：先用代码判断「这道题要不要本人数据」，只预取需要的。
# 只问规则的题（如「時間単位年休は年に何日まで？」）如果也塞进本人数据，
# 4B 会被数据带偏（v4 的 Q17 答成 10 日），所以规则题只预取条文。
# 规则：问题里有「本人」的线索 → all（条文 + 本人数据）；没有 → rules（只要条文）。
# 拿不准时宁可多取（all）：多给数据最多啰嗦，少给数据会答不出来。
_PERSONAL_CUES = [
    # 第一人称
    r"私|わたし|僕|自分|うち", r"我", r"\b(I|my|me|mine|I'm|I've)\b",
    # 问的是「现在的状态 / 自己的记录」
    r"残り|残日|残って|残数|あと何|まだ.*(使|取)|何日使え|使える", r"剩|还有几|还能", r"\b(left|remaining)\b",
    r"次回|次に|今度", r"下次|下一次", r"\bnext\b",
    r"今年|去年|今月|先月", r"今年|去年|这个月|上个月", r"this year|last year|this month",
    r"取りました|取った|使った|休んだ|達成", r"请了|休了|用了|达成", r"\b(did I|have I|took)\b",
    r"勤続|入社|給与|給料", r"工龄|入职|工资", r"\b(salary|joined|tenure)\b",
]


def route_question(question: str) -> str:
    """prefetch=auto 时用：返回 all（要本人数据）或 rules（只要条文）"""
    q = question.strip()
    return "all" if any(re.search(p, q, re.I) for p in _PERSONAL_CUES) else "rules"


PROMPT_VERSIONS = ("v1", "v2", "v3", "v4")


def prompt_version() -> str:
    """提示词版本（调优前后对比用）。
    v1 = 调优前；v2 = 数字照抄人事数据 + 条文在前、数据在后 + 最后附「数据要点」；
    v3 = v2 + 问别人的数据由代码拒绝 + 「第一句就回答、简短」（4B 变成只会答残日数，退步了）；
    v4（默认）= v2 + 代码拒绝 + 最后重复一遍问题、只用相关数据（不再强调「第一句」「简短」）"""
    v = os.getenv("AGENT_PROMPT", "v4")
    return v if v in PROMPT_VERSIONS else "v4"


def _key_facts(results: dict) -> str:
    """把预取到的本人数据里的关键数字，用代码整理成几行，放在离生成最近的位置。
    小模型会被前面很长的条文（付与日数表）带偏，自己去算；把答案需要的数字直接摆在眼前，它就会照抄。"""
    lines = []
    try:
        p = json.loads(results.get("get_my_profile", "{}"))
        if p:
            lines.append(f"入社日 {p['入社日']}・勤続 {p['勤続']}・週所定労働日数 {p['週所定労働日数']}日")
        b = json.loads(results.get("get_my_leave_balance", "{}"))
        if b:
            lines.append(f"年休の残日数合計 {b['残日数合計']}日（" + "、".join(
                f"{g['付与日']}付与分の残り{g['残日数']}日・時効{g['時効']}" for g in b["有効な付与"]) + "）"
                if b["有効な付与"] else "年休の残日数合計 0日（まだ付与されていない）")
            lines.append(f"次回付与 {b['次回付与日']} に {b['次回付与日数（予定）']}日（予定、出勤率8割以上が条件）")
            o = b.get("年5日取得義務")
            lines.append(f"年5日取得義務：{o['対象付与日']}付与分、期限 {o['期限']}、期間内の取得 {o['期間内の取得日数']}日、あと {o['あと必要な日数']}日"
                         if o else "年5日取得義務：現在は対象外（10日以上の付与がない）")
        h = json.loads(results.get("get_my_leave_history", "{}"))
        if h:
            lines.append(f"{h['対象年']}年の取得 {h['取得回数']}回・合計 {h['取得日数合計']}日")
    except (KeyError, TypeError, ValueError):
        return ""
    if not lines:
        return ""
    return ("【本人データの要点】数字は次の値をそのまま使うこと。付与日数表から計算し直さない。\n- " + "\n- ".join(lines))


def default_prefetch() -> str:
    v = os.getenv("AGENT_PREFETCH", "all")
    v = {"1": "all", "0": "none"}.get(v, v)
    return v if v in PREFETCH_MODES else "all"


def question_lang(question: str) -> str:
    """提问的语言：有假名 → ja；有汉字没有假名 → zh；没有汉字/假名、有英文字母 → en"""
    if re.search(r"[\u3040-\u30ff]", question):
        return "ja"
    if re.search(r"[\u4e00-\u9fff]", question):
        return "zh"
    return "en" if re.search(r"[A-Za-z]", question) else "ja"


def _answer_lang_note(question: str) -> str:
    """回答语言也由代码判断：4B 模型常常无视「用提问的语言回答」。"""
    lang = question_lang(question)
    if lang == "zh":
        return "【重要】この質問は中国語です。回答は必ず中国語（简体中文）で書くこと。日本語で答えてはいけない。"
    if lang == "en":
        return ("[IMPORTANT] This question is in English. Write the whole answer in English. Do not answer in Japanese. "
                "Article names may stay in Japanese, e.g. 第23条（年次有給休暇）.")
    return "回答は日本語で書くこと。"


def run(question: str, employee_no: str, chunks, vectors, source: str | None = None,
        prefetch: str | None = None) -> Iterator[tuple[str, object]]:
    """一边执行一边 yield 事件，给 API 做流式输出：
    ("tool", {...}) 调用了哪个工具（pre=True 是服务器预取的，False 是模型自己调用的） / ("citations", [...]) 检索到的条文 / ("token", "…") 回答片段 / ("reset", "…")"""
    me = hr.get_profile(employee_no)
    pv = prompt_version()
    if pv in ("v3", "v4") and (other := other_employee(question, employee_no)):
        # 别人的数据：不查、不问模型，直接拒绝（权限检查放在代码里，比提示词可靠）
        print(f"[agent] {employee_no} asked about another employee ({other}) → refused")
        yield ("token", REFUSE[question_lang(question)].format(name=other))
        return
    system = SYSTEM + ("" if pv == "v1" else SYSTEM_V2_RULE) + {"v3": SYSTEM_V3_RULE, "v4": SYSTEM_V4_RULE}.get(pv, "")
    messages = [{"role": "system", "content": system.format(today=hr.today().isoformat(), name=me["氏名"], dept=me["部署"])},
                {"role": "user", "content": question}]
    cites: list[dict] = []

    # 事前取得：本人データと関連条文は、モデルに任せず先にサーバー側で必ず取得しておく。
    # 小さいモデル（4B）は「ツールを呼ばずに答えを作る」ことがあり、Ollama は tool_choice=required も無視するため。
    # 取得結果は「モデルが呼んだツール」と同じ形で会話に入れるので、モデルはそのまま使える。追加の検索はモデルが自分で呼べる。
    # AGENT_PREFETCH 三档：
    #   all（默认，=1）：本人数据 + 条文都预取 → 小模型（4B）用
    #   rules：只强制检索条文，本人数据交给模型自己去查 → 大模型（32B）推荐。
    #          保证回答里引用的条文一定来自检索（32B 不预取时会凭记忆写「第23条」）
    #   none（=0）：全部交给模型（对比实验用）
    mode = prefetch or default_prefetch()  # 请求里指定了（网页上切换）就用请求的，否则用 .env 的 AGENT_PREFETCH
    if mode == "auto":
        mode = route_question(question)
        print(f"[agent] route → {mode}")
        yield ("route", mode)
    pre = [("search_rules", {"query": question})] if mode in ("all", "rules") else []
    if mode == "all":
        data = [("get_my_profile", {}), ("get_my_leave_balance", {}), ("get_my_leave_history", {"year": hr.today().year})]
        # v2：条文在前、本人数据在后（离生成更近的数据更容易被照抄）
        pre = data + pre if pv == "v1" else pre + data
    results: dict[str, str] = {}
    if pre:
        messages.append({"role": "assistant", "content": None, "tool_calls": [
            {"id": f"pre_{i}", "type": "function", "function": {"name": n, "arguments": json.dumps(a, ensure_ascii=False)}}
            for i, (n, a) in enumerate(pre)]})
    for i, (n, a) in enumerate(pre):
        try:
            result = _run_tool(n, a, employee_no, source, chunks, vectors, cites)
        except Exception as e:
            result = f"エラー：{e}"
        print(f"[agent] {employee_no} pre {n}({a}) → {result[:80]!r}")
        yield ("tool", {"name": n, "label": TOOL_LABELS.get(n, n), "args": a, "pre": True})
        messages.append({"role": "tool", "tool_call_id": f"pre_{i}", "content": result})
        results[n] = result
    # 放在最后（离生成最近），小模型才会遵守
    note = _answer_lang_note(question)
    if pv != "v1" and (facts := _key_facts(results)):
        note = facts + "\n\n" + note
    if pv == "v3":
        note += "\n質問されたことだけに短く答えること（最初の1文で答える）。"
    if pv == "v4":
        # 小模型读完一长串数据后会忘了问的是什么 → 在最后再写一遍问题（离生成最近）
        note += f"\n\n【質問（もう一度）】{question}\nこの質問に答えること。上のデータのうち、この質問に関係するものだけを使う。"
    messages.append({"role": "user", "content": note})

    for step in range(MAX_STEPS):
        last = step == MAX_STEPS - 1
        kw = dict(model=config.current()["model"], messages=messages, temperature=0.1, max_tokens=2048, stream=True,
                  tools=None if last else TOOLS, **_no_think())
        stream = llm_client().chat.completions.create(**kw)
        text, calls = "", {}  # calls: index → {id, name, arguments}（流式时工具调用是分片到达的，要拼起来）
        for ev in stream:
            if not ev.choices:
                continue
            d = ev.choices[0].delta
            for tc in d.tool_calls or []:
                c = calls.setdefault(tc.index, {"id": "", "name": "", "arguments": ""})
                c["id"] = tc.id or c["id"]
                if tc.function:
                    c["name"] += tc.function.name or ""
                    c["arguments"] += tc.function.arguments or ""
            if d.content:
                prev, text = text, text + d.content
                if "</think>" in text and "</think>" not in prev:
                    yield ("reset", text.split("</think>")[-1].lstrip())
                elif not calls:
                    yield ("token", d.content)
        if not calls:  # 没有要调用的工具 → 这就是最终回答
            if cites:
                yield ("citations", cites)
            return
        # 执行工具，把结果加进对话，再问一次模型
        messages.append({"role": "assistant", "content": text or None, "tool_calls": [
            {"id": c["id"] or f"call_{i}", "type": "function", "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
            for i, c in sorted(calls.items())]})
        if text:
            yield ("reset", "")  # 调工具前模型说的话（如「調べます」）不当作回答
        for i, c in sorted(calls.items()):
            try:
                args = json.loads(c["arguments"] or "{}")
            except json.JSONDecodeError:
                args = {}
            try:
                result = _run_tool(c["name"], args, employee_no, source, chunks, vectors, cites)
            except Exception as e:  # 工具出错也告诉模型，让它向用户说明
                result = f"エラー：{e}"
            print(f"[agent] {employee_no} step{step} {c['name']}({args}) → {result[:80]!r}")  # 方便在后端终端里排查
            yield ("tool", {"name": c["name"], "label": TOOL_LABELS.get(c["name"], c["name"]), "args": args, "pre": False})
            messages.append({"role": "tool", "tool_call_id": c["id"] or f"call_{i}", "content": result})
