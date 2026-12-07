from __future__ import annotations

import secrets
from typing import Any

from fastapi import HTTPException, Request, Response

from backend.config import LOGIN_PASS, LOGIN_USER, SESSION_COOKIE
from backend.db import row_to_dict, session

_sessions: dict[str, dict[str, Any]] = {}

# 演示账号：主账号 yarn01/yarn01；计划账号原缸栏必须填；只读账号禁改挂。
_ACCOUNTS: dict[str, dict[str, str]] = {
    LOGIN_USER: {"password": LOGIN_PASS, "display_name": "络筒一线", "role": "operator"},
    "plan01": {"password": "plan01", "display_name": "计划排缸", "role": "planner"},
    "view01": {"password": "view01", "display_name": "只读巡检", "role": "viewer"},
}


def _role_for(username: str) -> str:
    acct = _ACCOUNTS.get(username)
    return acct["role"] if acct else "operator"


def ensure_seed_user() -> None:
    with session() as conn:
        for username, acct in _ACCOUNTS.items():
            row = conn.execute(
                "SELECT id, role FROM users WHERE username=?", (username,)
            ).fetchone()
            if row:
                if row["role"] != acct["role"]:
                    conn.execute(
                        "UPDATE users SET role=? WHERE username=?",
                        (acct["role"], username),
                    )
                continue
            conn.execute(
                "INSERT INTO users(username,password,display_name,role) VALUES(?,?,?,?)",
                (username, acct["password"], acct["display_name"], acct["role"]),
            )


def login(username: str, password: str, response: Response) -> dict[str, Any]:
    acct = _ACCOUNTS.get(username)
    if not acct or password != acct["password"]:
        raise HTTPException(status_code=401, detail="账号或口令不符")
    token = secrets.token_urlsafe(24)
    _sessions[token] = {
        "username": username,
        "display_name": acct["display_name"],
        "role": acct["role"],
    }
    response.set_cookie(SESSION_COOKIE, token, httponly=True, samesite="lax")
    return {"ok": True, "display_name": acct["display_name"], "role": acct["role"]}


def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(SESSION_COOKIE)
    return {"ok": True}


def current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE)
    if not token or token not in _sessions:
        raise HTTPException(status_code=401, detail="请先登录")
    return _sessions[token]


def require_user(request: Request) -> dict[str, Any]:
    return current_user(request)
