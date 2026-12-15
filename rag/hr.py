"""人事数据库（PostgreSQL）的数据访问层：给大模型用的「工具」都从这里取数据。

安全设计：
- 用只读账号 rag_reader 连接（只能 SELECT）。
- 每个函数的第一个参数 employee_no 由服务器根据「登录用户」决定，大模型不能指定。
  所以就算有人对模型说「帮我查社长的年假」，也只能查到自己的。
- SQL 全部用参数（%s），不拼接字符串，防 SQL 注入。
"""
import os
from contextvars import ContextVar
from datetime import date
from decimal import Decimal

import psycopg
from psycopg.rows import dict_row

DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://rag_reader:dev_reader_pw@localhost:5433/hr")


_today_override: ContextVar[date | None] = ContextVar("today_override", default=None)


def set_today(d: str | date | None):
    """只在当前线程（上下文）里固定「今天」。评测用：标准答案是按某一天算的，
    但不能改整个进程的 DEMO_TODAY（API 里同时还有别人在聊天）。"""
    _today_override.set(date.fromisoformat(d) if isinstance(d, str) else d)


def today() -> date:
    """演示时可以用 DEMO_TODAY=2026-12-14 固定「今天」，让结果可重现。"""
    if (o := _today_override.get()) is not None:
        return o
    d = os.getenv("DEMO_TODAY")
    return date.fromisoformat(d) if d else date.today()


def _q(sql: str, *params) -> list[dict]:
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as conn:
        return conn.execute(sql, params).fetchall()


def _num(x):
    """Decimal → int/float，方便转成 JSON 给大模型看"""
    if isinstance(x, Decimal):
        return int(x) if x == x.to_integral() else round(float(x), 2)
    return x


def _months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month) - (1 if b.day < a.day else 0)


def list_employees() -> list[dict]:
    """演示用的「登录用户」列表（正式系统里由登录/SSO 决定，不会给前端看全员名单）"""
    return _q("SELECT employee_no, name, department, employment_type FROM employees ORDER BY employee_no")


def _employee(employee_no: str) -> dict:
    rows = _q("SELECT * FROM employees WHERE employee_no = %s", employee_no)
    if not rows:
        raise ValueError(f"社員番号 {employee_no} が見つかりません")
    return rows[0]


def get_profile(employee_no: str) -> dict:
    e = _employee(employee_no)
    m = _months_between(e["hire_date"], today())
    return {
        "社員番号": e["employee_no"], "氏名": e["name"], "部署": e["department"],
        "雇用区分": e["employment_type"], "週所定労働日数": e["weekly_days"],
        "1日の所定労働時間": _num(e["daily_hours"]),
        "入社日": e["hire_date"].isoformat(), "勤続": f"{m // 12}年{m % 12}か月", "基準日（今日）": today().isoformat(),
    }


# 第23条の付与日数表。添字 = 勤続 6か月, 1年6か月, …, 6年6か月以上
GRANT_TABLE_FULL = [10, 11, 12, 14, 16, 18, 20]
GRANT_TABLE_PART = {4: [7, 8, 9, 10, 12, 13, 15], 3: [5, 6, 6, 8, 9, 10, 11],   # 週所定労働日数ごと（第23条第2項）
                    2: [3, 4, 4, 5, 6, 6, 7], 1: [1, 2, 2, 2, 3, 3, 3]}


def grant_days(e: dict, months: int) -> int:
    """勤続 months か月の時点で付与される日数（出勤率8割以上が前提）。
    规则是固定的，所以在代码里算，不让大模型去查表计算（大模型算数容易错）。"""
    idx = min(max((months - 6) // 12, 0), 6)
    weekly_hours = e["weekly_days"] * float(e["daily_hours"])
    if weekly_hours < 30 and e["weekly_days"] <= 4:
        return GRANT_TABLE_PART[e["weekly_days"]][idx]
    return GRANT_TABLE_FULL[idx]


def get_leave_balance(employee_no: str) -> dict:
    """年休の残日数。取得は古い付与分から消化する（第23条第8項：繰越分から取得）。時効は付与日から2年（第23条第7項）。"""
    e = _employee(employee_no)
    grants = _q("SELECT grant_date, days, expires_on FROM leave_grants WHERE employee_id = %s ORDER BY grant_date", e["id"])
    usages = _q("SELECT used_on, days FROM leave_usages WHERE employee_id = %s ORDER BY used_on", e["id"])
    left = [Decimal(g["days"]) for g in grants]
    used = [Decimal(0) for _ in grants]
    for u in usages:  # 每次取得，从「当时有效」的最早的付与分里扣
        need = Decimal(u["days"])
        for i, g in enumerate(grants):
            if need <= 0:
                break
            if g["grant_date"] <= u["used_on"] < g["expires_on"] and left[i] > 0:
                take = min(left[i], need)
                left[i] -= take; used[i] += take; need -= take
    t = today()
    valid = [
        {"付与日": g["grant_date"].isoformat(), "付与日数": _num(g["days"]), "取得済": _num(used[i]),
         "残日数": _num(left[i]), "時効": g["expires_on"].isoformat()}
        for i, g in enumerate(grants) if g["grant_date"] <= t < g["expires_on"]
    ]
    # 次回付与日：入社6か月後、その後1年ごと
    h = e["hire_date"]
    first = date(h.year + (h.month + 5) // 12, (h.month + 5) % 12 + 1, min(h.day, 28))
    nxt = first
    while nxt <= t:
        nxt = date(nxt.year + 1, nxt.month, nxt.day)
    # 年5日の時季指定義務（第23条第5項）：10日以上付与された人は、付与日から1年以内に5日取得
    obligation = None
    latest = max((g for g in grants if g["grant_date"] <= t), key=lambda g: g["grant_date"], default=None)
    if latest and latest["days"] >= 10:
        end = date(latest["grant_date"].year + 1, latest["grant_date"].month, latest["grant_date"].day)
        taken = sum((Decimal(u["days"]) for u in usages if latest["grant_date"] <= u["used_on"] < end), Decimal(0))
        obligation = {"対象付与日": latest["grant_date"].isoformat(), "期限": end.isoformat(),
                      "期間内の取得日数": _num(taken), "あと必要な日数": _num(max(Decimal(5) - taken, Decimal(0)))}
    return {
        "基準日（今日）": t.isoformat(),
        "有効な付与": valid,
        "残日数合計": _num(sum((left[i] for i, g in enumerate(grants) if g["grant_date"] <= t < g["expires_on"]), Decimal(0))),
        "次回付与日": nxt.isoformat(),
        "次回付与日数（予定）": grant_days(e, _months_between(h, nxt)),
        "次回付与の条件": "直近1年間の出勤率が8割以上であること（第23条第1項）",
        "年5日取得義務": obligation,
        "備考": "取得は古い付与分から消化。時間単位年休は 時間数÷1日の所定労働時間 で日数換算。",
    }


def get_leave_history(employee_no: str, year: int | None = None) -> list[dict]:
    e = _employee(employee_no)
    rows = _q("SELECT used_on, kind, hours, days, note FROM leave_usages WHERE employee_id = %s "
              "AND (%s::int IS NULL OR EXTRACT(YEAR FROM used_on) = %s::int) ORDER BY used_on",
              e["id"], year, year)
    return [{"日付": r["used_on"].isoformat(), "種類": r["kind"], "時間": _num(r["hours"]),
             "日数": _num(r["days"]), "備考": r["note"]} for r in rows]
