import secrets
from dataclasses import dataclass, field, fields
from typing import Annotated

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.db import Connection, read_db, write_db
from backend.outbound import (
    OutboundURLRejected,
    Probe,
    probe_llm,
    probe_wikipedia,
    validate_outbound_url,
)

DEFAULT_PROMPT = (
    "从给定公开原文抽取人物基本信息、任职和学习经历、同期兼职及相关证据。"
    "保留原文、原单位名称和日期精度。无依据的字段留空，不把未知结束时间当作至今。"
    "借调与正式任职、学习与培训分别记录。职务和服务对象分开，附原文摘录。"
    "按指定 JSON 结构输出。"
)
DEFAULT_RANK_REFERENCE = (
    "11 正国级；10 副国级；9 正省部级；8 副省部级；7 正厅局级；"
    "6 副厅局级；5 正县处级；4 副县处级；3 正乡科级；2 副乡科级；1 科员；0 未知。"
)
MASK = "****"
SECRET_FIELDS = ("llm_api_key", "proxy_username", "proxy_password")
KEY_CHECK = b"relationship-system/settings/v1"
router = APIRouter(prefix="/api/settings")


@dataclass(frozen=True)
class RuntimeSettings:
    llm_base_url: str = ""
    llm_model: str = ""
    llm_timeout_seconds: int = 30
    llm_api_key: str | None = field(default=None, repr=False)
    proxy_enabled: bool = False
    proxy_url: str = ""
    proxy_username: str | None = field(default=None, repr=False)
    proxy_password: str | None = field(default=None, repr=False)
    extraction_prompt: str = DEFAULT_PROMPT
    rank_reference: str = DEFAULT_RANK_REFERENCE


SETTING_FIELDS = tuple(item.name for item in fields(RuntimeSettings))
ShortText = Annotated[str, Field(max_length=1024)]


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    llm_base_url: ShortText = ""
    llm_model: ShortText = ""
    llm_timeout_seconds: int = Field(default=30, ge=1, le=120)
    llm_api_key: ShortText | None = Field(default=None, repr=False)
    proxy_enabled: bool = False
    proxy_url: ShortText = ""
    proxy_username: ShortText | None = Field(default=None, repr=False)
    proxy_password: ShortText | None = Field(default=None, repr=False)
    extraction_prompt: str = Field(default=DEFAULT_PROMPT, min_length=1, max_length=64_000)
    rank_reference: str = Field(default=DEFAULT_RANK_REFERENCE, max_length=64_000)

    @field_validator("llm_api_key")
    @classmethod
    def valid_api_key(cls, value: str | None) -> str | None:
        if value is not None and (not value or any(not 33 <= ord(char) <= 126 for char in value)):
            raise ValueError("密钥应为有效的请求头字符")
        return value

    @field_validator("proxy_username", "proxy_password")
    @classmethod
    def valid_proxy_credential(cls, value: str | None) -> str | None:
        if value is not None and (not value or any(ord(char) < 32 for char in value)):
            raise ValueError("代理认证信息格式不正确")
        return value


def _seal(conn: Connection, name: str, plaintext: bytes) -> bytes:
    nonce = secrets.token_bytes(12)
    return nonce + AESGCM(conn.secret_key).encrypt(nonce, plaintext, name.encode("ascii"))


def _open(conn: Connection, name: str, envelope: bytes) -> bytes:
    try:
        return AESGCM(conn.secret_key).decrypt(envelope[:12], envelope[12:], name.encode("ascii"))
    except (InvalidTag, ValueError, TypeError):
        raise RuntimeError("主密钥不匹配或加密设置已损坏") from None


def initialize_settings(conn: Connection) -> None:
    if conn.execute("SELECT 1 FROM settings").fetchone() is None:
        conn.execute(
            "INSERT INTO settings (id, key_check, llm_base_url, llm_model, llm_timeout_seconds,"
            " proxy_enabled, proxy_url, extraction_prompt, rank_reference)"
            " VALUES (1, ?, '', '', 30, 0, '', ?, ?)",
            (_seal(conn, "key_check", KEY_CHECK), DEFAULT_PROMPT, DEFAULT_RANK_REFERENCE),
        )
    read_runtime_settings(conn)


