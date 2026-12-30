import asyncio
import ipaddress
import json
import re
from collections.abc import Collection
from contextlib import aclosing
from dataclasses import dataclass
from time import monotonic
from urllib.parse import urlsplit, urlunsplit

import httpx

HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
WIKIPEDIA_API = "https://zh.wikipedia.org/w/api.php"
MAX_PROBE_BYTES = 128 * 1024


class OutboundURLRejected(ValueError):
    pass


class GovernmentDomainRejected(OutboundURLRejected):
    pass


def validate_outbound_url(
    raw: str,
    *,
    schemes: Collection[str] = ("https",),
    allowed_hosts: Collection[str] | None = None,
    allowed_ports: Collection[int] | None = None,
) -> str:
    """统一规范化并校验每一跳，调用者应在构造网络请求前调用。"""
    invalid = OutboundURLRejected("地址格式不正确")
    if not raw or any(ch.isspace() or ord(ch) < 32 or ch in "\\\x7f" for ch in raw):
        raise invalid
    try:
        parts = urlsplit(raw)
        port = parts.port
        if (
            parts.scheme not in schemes
            or not parts.hostname
            or any(mark in parts.netloc for mark in ("@", "%", "[", "]"))
            or "#" in raw
            or port == 0
        ):
            raise invalid
        host = parts.hostname.encode("idna").decode("ascii").lower().removesuffix(".")
    except (UnicodeError, ValueError):
        raise invalid from None
    labels = host.split(".")
    if (
        len(host) > 253
        or len(labels) < 2
        or not all(HOST_LABEL.fullmatch(label) for label in labels)
    ):
        raise invalid
    if not labels[-1][0].isalpha():
        raise invalid
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if address is not None:
        raise invalid
    if labels[-1] == "gov" or (len(labels[-1]) == 2 and labels[-2] in {"gov", "gouv", "gob", "go"}):
        raise GovernmentDomainRejected("禁止请求政府域名")
    if allowed_hosts is not None and host not in allowed_hosts:
        raise OutboundURLRejected("来源域名未获批准")
    if (
        allowed_ports is not None
        and (port or (443 if parts.scheme == "https" else 80)) not in allowed_ports
    ):
        raise OutboundURLRejected("来源端口未获批准")
    authority = f"{host}:{port}" if port is not None else host
    return urlunsplit((parts.scheme, authority, parts.path, parts.query, ""))


@dataclass(frozen=True)
class Probe:
    ok: bool
    latency_ms: int
    detail: str


async def _probe(
    target: str,
    *,
    timeout: int,
    proxy: httpx.Proxy | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> Probe:
    start = monotonic()
    success = "连接成功"
    detail = success
    try:
        target = validate_outbound_url(target)
        async with (
            asyncio.timeout(timeout),
            httpx.AsyncClient(
                proxy=proxy,
                trust_env=False,
                follow_redirects=False,
                timeout=timeout,
                headers={"Accept-Encoding": "identity"},
            ) as client,
        ):
            if model is None:
                request = client.build_request(
                    "GET",
                    target,
                    params={
                        "action": "query",
                        "meta": "siteinfo",
                        "siprop": "general",
                        "format": "json",
                        "formatversion": "2",
                        "variant": "zh-hans",
                        "maxlag": "5",
                    },
                    headers={
                        "User-Agent": (
                            "Relationship-System/0.0.1 "
                            "(https://github.com/Jellywang2025/Relationship-System)"
                        ),
                    },
                )
            else:
                headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
                request = client.build_request(
                    "POST",
                    target,
                    headers=headers,
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": "Reply OK."}],
                        "max_tokens": 8,
                    },
                )
            async with aclosing(await client.send(request, stream=True)) as response:
                if response.is_redirect:
                    detail = "服务返回重定向，连接测试已停止"
                elif not response.is_success:
                    detail = f"服务返回 HTTP {response.status_code}"
                else:
                    if response.headers.get("content-encoding", "identity").lower() != "identity":
                        raise ValueError
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_PROBE_BYTES:
                            raise ValueError
                    result = json.loads(body)
                    expected = "query" if model is None else "choices"
                    if not isinstance(result, dict) or not result.get(expected):
                        detail = "返回内容与接口格式不符"
    except OutboundURLRejected as exc:
        detail = str(exc)
    except (TimeoutError, httpx.TimeoutException):
        detail = "连接超时"
    except (httpx.HTTPError, TypeError, ValueError, OSError):
        detail = "连接失败，请检查服务地址、认证信息和网络设置"
    return Probe(detail == success, round((monotonic() - start) * 1000), detail)


async def probe_llm(url: str, model: str, api_key: str | None, timeout: int) -> Probe:
    return await _probe(
        f"{url.rstrip('/')}/chat/completions", timeout=timeout, model=model, api_key=api_key
    )


async def probe_wikipedia(
    *, timeout: int, proxy_url: str | None = None, proxy_auth: tuple[str, str] | None = None
) -> Probe:
    proxy = None
    if proxy_url:
        try:
            validated = validate_outbound_url(proxy_url, schemes=("http", "socks5"))
            proxy = httpx.Proxy(validated, auth=proxy_auth)
        except (ValueError, httpx.HTTPError):
            return Probe(False, 0, "代理地址或认证信息无效")
    return await _probe(WIKIPEDIA_API, timeout=timeout, proxy=proxy)
