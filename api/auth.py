"""登录认证：用户名 + 密码 → JWT（JSON Web Token）。

流程：
  1. POST /auth/login 用户名和密码 → 校验 app.users 里的密码哈希 → 返回 token（有效期 TOKEN_HOURS 小时）
  2. 之后前端每个请求都带上请求头 Authorization: Bearer <token>
  3. 服务器验证 token 的签名（JWT_SECRET），知道是谁、是什么角色
     → 普通用户只能查自己（员工号由账号决定，前端改不了）；admin 可以用评测、切换测试用户、切换模型

一个账号同时只能在一个地方登录：每次登录生成新的 session_id，存进数据库也写进 token。
别处再登录 → 数据库里的 session_id 变了 → 旧 token 下次请求时返回 401（X-Auth-Reason: replaced），前端提示「在别处登录」。

密码只存 scrypt 哈希（Python 标准库，加盐、故意算得慢，防暴力破解），数据库泄露也拿不到明文。
"""
import base64
import hashlib
import hmac
import os
import secrets
import time

import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from rag import appdb

JWT_SECRET = os.getenv("JWT_SECRET", "")
JWT_EPHEMERAL = not JWT_SECRET
if JWT_EPHEMERAL:
    # 没设置时临时生成：能用，但 API 重启后所有人要重新登录。正式使用请在 .env 里设置
    JWT_SECRET = secrets.token_urlsafe(32)
TOKEN_HOURS = int(os.getenv("TOKEN_HOURS", "12"))
_SCRYPT = (2 ** 14, 8, 1)  # N, r, p


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    n, r, p = _SCRYPT
    h = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(h).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, h = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got, base64.b64decode(h))  # 用固定时间比较，防止按耗时猜密码
    except Exception:
        return False


class User(BaseModel):
    username: str
    role: str                  # admin / user
    employee_no: str | None    # 普通用户对应的员工；admin 为空
    display_name: str


def make_token(u: User, sid: str | None = None) -> str:
    now = int(time.time())
    claims = {"sub": u.username, "role": u.role, "iat": now, "exp": now + TOKEN_HOURS * 3600}
    if sid:
        claims["sid"] = sid
    return jwt.encode(claims, JWT_SECRET, algorithm="HS256")


_bearer = HTTPBearer(auto_error=False)


def current_user(cred: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> User:
    """所有需要登录的接口都用这个：验证 token，并从数据库重新读账号（被删除的账号立刻失效）"""
    if cred is None:
        raise HTTPException(401, "ログインしてください", headers={"WWW-Authenticate": "Bearer"})
    try:
        payload = jwt.decode(cred.credentials, JWT_SECRET, algorithms=["HS256"])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "ログインの有効期限が切れました。もう一度ログインしてください")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "ログイン情報が無効です")
    row = appdb.get_user(payload["sub"])
    if not row:
        raise HTTPException(401, "このアカウントは存在しません")
    if row.get("session_id") and payload.get("sid") != row["session_id"]:
        # 同じアカウントで別の場所からログインされた（後からのログインが優先）
        raise HTTPException(401, "別の場所でログインされたため、ログアウトしました", headers={"X-Auth-Reason": "replaced"})
    return User(username=row["username"], role=row["role"], employee_no=row["employee_no"], display_name=row["display_name"])


def require_admin(u: User = Depends(current_user)) -> User:
    if u.role != "admin":
        raise HTTPException(403, "管理者のみ利用できます")
    return u


def login(username: str, password: str) -> tuple[str, User]:
    row = appdb.get_user(username.strip().lower())
    # 用户不存在和密码错误返回同样的信息，不让人试出哪些用户名存在
    if not row or not verify_password(password, row["password_hash"]):
        time.sleep(0.5)  # 放慢连续尝试
        raise HTTPException(401, "ユーザー名またはパスワードが違います")
    appdb.touch_login(row["username"])
    sid = secrets.token_urlsafe(16)
    if not appdb.set_session(row["username"], sid):
        sid = None
    u = User(username=row["username"], role=row["role"], employee_no=row["employee_no"], display_name=row["display_name"])
    return make_token(u, sid), u
