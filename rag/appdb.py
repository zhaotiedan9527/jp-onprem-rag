"""应用数据（聊天历史、评测记录）的读写。用 app_rw 账号，只能访问 app schema。

人事数据用的是另一个只读账号（rag/hr.py 的 rag_reader），两边权限分开。
"""
import os

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

APP_DATABASE_URL = os.getenv("APP_DATABASE_URL", "postgresql://app_rw:dev_app_pw@localhost:5433/hr")


def _q(sql: str, *params) -> list[dict]:
    with psycopg.connect(APP_DATABASE_URL, row_factory=dict_row) as conn:
        cur = conn.execute(sql, params)
        return cur.fetchall() if cur.description else []


def _iso(rows: list[dict]) -> list[dict]:
    """时间转成 ISO 字符串，NUMERIC 转成 float，方便直接返回 JSON"""
    for r in rows:
        for k, v in r.items():
            if hasattr(v, "isoformat"):
                r[k] = v.isoformat()
            elif v.__class__.__name__ == "Decimal":
                r[k] = float(v)
    return rows


def available() -> bool:
    try:
        _q("SELECT 1 FROM app.chat_history LIMIT 1")
        return True
    except Exception:
        return False


# ---------------- 聊天历史 ----------------
def save_chat(user_no: str, mode: str, question: str, answer: str, citations: list, tools: list,
              settings: dict, seconds: float) -> dict:
    return _iso(_q("INSERT INTO app.chat_history (user_no, mode, question, answer, citations, tools, settings, seconds) "
                   "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) RETURNING id, user_no, mode, question, created_at",
                   user_no, mode, question, answer, Jsonb(citations), Jsonb(tools), Jsonb(settings), seconds))[0]


def list_chats(user_no: str, q: str | None = None, limit: int = 100) -> list[dict]:
    """一览只返回问题和时间（不带回答全文），点开某一条时再取详细"""
    return _iso(_q("SELECT id, mode, question, created_at FROM app.chat_history "
                   "WHERE user_no = %s AND (%s::text IS NULL OR question ILIKE '%%' || %s || '%%' OR answer ILIKE '%%' || %s || '%%') "
                   "ORDER BY created_at DESC LIMIT %s", user_no, q, q, q, limit))


def get_chat(user_no: str, chat_id: int) -> dict | None:
    rows = _q("SELECT * FROM app.chat_history WHERE id = %s AND user_no = %s", chat_id, user_no)
    return _iso(rows)[0] if rows else None


def delete_chat(user_no: str, chat_id: int) -> bool:
    return bool(_q("DELETE FROM app.chat_history WHERE id = %s AND user_no = %s RETURNING id", chat_id, user_no))


def clear_chats(user_no: str) -> int:
    return len(_q("DELETE FROM app.chat_history WHERE user_no = %s RETURNING id", user_no))


# ---------------- 评测 ----------------
def create_run(kind: str, dataset: str, params: dict, total: int) -> int:
    return _q("INSERT INTO app.eval_runs (kind, dataset, params, total) VALUES (%s, %s, %s, %s) RETURNING id",
              kind, dataset, Jsonb(params), total)[0]["id"]


def add_result(run_id: int, row: dict, checks: dict):
    _q("INSERT INTO app.eval_results (run_id, mode, qid, type, question, gold, answer, checks, score, reason, seconds) "
       "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
       run_id, row.get("mode"), row["id"], row.get("type"), row["question"], row.get("gold"), row.get("answer"),
       Jsonb(checks), row.get("score"), row.get("reason"), row.get("seconds"))
    _q("UPDATE app.eval_runs SET done_count = done_count + 1 WHERE id = %s", run_id)


def finish_run(run_id: int, status: str, metrics: dict | None = None, summary_md: str | None = None, error: str | None = None):
    _q("UPDATE app.eval_runs SET status = %s, metrics = COALESCE(%s, metrics), summary_md = COALESCE(%s, summary_md), "
       "error = %s, finished_at = now() WHERE id = %s",
       status, Jsonb(metrics) if metrics is not None else None, summary_md, error, run_id)


def fail_stale_runs() -> int:
    """API 重启时，之前没跑完的评测已经中断了，标记为 failed"""
    return len(_q("UPDATE app.eval_runs SET status = 'failed', error = 'API が再起動したため中断', finished_at = now() "
                  "WHERE status = 'running' RETURNING id"))


def list_runs(limit: int = 50) -> list[dict]:
    return _iso(_q("SELECT id, kind, dataset, params, status, total, done_count, metrics, error, started_at, finished_at "
                   "FROM app.eval_runs ORDER BY id DESC LIMIT %s", limit))


def get_run(run_id: int) -> dict | None:
    rows = _q("SELECT * FROM app.eval_runs WHERE id = %s", run_id)
    return _iso(rows)[0] if rows else None


def run_results(run_id: int) -> list[dict]:
    return _iso(_q("SELECT mode, qid, type, question, gold, answer, checks, score, reason, seconds "
                   "FROM app.eval_results WHERE run_id = %s ORDER BY id", run_id))


def delete_run(run_id: int) -> bool:
    return bool(_q("DELETE FROM app.eval_runs WHERE id = %s RETURNING id", run_id))


# ---------------- 登录账号 ----------------
def get_user(username: str) -> dict | None:
    rows = _q("SELECT * FROM app.users WHERE username = %s", username)
    return rows[0] if rows else None


def upsert_user(username: str, password_hash: str, role: str, employee_no: str | None, display_name: str) -> int:
    return _q("INSERT INTO app.users (username, password_hash, role, employee_no, display_name) VALUES (%s, %s, %s, %s, %s) "
              "ON CONFLICT (username) DO UPDATE SET password_hash = EXCLUDED.password_hash, role = EXCLUDED.role, "
              "employee_no = EXCLUDED.employee_no, display_name = EXCLUDED.display_name RETURNING id",
              username, password_hash, role, employee_no, display_name)[0]["id"]


def touch_login(username: str):
    _q("UPDATE app.users SET last_login_at = now() WHERE username = %s", username)


_session_ok = True


def set_session(username: str, session_id: str) -> bool:
    """登录时记下「最新的这次登录」。旧数据库还没有 session_id 列时返回 False（功能自动关闭，照常能登录）"""
    global _session_ok
    try:
        _q("UPDATE app.users SET session_id = %s WHERE username = %s", session_id, username)
        _session_ok = True
        return True
    except psycopg.errors.UndefinedColumn:
        if _session_ok:
            print("[auth] app.users に session_id 列がありません → 同時ログイン制限は無効。"
                  "db/init/05_session.sql を実行してください")
        _session_ok = False
        return False


def list_users() -> list[dict]:
    return _iso(_q("SELECT username, role, employee_no, display_name, created_at, last_login_at FROM app.users ORDER BY id"))


def delete_user(username: str) -> bool:
    return bool(_q("DELETE FROM app.users WHERE username = %s RETURNING id", username))


# ---------------- 设置 ----------------
def get_setting(key: str):
    rows = _q("SELECT value FROM app.settings WHERE key = %s", key)
    return rows[0]["value"] if rows else None


def set_setting(key: str, value, by: str | None = None):
    _q("INSERT INTO app.settings (key, value, updated_by) VALUES (%s, %s, %s) "
       "ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value, updated_at = now(), updated_by = EXCLUDED.updated_by",
       key, Jsonb(value), by)
