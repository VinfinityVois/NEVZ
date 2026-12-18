# -*- coding: utf-8 -*-
"""
NEVZ Auth + Worker dashboard + QR session.
Подключение в api.py:
    from auth_api import router as auth_router
    app.include_router(auth_router)
"""

from __future__ import annotations

import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from password_security import hash_password, is_password_hash, needs_rehash, verify_password

router = APIRouter(prefix="/auth", tags=["auth"])

# Токены хранятся на сервере; случайный токен без записи в реестр недействителен.
_AUTH_SESSIONS: Dict[str, Dict[str, Any]] = {}
_SESSION_LOCK = threading.RLock()
_SESSION_TTL_SECONDS = 8 * 60 * 60
_bearer = HTTPBearer(auto_error=False)

# Process-local throttling: 10 failed attempts per IP and 20 per login in 15 minutes.
# The shared deployment must use a shared store (e.g. Redis) across multiple workers.
_LOGIN_FAILURES: Dict[str, Dict[str, Any]] = {}
_LOGIN_RATE_LOCK = threading.Lock()
_LOGIN_WINDOW_SECONDS = 15 * 60
_LOGIN_BLOCK_SECONDS = 15 * 60
_LOGIN_IP_FAILURE_LIMIT = 10
_LOGIN_ACCOUNT_FAILURE_LIMIT = 20


def _login_rate_keys(login: str, request: Optional[Request]) -> tuple[str, str]:
    host = request.client.host if request is not None and request.client else "internal"
    return f"ip:{host}", f"account:{login.casefold()}"


def _check_login_rate_limit(login: str, request: Optional[Request]) -> tuple[str, str]:
    keys = _login_rate_keys(login, request)
    now = time.monotonic()
    with _LOGIN_RATE_LOCK:
        for key, state in list(_LOGIN_FAILURES.items()):
            if state.get("blocked_until", 0) <= now and not [
                stamp for stamp in state.get("failures", [])
                if now - stamp < _LOGIN_WINDOW_SECONDS
            ]:
                _LOGIN_FAILURES.pop(key, None)
        for key in keys:
            state = _LOGIN_FAILURES.get(key)
            if state and state.get("blocked_until", 0) > now:
                retry_after = max(1, int(state["blocked_until"] - now))
                raise HTTPException(
                    status_code=429,
                    detail="Слишком много неудачных попыток входа. Повторите позже.",
                    headers={"Retry-After": str(retry_after)},
                )
    return keys


def _record_login_failure(keys: tuple[str, str]) -> None:
    now = time.monotonic()
    with _LOGIN_RATE_LOCK:
        for key in keys:
            state = _LOGIN_FAILURES.setdefault(key, {"failures": [], "blocked_until": 0})
            state["failures"] = [
                stamp for stamp in state["failures"]
                if now - stamp < _LOGIN_WINDOW_SECONDS
            ]
            state["failures"].append(now)
            limit = _LOGIN_IP_FAILURE_LIMIT if key.startswith("ip:") else _LOGIN_ACCOUNT_FAILURE_LIMIT
            if len(state["failures"]) >= limit:
                state["blocked_until"] = now + _LOGIN_BLOCK_SECONDS
                # Start a fresh failure window after the cooldown; otherwise
                # the first retry would immediately trigger another lockout.
                state["failures"] = []


def _clear_login_failures(keys: tuple[str, str]) -> None:
    with _LOGIN_RATE_LOCK:
        for key in keys:
            _LOGIN_FAILURES.pop(key, None)


def create_session(user: dict) -> str:
    now = time.monotonic()
    token = secrets.token_urlsafe(32)
    with _SESSION_LOCK:
        # Удаляем просроченные записи, чтобы реестр не рос бесконечно.
        for old_token, session in list(_AUTH_SESSIONS.items()):
            if now >= session.get("expires", 0):
                _AUTH_SESSIONS.pop(old_token, None)

        _AUTH_SESSIONS[token] = {
            "user": dict(user),
            "created": now,
            "expires": now + _SESSION_TTL_SECONDS,
        }
    return token


