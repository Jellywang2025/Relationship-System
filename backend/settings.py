import json
import secrets
from dataclasses import dataclass, field, fields
from typing import Annotated, Literal

import httpx
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.db import Connection, read_db, write_db
from backend.outbound import (
    OutboundURLRejected,
    Probe,
    probe_llm,
    probe_wikipedia,
    validate_outbound_url,
)
from backend.rank_reference import DEFAULT_RANK_REFERENCE, effective_rank_reference

DEFAULT_PROMPT = (
    "从给定公开原文抽取人物基本信息、任职和学习经历、同期兼职及相关证据。"
    "保留原文、原单位名称和日期精度。无依据的字段留空，不把未知结束时间当作至今。"
    "借调与正式任职、学习与培训分别记录。职务和服务对象分开，附原文摘录。"
    "按指定 JSON 结构输出。"
)
MASK = "****"
SECRET_ADDRESSES = {
    "llm_api_key": "llm_base_url",
    "proxy_username": "proxy_url",
    "proxy_password": "proxy_url",
}
REBIND_FLAGS = {"llm_credentials_need_update", "proxy_credentials_need_update"}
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
    llm_credentials_need_update: bool = False
    proxy_credentials_need_update: bool = False


SETTING_FIELDS = tuple(
    item.name for item in fields(RuntimeSettings) if item.name not in REBIND_FLAGS
)
ShortText = Annotated[str, Field(max_length=1024)]
ADDRESS_LIMIT = 1024
# 旧版本可保存经 IDNA 和 UTF-8 百分号编码扩长的地址。
AddressText = Annotated[str, Field(max_length=ADDRESS_LIMIT * 12)]
AddressField = Literal["llm_base_url", "proxy_url"]


class SettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    llm_base_url: AddressText = ""
    llm_model: ShortText = ""
    llm_timeout_seconds: int = Field(default=30, ge=1, le=120)
    llm_api_key: ShortText | None = Field(default=None, repr=False)
    proxy_enabled: bool = False
    proxy_url: AddressText = ""
    proxy_username: ShortText | None = Field(default=None, repr=False)
    proxy_password: ShortText | None = Field(default=None, repr=False)
    extraction_prompt: str = Field(default=DEFAULT_PROMPT, min_length=1, max_length=64_000)
    rank_reference: str = Field(default=DEFAULT_RANK_REFERENCE, max_length=64_000)
    expected_addresses: dict[AddressField, AddressText] = Field(default_factory=dict)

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


def _runtime_from_row(conn: Connection, row) -> RuntimeSettings:
    if row is None or _open(conn, "key_check", row["key_check"]) != KEY_CHECK:
        raise RuntimeError("主密钥检查失败")
    data = {name: row[name] for name in SETTING_FIELDS}
    data["rank_reference"] = effective_rank_reference(data["rank_reference"])
    data["proxy_enabled"] = bool(data["proxy_enabled"])
    stale_addresses = set()
    try:
        for address_field in ("llm_base_url", "proxy_url"):
            active_address = data[address_field]
            if _setting_url(active_address, proxy=address_field == "proxy_url") != active_address:
                raise ValueError
        for name, address_field in SECRET_ADDRESSES.items():
            envelope = data[name]
            data[name] = None
            if envelope is None:
                continue
            if len(envelope) > 32 * 1024:
                raise ValueError
            stored = json.loads(_open(conn, name, envelope))
            if not isinstance(stored, dict) or set(stored) != {"address", "value"}:
                raise ValueError
            binding, value = stored["address"], stored["value"]
            if not isinstance(binding, str) or not isinstance(value, str) or not value:
                raise ValueError
            if _setting_url(binding, proxy=address_field == "proxy_url") != binding:
                raise ValueError
            if binding and binding == data[address_field]:
                data[name] = value
            else:
                stale_addresses.add(address_field)
    except (ValueError, TypeError, httpx.InvalidURL):
        raise RuntimeError("保存的凭据或地址绑定已损坏") from None
    proxy_needs_update = "proxy_url" in stale_addresses
    if proxy_needs_update:
        data["proxy_username"] = data["proxy_password"] = None
    return RuntimeSettings(
        **data,
        llm_credentials_need_update="llm_base_url" in stale_addresses,
        proxy_credentials_need_update=proxy_needs_update,
    )


def read_runtime_settings(conn: Connection) -> RuntimeSettings:
    """仅供服务端逐项读取。凭据只随仍匹配的服务地址返回。"""
    return _runtime_from_row(conn, conn.execute("SELECT * FROM settings WHERE id = 1").fetchone())


