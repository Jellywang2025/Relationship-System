import hashlib
import hmac
import math
import secrets
import sqlite3
import time
from dataclasses import dataclass

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from backend.config import Config
from backend.db import get_db, write_db

COOKIE = "relationship_session"
SESSION_SECONDS = 12 * 60 * 60
LOCK_SECONDS = 15 * 60
MAX_FAILURES = 5
PASSWORD_HASHER = PasswordHasher()
router = APIRouter(prefix="/api/auth")


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=1024, repr=False)


class PasswordChange(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    current_password: str = Field(min_length=1, max_length=1024, repr=False)
    new_password: str = Field(min_length=12, max_length=1024, repr=False)


@dataclass(frozen=True)
class Session:
    username: str


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return PASSWORD_HASHER.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        return False


def initialize_admin(conn: sqlite3.Connection, config: Config) -> None:
    if conn.execute("SELECT 1 FROM admin").fetchone():
        return
    username = config.admin_username or ""
    password = config.admin_password or ""
    if not 1 <= len(username) <= 128 or not 12 <= len(password) <= 1024:
        raise RuntimeError("初次启动必须设置管理员账号和至少 12 字符的密码")
    conn.execute(
        "INSERT INTO admin (id, username, password_hash) VALUES (1, ?, ?)",
        (username, PASSWORD_HASHER.hash(password)),
    )


def _token_hash(request: Request) -> str:
    token = request.cookies.get(COOKIE, "")
    if len(token) != 43 or not token.isascii():
        raise HTTPException(401, "请先登录")
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def session_in_connection(conn: sqlite3.Connection, request: Request) -> Session:
    record = conn.execute(
        "SELECT username FROM sessions JOIN admin ON admin.id = sessions.admin_id "
        "WHERE token_hash = ? AND expires_at > ?",
        (_token_hash(request), time.time()),
    ).fetchone()
    if record is None:
        raise HTTPException(401, "会话已失效，请重新登录")
    return Session(username=record["username"])


def require_session(request: Request) -> Session:
    with get_db(request).read() as conn:
        return session_in_connection(conn, request)


def _secure(request: Request) -> bool:
    config: Config = request.app.state.config
    return request.url.scheme == "https" or bool(
        config.public_origin and config.public_origin.startswith("https://")
    )


def _clear_cookie(response: Response, request: Request) -> None:
    response.delete_cookie(COOKIE, secure=_secure(request), httponly=True, samesite="lax")


@router.post("/login")
def login(form: Login, request: Request) -> Response:
    with get_db(request).write() as conn:
        record = conn.execute("SELECT * FROM admin WHERE id = 1").fetchone()
        now = time.time()
        if record["locked_until"] > now:
            return _locked(record["locked_until"] - now)
        missing_account = not hmac.compare_digest(
            form.username.encode("utf-8"), record["username"].encode("utf-8")
        )
        valid_password = verify_password(record["password_hash"], form.password)
        if missing_account or not valid_password:
            failures = 1 if record["locked_until"] else record["login_failures"] + 1
            lock = time.time() + LOCK_SECONDS if failures >= MAX_FAILURES else 0
            conn.execute(
                "UPDATE admin SET login_failures = ?, locked_until = ? WHERE id = 1",
                (failures, lock),
            )
            if lock:
                return _locked(LOCK_SECONDS)
            return JSONResponse({"detail": "账号或密码错误"}, status_code=401)
        conn.execute("UPDATE admin SET login_failures = 0, locked_until = 0 WHERE id = 1")
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions (token_hash, admin_id, expires_at) VALUES (?, 1, ?)",
            (hashlib.sha256(token.encode("ascii")).hexdigest(), now + SESSION_SECONDS),
        )
    response = JSONResponse({"username": record["username"]})
    response.set_cookie(
        COOKIE,
        token,
        max_age=SESSION_SECONDS,
        secure=_secure(request),
        httponly=True,
        samesite="lax",
    )
    return response


def _locked(remaining: float) -> JSONResponse:
    return JSONResponse(
        {"detail": "登录失败次数过多，请稍后重试"},
        status_code=429,
        headers={"Retry-After": str(math.ceil(remaining))},
    )


@router.get("/me")
def me(request: Request) -> Session:
    return require_session(request)


@router.post("/logout", status_code=204)
def logout(request: Request) -> Response:
    with write_db(request) as conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(request),))
    response = Response(status_code=204)
    _clear_cookie(response, request)
    return response


@router.post("/password", status_code=204)
def change_password(form: PasswordChange, request: Request) -> Response:
    with write_db(request) as conn:
        old_hash = conn.execute("SELECT password_hash FROM admin WHERE id = 1").fetchone()[0]
        if not verify_password(old_hash, form.current_password):
            raise HTTPException(400, "当前密码错误")
        conn.execute(
            "UPDATE admin SET password_hash = ?, login_failures = 0, locked_until = 0 WHERE id = 1",
            (PASSWORD_HASHER.hash(form.new_password),),
        )
        conn.execute("DELETE FROM sessions")
    response = Response(status_code=204)
    _clear_cookie(response, request)
    return response