def revoke_session(token: str) -> None:
    with _SESSION_LOCK:
        _AUTH_SESSIONS.pop(token, None)


def revoke_user_sessions(user_id: int, *, except_token: Optional[str] = None) -> int:
    """Revoke all active sessions for a user, optionally keeping the current session."""
    try:
        target_id = int(user_id)
    except (TypeError, ValueError):
        return 0

    revoked = 0
    with _SESSION_LOCK:
        for token, session in list(_AUTH_SESSIONS.items()):
            if token == except_token:
                continue
            session_user = session.get("user") or {}
            try:
                matches = int(session_user.get("id")) == target_id
            except (TypeError, ValueError):
                matches = False
            if matches:
                _AUTH_SESSIONS.pop(token, None)
                revoked += 1
    return revoked


def _require_self_or_admin(user: dict, worker_id: int) -> None:
    """Allow a user to access their own worker record; admins may access any."""
    if user.get("role") == "admin":
        return
    try:
        owns_record = int(user.get("id")) == int(worker_id)
    except (TypeError, ValueError):
        owns_record = False
    if not owns_record:
        raise HTTPException(status_code=403, detail="Нет доступа к профилю другого сотрудника")


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> dict:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Требуется авторизация")
    with _SESSION_LOCK:
        session = _AUTH_SESSIONS.get(credentials.credentials)
        if not session or time.monotonic() >= session.get("expires", 0):
            _AUTH_SESSIONS.pop(credentials.credentials, None)
            raise HTTPException(status_code=401, detail="Сессия недействительна или истекла")
        return dict(session["user"])


def require_admin(user: dict = Depends(get_current_user)) -> dict:
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    return user


_QR_SESSIONS: Dict[str, Dict[str, Any]] = {}

HORIZON_DAYS = {
    "day": 1,
    "week": 7,
    "month": 30,
    "quarter": 90,
    "three_months": 90,
    "half_year": 182,
    "year": 365,
}


def get_db_path() -> str:
    # Keep authentication on the same database as api.py and every other
    # backend subsystem. This is essential when NEVZ_DB_PATH selects the
    # isolated demo database; otherwise login may read a different workers table.
    configured_path = os.environ.get("NEVZ_DB_PATH", "").strip()
    if configured_path:
        return str(Path(configured_path).expanduser().resolve())

    here = Path(__file__).resolve().parent
    for p in (
        here.parent / "data" / "manufacturing.db",  # EVA/.../data/manufacturing.db
        here / "data" / "manufacturing.db",
        here / "manufacturing.db",
        here.parent / "manufacturing.db",
    ):
        if p.is_file():
            return str(p)
    # как в api.py
    return str(here.parent / "data" / "manufacturing.db")


def get_conn() -> sqlite3.Connection:
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def row_user(r) -> Optional[dict]:
    if r is None:
        return None
    d = dict(r)
    d.pop("password", None)
    if d.get("role") == "admin":
        role = "admin"
    elif int(d.get("is_brigadier") or 0) == 1:
        role = "brigadier"
    else:
        role = "worker"
    d["role"] = role
    return d


class LoginRequest(BaseModel):
    login: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024)


class ProfileUpdate(BaseModel):
    email: Optional[str] = None
    phone: Optional[str] = None
    name: Optional[str] = None


class PasswordChange(BaseModel):
    worker_id: int
    old_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=8, max_length=1024)


class QrConfirmRequest(BaseModel):
    token: str
    login: str
    password: str