def _masked(conn: Connection) -> dict[str, str | int | bool | None]:
    row = conn.execute("SELECT * FROM settings WHERE id = 1").fetchone()
    runtime = _runtime_from_row(conn, row)
    result = {name: row[name] for name in SETTING_FIELDS if name not in SECRET_ADDRESSES}
    result["rank_reference"] = runtime.rank_reference
    result["proxy_enabled"] = bool(result["proxy_enabled"])
    for name in SECRET_ADDRESSES:
        result[name] = MASK if row[name] is not None else None
    result["llm_credentials_need_update"] = runtime.llm_credentials_need_update
    result["proxy_credentials_need_update"] = runtime.proxy_credentials_need_update
    return result


def _setting_url(value: str, *, proxy: bool = False) -> str:
    if not value:
        return ""
    url = validate_outbound_url(value, schemes=("http", "socks5") if proxy else ("https",))
    parsed = httpx.URL(url)
    if "?" in value or (proxy and parsed.path != "/"):
        raise OutboundURLRejected("地址不得包含查询参数，代理地址不得包含路径")
    return str(parsed).rstrip("/")


def _checked_address(name: str, value: str) -> str:
    try:
        return _setting_url(value, proxy=name == "proxy_url")
    except OutboundURLRejected as exc:
        raise HTTPException(422, str(exc)) from None
    except httpx.InvalidURL:
        raise HTTPException(422, "地址格式不正确") from None


@router.get("")
def get_settings(request: Request):
    with read_db(request) as conn:
        return _masked(conn)


@router.patch("")
def update_settings(patch: SettingsPatch, request: Request):
    data = patch.model_dump(exclude_unset=True, exclude={"expected_addresses"})
    expected = {
        address: _checked_address(address, value)
        for address, value in patch.expected_addresses.items()
    }
    with write_db(request) as conn:
        row = conn.execute("SELECT llm_base_url, proxy_url FROM settings WHERE id = 1").fetchone()
        for address_field, seen in expected.items():
            if seen != row[address_field]:
                raise HTTPException(409, "服务地址已被修改，请刷新设置后重填凭据")
        for name in ("llm_base_url", "proxy_url"):
            if name in data:
                raw = data[name]
                address = _checked_address(name, raw)
                if address != row[name] and max(len(raw), len(address)) > ADDRESS_LIMIT:
                    raise HTTPException(422, "服务地址在规范化前后均不得超过 1024 个字符")
                data[name] = address

        for name, address_field in SECRET_ADDRESSES.items():
            if data.get(name) == MASK:
                del data[name]
            elif data.get(name) is not None:
                binding = data.get(address_field, expected.get(address_field))
                if binding is None:
                    raise HTTPException(409, "请刷新设置并确认凭据对应的服务地址")
                payload = json.dumps({"address": binding, "value": data[name]}, ensure_ascii=False)
                data[name] = _seal(conn, name, payload.encode("utf-8"))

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


def _runtime_for_request(request: Request) -> RuntimeSettings:
    with read_db(request) as conn:
        return read_runtime_settings(conn)


@router.post("/test-llm")
async def check_llm(settings: Annotated[RuntimeSettings, Depends(_runtime_for_request)]) -> Probe:
    if settings.llm_credentials_need_update:
        raise HTTPException(422, "模型地址已变更，请重填或清除已保存的 API Key")
    if not settings.llm_base_url or not settings.llm_model:
        raise HTTPException(422, "请先保存模型地址和名称")
    return await probe_llm(
        settings.llm_base_url,
        settings.llm_model,
        settings.llm_api_key,
        settings.llm_timeout_seconds,
    )


@router.post("/test-wikipedia")
async def check_wikipedia(
    settings: Annotated[RuntimeSettings, Depends(_runtime_for_request)],
) -> Probe:
    proxy_url, proxy_auth = None, None
    if settings.proxy_enabled:
        if settings.proxy_credentials_need_update:
            raise HTTPException(422, "代理地址已变更，请重填或清除已保存的代理凭据")
        proxy_url = settings.proxy_url
        if not proxy_url:
            raise HTTPException(422, "请先保存代理地址")
        if settings.proxy_username is not None or settings.proxy_password is not None:
            proxy_auth = (settings.proxy_username or "", settings.proxy_password or "")
    return await probe_wikipedia(
        timeout=settings.llm_timeout_seconds, proxy_url=proxy_url, proxy_auth=proxy_auth
    )