def read_runtime_settings(conn: Connection) -> RuntimeSettings:
    """仅供服务端消费者逐项读取，避免整体序列化或日志输出。"""
    row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    if row is None or _open(conn, "key_check", row["key_check"]) != KEY_CHECK:
        raise RuntimeError("主密钥检查失败")
    data = {name: row[name] for name in SETTING_FIELDS}
    data["proxy_enabled"] = bool(data["proxy_enabled"])
    for name in SECRET_FIELDS:
        if data[name] is not None:
            data[name] = _open(conn, name, data[name]).decode("utf-8")
    return RuntimeSettings(**data)


def _masked(conn: Connection) -> dict[str, str | int | bool | None]:
    row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    result = {name: row[name] for name in SETTING_FIELDS if name not in SECRET_FIELDS}
    result["proxy_enabled"] = bool(result["proxy_enabled"])
    for name in SECRET_FIELDS:
        result[name] = MASK if row[name] is not None else None
    return result


def _setting_url(value: str, *, proxy: bool = False) -> str:
    if not value:
        return ""
    try:
        url = validate_outbound_url(value, schemes=("http", "socks5") if proxy else ("https",))
        if "?" in value or (proxy and url.split("://", 1)[1].rstrip("/").find("/") != -1):
            raise OutboundURLRejected("地址不得包含查询参数，代理地址不得包含路径")
    except OutboundURLRejected as exc:
        raise HTTPException(422, str(exc)) from None
    return url.rstrip("/")


@router.get("")
def get_settings(request: Request):
    with read_db(request) as conn:
        return _masked(conn)


@router.patch("")
def update_settings(patch: SettingsPatch, request: Request):
    data = patch.model_dump(exclude_unset=True)
    with write_db(request) as conn:
        for name in ("llm_base_url", "proxy_url"):
            if name in data:
                data[name] = _setting_url(data[name], proxy=name == "proxy_url")

        for name in SECRET_FIELDS:
            if data.get(name) == MASK:
                del data[name]
            elif data.get(name) is not None:
                data[name] = _seal(conn, name, data[name].encode("utf-8"))

        for name in SETTING_FIELDS:
            if name in data:
                conn.execute(f"UPDATE settings SET {name} = ? WHERE id = 1", (data[name],))
        return _masked(conn)


@router.post("/reset-defaults")
def reset_defaults(request: Request):
    with write_db(request) as conn:
        conn.execute(
            "UPDATE settings SET extraction_prompt = ?, rank_reference = ? WHERE id = 1",
            (DEFAULT_PROMPT, DEFAULT_RANK_REFERENCE),
        )
        return _masked(conn)


@router.post("/test-llm")
def check_llm(request: Request) -> Probe:
    with read_db(request) as conn:
        settings = read_runtime_settings(conn)
    if not settings.llm_base_url or not settings.llm_model:
        raise HTTPException(422, "请先保存模型地址和名称")
    return probe_llm(
        settings.llm_base_url,
        settings.llm_model,
        settings.llm_api_key,
        settings.llm_timeout_seconds,
    )


@router.post("/test-wikipedia")
def check_wikipedia(request: Request) -> Probe:
    with read_db(request) as conn:
        settings = read_runtime_settings(conn)
    proxy_url, proxy_auth = None, None
    if settings.proxy_enabled:
        proxy_url = settings.proxy_url
        if not proxy_url:
            raise HTTPException(422, "请先保存代理地址")
        if settings.proxy_username is not None or settings.proxy_password is not None:
            proxy_auth = (settings.proxy_username or "", settings.proxy_password or "")
    return probe_wikipedia(
        timeout=settings.llm_timeout_seconds, proxy_url=proxy_url, proxy_auth=proxy_auth
    )