@router.post("/login")
def login(body: LoginRequest, request: Request):
    login_s = (body.login or "").strip()
    password = body.password or ""
    if not login_s or len(password) > 1024:
        raise HTTPException(status_code=401, detail="Неверный логин или пароль")

    rate_keys = _check_login_rate_limit(login_s, request)

    if login_s.casefold() == "admin":
        configured_hash = os.environ.get("NEVZ_ADMIN_PASSWORD_HASH", "").strip()
        configured_password = os.environ.get("NEVZ_ADMIN_PASSWORD", "")
        if not configured_hash and not configured_password:
            raise HTTPException(
                status_code=503,
                detail="Вход администратора не настроен: задайте NEVZ_ADMIN_PASSWORD_HASH",
            )
        valid = (
            verify_password(password, configured_hash)
            if configured_hash
            else secrets.compare_digest(password.encode("utf-8"), configured_password.encode("utf-8"))
        )
        if not valid:
            _record_login_failure(rate_keys)
            raise HTTPException(status_code=401, detail="Неверный логин или пароль")
        _clear_login_failures(rate_keys)
        user = {
            "id": 0,
            "name": "Администратор",
            "role": "admin",
            "brigade_id": None,
            "login": "admin",
            "is_brigadier": 0,
        }
        return {"success": True, "user": user, "token": create_session(user)}

    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT * FROM workers WHERE lower(login) = lower(?) LIMIT 1",
            (login_s,),
        )
        row = cur.fetchone()
        stored_password = (row["password"] or "") if row else ""
        if not row:
            _record_login_failure(rate_keys)
            raise HTTPException(status_code=401, detail="Неверный логин или пароль")

        if is_password_hash(stored_password):
            valid = verify_password(password, stored_password)
        else:
            valid = secrets.compare_digest(stored_password.encode("utf-8"), password.encode("utf-8"))

        if not valid:
            _record_login_failure(rate_keys)
            raise HTTPException(status_code=401, detail="Неверный логин или пароль")

        # Legacy plaintext rows are upgraded transparently after a successful login.
        if needs_rehash(stored_password):
            cur.execute(
                "UPDATE workers SET password = ? WHERE id = ?",
                (hash_password(password), row["id"]),
            )
            conn.commit()
        user = row_user(row)
    finally:
        conn.close()

    _clear_login_failures(rate_keys)
    return {"success": True, "user": user, "token": create_session(user)}


@router.post("/logout")
def logout(user: dict = Depends(get_current_user), credentials: HTTPAuthorizationCredentials = Depends(_bearer)):
    revoke_session(credentials.credentials)
    return {"success": True}


@router.post("/qr/create")
def qr_create():
    token = secrets.token_urlsafe(24)
    _QR_SESSIONS[token] = {
        "created": time.time(),
        "expires": time.time() + 180,
        "used": False,
        "confirmed": False,
        "user": None,
        "token_auth": None,
    }
    payload = json.dumps({"t": token, "v": 1}, ensure_ascii=False)
    return {
        "success": True,
        "token": token,
        "payload": payload,
        "expires_in": 180,
    }


@router.post("/qr/confirm")
def qr_confirm(body: QrConfirmRequest, request: Request):
    sess = _QR_SESSIONS.get(body.token)
    if not sess or sess.get("used") or sess.get("confirmed") or time.time() > sess["expires"]:
        raise HTTPException(status_code=400, detail="QR истёк, уже подтверждён или недействителен")
    result = login(LoginRequest(login=body.login, password=body.password), request=request)
    sess["user"] = result["user"]
    sess["token_auth"] = result["token"]
    sess["confirmed"] = True
    return {"success": True, "message": "Подтверждено — вернитесь к экрану входа"}


@router.get("/qr/poll/{token}")
def qr_poll(token: str):
    sess = _QR_SESSIONS.get(token)
    if not sess or sess.get("used") or time.time() > sess["expires"]:
        return {"status": "expired"}
    if sess.get("user"):
        # Return the bearer token exactly once, then destroy the QR session.
        result = {
            "status": "ok",
            "user": sess["user"],
            "token": sess.get("token_auth"),
        }
        sess["used"] = True
        _QR_SESSIONS.pop(token, None)
        return result
    return {"status": "pending"}


@router.get("/worker/{worker_id}/dashboard")
def worker_dashboard(
    worker_id: int,
    horizon: str = Query("week", pattern="^(day|week|month|quarter|three_months|half_year|year)$"),
    user: dict = Depends(get_current_user),
):
    _require_self_or_admin(user, worker_id)
    days = HORIZON_DAYS.get(horizon, 7)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT * FROM workers WHERE id = ?", (worker_id,))
        w = cur.fetchone()
        if not w:
            raise HTTPException(status_code=404, detail="Сотрудник не найден")

        brigade_id = w["brigade_id"]
        brigade = None
        if brigade_id:
            cur.execute("SELECT * FROM brigades WHERE id = ?", (brigade_id,))
            br = cur.fetchone()
            brigade = dict(br) if br else None

        if brigade_id:
            cur.execute(
                """
                SELECT * FROM operations
                WHERE brigade_id = ?
                ORDER BY COALESCE(start_date, ''), id
                """,
                (brigade_id,),
            )
        else:
            cur.execute("SELECT * FROM operations WHERE 0")
        ops = [dict(r) for r in cur.fetchall()]

        mates = []
        if brigade_id:
            cur.execute(
                "SELECT id, name, position, role, is_brigadier, status, phone FROM workers WHERE brigade_id = ?",
                (brigade_id,),
            )
            mates = [dict(r) for r in cur.fetchall()]
    finally:
        conn.close()

    total = len(ops)
    done = sum(
        1
        for o in ops
        if str(o.get("status") or "").lower() in ("completed", "done", "finished")
    )
    in_prog = sum(
        1 for o in ops if str(o.get("status") or "").lower() in ("in_progress", "active")
    )
    pending = max(0, total - done - in_prog)

    return {
        "worker": row_user(w),
        "brigade": brigade,
        "mates": mates,
        "horizon": horizon,
        "horizon_days": days,
        "operations": ops,
        "progress": {
            "total": total,
            "completed": done,
            "in_progress": in_prog,
            "pending": pending,
            "percent": round(100.0 * done / total, 1) if total else 0.0,
        },
    }


@router.put("/profile/{worker_id}")
def update_profile(
    worker_id: int,
    body: ProfileUpdate,
    user: dict = Depends(get_current_user),
):
    _require_self_or_admin(user, worker_id)
    data = body.dict(exclude_unset=True)
    fields, params = [], []
    for k in ("email", "phone", "name"):
        if k in data and data[k] is not None:
            fields.append(f"{k} = ?")
            params.append(data[k])
    if not fields:
        return {"success": True}
    params.append(worker_id)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute(f"UPDATE workers SET {', '.join(fields)} WHERE id = ?", params)
        conn.commit()
        cur.execute("SELECT * FROM workers WHERE id = ?", (worker_id,))
        u = row_user(cur.fetchone())
    finally:
        conn.close()
    return {"success": True, "user": u}


@router.post("/password")
def change_password(
    body: PasswordChange,
    user: dict = Depends(get_current_user),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
):
    _require_self_or_admin(user, body.worker_id)
    conn = get_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT password FROM workers WHERE id = ?", (body.worker_id,))
        row = cur.fetchone()
        stored_password = (row["password"] or "") if row else ""
        valid_old_password = (
            verify_password(body.old_password, stored_password)
            if is_password_hash(stored_password)
            else bool(row) and secrets.compare_digest(stored_password.encode("utf-8"), body.old_password.encode("utf-8"))
        )
        if not valid_old_password:
            raise HTTPException(status_code=400, detail="Неверный текущий пароль")
        cur.execute(
            "UPDATE workers SET password = ? WHERE id = ?",
            (hash_password(body.new_password), body.worker_id),
        )
        conn.commit()
    finally:
        conn.close()
    revoke_user_sessions(
        body.worker_id,
        except_token=getattr(credentials, "credentials", None),
    )
    return {"success": True, "other_sessions_revoked": True}
