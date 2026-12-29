import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from time import monotonic, sleep
from typing import TypeGuard
from urllib.parse import parse_qs, quote, unquote, urljoin, urlsplit

import httpx

from backend.outbound import (
    WIKIPEDIA_API,
    GovernmentDomainRejected,
    OutboundURLRejected,
    validate_outbound_url,
)
from backend.settings import RuntimeSettings

WIKI_HOST = "zh.wikipedia.org"
BAIKE_HOST = "baike.baidu.com"
USER_AGENT = "Relationship-System/0.0.1 (https://github.com/Jellywang2025/Relationship-System)"
WIKI_DEFAULTS = {
    "format": "json",
    "formatversion": "2",
    "variant": "zh-hans",
    "uselang": "zh",
    "maxlag": "5",
}
MAX_BODY = 2_000_000
MAX_TEXT = 100_000
MAX_CANDIDATES = 12
RISK_STATUS = {403, 412, 429}
RISK_MARKER = re.compile(
    r"<title[^>]*>[^<]*(?:验证|安全校验|访问受限)|id=['\"](?:verify|captcha)", re.I
)


class CollectionError(Exception):
    pass


class WikipediaBackoff(CollectionError):
    def __init__(self, retry_after: str | None):
        super().__init__("维基百科暂时限流，其他来源可继续处理")
        seconds = 5.0
        if retry_after:
            try:
                if retry_after.isdecimal() and len(retry_after) <= 10:
                    seconds = float(retry_after)
                else:
                    until = parsedate_to_datetime(retry_after)
                    seconds = (
                        until.replace(tzinfo=until.tzinfo or UTC) - datetime.now(UTC)
                    ).total_seconds()
            except (TypeError, ValueError, OverflowError):
                pass
        self.seconds = max(1.0, seconds)


@dataclass(frozen=True)
class Source:
    source_type: str
    source_url: str
    raw_text: str
    external_id: str | None = None


@dataclass(frozen=True)
class CollectionResult:
    source: Source | None = None
    candidates: list[dict[str, str]] = field(default_factory=list)
    paste_url: str | None = None


class Pace:
    """单个队列消费者共用请求间隔，涵盖各来源、跳转与纠错。"""

    def __init__(self, interval: float):
        self.interval = interval
        self.next_request = 0.0

    def before_request(self) -> None:
        sleep(max(0.0, self.next_request - monotonic()))
        self.next_request = monotonic() + self.interval


def article_url(host: str, title: str) -> str:
    segment = "wiki" if host == WIKI_HOST else "item"
    return f"https://{host}/{segment}/{quote(title, safe='')}"


def source_target(raw: str, *, host: str | None = None, redirect: bool = False) -> str:
    target = validate_outbound_url(raw, allowed_ports=(443,))
    parts = urlsplit(target)
    path = unquote(parts.path)
    if (
        path.startswith(("/wiki/", "/item/"))
        and len(path.split("/", 2)[2]) > 0
        and not any(component in {".", ".."} for component in path.split("/"))
        and not any(ord(char) < 32 or char in "\\\x7f" for char in path)
    ):
        expected = "/wiki/" if parts.hostname == WIKI_HOST else "/item/"
        if parts.hostname in {WIKI_HOST, BAIKE_HOST} and path.startswith(expected):
            if parts.query:
                raise OutboundURLRejected("词条链接请去掉查询参数")
            if host is None or parts.hostname == host:
                return target
    if (
        host == WIKI_HOST
        and parts.hostname == host
        and redirect
        and parts.path == "/w/api.php"
        and parse_qs(parts.query).get("action") in (["query"], ["parse"])
    ):
        return target
    raise OutboundURLRejected("仅支持获准的维基百科及百度百科词条地址")


def proxy_for(settings: RuntimeSettings) -> httpx.Proxy | None:
    if not settings.proxy_enabled:
        return None
    if settings.proxy_credentials_need_update:
        raise CollectionError("维基代理地址已变更，请重新填写或清除代理凭据")
    if not settings.proxy_url:
        raise CollectionError("请配置维基代理地址")
    proxy_url = validate_outbound_url(settings.proxy_url, schemes=("http", "socks5"))
    auth = None
    if settings.proxy_username is not None or settings.proxy_password is not None:
        auth = (settings.proxy_username or "", settings.proxy_password or "")
    return httpx.Proxy(proxy_url, auth=auth)


def read_body(response: httpx.Response, timeout: int) -> bytes:
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise CollectionError("服务返回了不支持的内容编码")
    body = bytearray()
    deadline = monotonic() + timeout
    for chunk in response.iter_bytes():
        if len(body) + len(chunk) > MAX_BODY or monotonic() > deadline:
            raise CollectionError("服务响应过大或读取超时")
        body.extend(chunk)
    return bytes(body)


def source_get(
    client: httpx.Client, raw: str, host: str, pace: Pace, timeout: int
) -> tuple[bytes, str, str | None] | None:
    target = source_target(raw, host=host, redirect=True)
    visited = set()
    for _ in range(4):
        if target in visited:
            break
        visited.add(target)
        pace.before_request()
        with client.stream("GET", target) as response:
            retry_after = response.headers.get("retry-after")
            if host == WIKI_HOST and response.status_code in {429, 503}:
                raise WikipediaBackoff(retry_after)
            if host == BAIKE_HOST and response.status_code in RISK_STATUS | {404, 410}:
                return None
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    break
                candidate = urljoin(target, location)
                # 政府域拒绝保留为显式合规错误，百度风控进入人工录入。
                try:
                    target = source_target(candidate, host=host, redirect=True)
                except GovernmentDomainRejected:
                    raise
                except OutboundURLRejected:
                    if host == BAIKE_HOST:
                        return None
                    raise
                continue
            if not response.is_success:
                if host == BAIKE_HOST:
                    return None
                raise CollectionError(f"维基百科返回 HTTP {response.status_code}")
            return read_body(response, timeout), target, retry_after
    if host == BAIKE_HOST:
        return None
    raise CollectionError("来源重定向未完成")


class BaikeText(HTMLParser):
    """仅提取词条正文容器，排除导航、脚本和样式。"""

    void_tags = {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
    blocks = {"p", "div", "li", "h1", "h2", "h3", "h4", "br", "section"}
    excluded = {"script", "style", "nav", "footer", "aside", "noscript", "button"}
    sections = {"lemma-summary", "lemmaWgt-lemmaSummary", "main-content", "lemma-main", "para"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, bool, bool]] = []
        self.chunks: list[str] = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        parent_active, parent_hidden = self.stack[-1][1:] if self.stack else (False, False)
        classes = set((attributes.get("class") or "").split())
        active = (
            parent_active
            or any(name in self.sections or name.startswith("para_") for name in classes)
            or (attributes.get("id") in self.sections)
        )
        hidden = parent_hidden or tag in self.excluded
        if active and not hidden and tag in self.blocks:
            self.chunks.append("\n")
        if tag not in self.void_tags:
            if len(self.stack) >= 128:
                raise ValueError("词条正文结构异常")
            self.stack.append((tag, active, hidden))

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                _, active, hidden = self.stack[index]
                del self.stack[index:]
                if active and not hidden and tag in self.blocks:
                    self.chunks.append("\n")
                return

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in self.void_tags:
            self.handle_endtag(tag)

    def handle_data(self, data):
        if self.stack and self.stack[-1][1] and not self.stack[-1][2]:
            self.chunks.append(data)


def fetch_baike(settings: RuntimeSettings, pace: Pace, url: str) -> CollectionResult:
    with httpx.Client(
        trust_env=False,
        follow_redirects=False,
        timeout=settings.llm_timeout_seconds,
        headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
    ) as client:
        result = source_get(client, url, BAIKE_HOST, pace, settings.llm_timeout_seconds)
    if result is not None:
        body, final_url, _ = result
        html = body.decode("utf-8", errors="replace")
        if not RISK_MARKER.search(html):
            parser = BaikeText()
            try:
                parser.feed(html)
                parser.close()
            except ValueError:
                return CollectionResult(paste_url=url)
            raw = "\n".join(
                line.strip() for line in "".join(parser.chunks).splitlines() if line.strip()
            )
            if raw:
                if len(raw) > MAX_TEXT:
                    raise CollectionError("词条正文过长，请粘贴要核对的履历段落")
                return CollectionResult(source=Source("baidu_baike", final_url, raw))
    return CollectionResult(paste_url=url)


def wiki_result(client: httpx.Client, pace: Pace, timeout: int, **params: str) -> dict:
    query = str(httpx.QueryParams({**WIKI_DEFAULTS, **params}))
    result = source_get(client, f"{WIKIPEDIA_API}?{query}", WIKI_HOST, pace, timeout)
    if result is None:
        raise CollectionError("维基百科未返回词条")
    payload = json.loads(result[0])
    if not isinstance(payload, dict):
        raise CollectionError("维基百科返回的词条格式不正确")
    error = payload.get("error")
    if isinstance(error, dict) and error.get("code") in {"maxlag", "ratelimited"}:
        raise WikipediaBackoff(result[2])
    if error:
        raise CollectionError("维基百科暂时无法查询，请稍后重试")
    return payload


def wiki_pages(client: httpx.Client, pace: Pace, timeout: int, **params: str) -> list[dict]:
    payload = wiki_result(client, pace, timeout, action="query", **params)
    pages = payload.get("query", {}).get("pages")
    if not isinstance(pages, list) or not pages or not all(isinstance(p, dict) for p in pages):
        raise CollectionError("维基百科返回的词条格式不正确")
    return pages


def wiki_link_title(value: object) -> TypeGuard[str]:
    return (
        isinstance(value, str)
        and 0 < len(value) <= 256
        and not any(char in value for char in ("|", "#", "\r", "\n", "\x00"))
    )


def hint_score(hint: str | None, *fields: object) -> int:
    terms = [
        re.sub(r"^([12]\d{3})年(?:生|出生)?$", r"\1", term)
        for term in re.split(r"[\s,，、/；;]+", (hint or "").casefold())
    ]
    evidence = " ".join(str(field) for field in fields if field is not None).casefold()
    return sum(term in evidence for term in terms if term)


class DisambiguationList(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.seen_link: list[bool] = []
        self.titles: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "li":
            self.seen_link.append(False)
        if tag != "a" or not self.seen_link or self.seen_link[-1]:
            return
        self.seen_link[-1] = True
        href = dict(attrs).get("href") or ""
        if not href.startswith("/wiki/"):
            return
        title = unquote(href.removeprefix("/wiki/")).replace("_", " ")
        if ":" not in title and "?" not in title and wiki_link_title(title):
            self.titles.append(title)

    def handle_endtag(self, tag):
        if tag == "li" and self.seen_link:
            self.seen_link.pop()

    def handle_data(self, data):
        if self.seen_link and any(char.isalnum() for char in data):
            self.seen_link[-1] = True


def wiki_choices(
    page: dict, client: httpx.Client, pace: Pace, timeout: int, hint: str | None
) -> list[dict[str, str]]:
    result = wiki_result(client, pace, timeout, action="parse", page=page["title"], prop="text")
    parser = DisambiguationList()
    parser.feed(result["parse"]["text"])
    parser.close()
    titles = list(dict.fromkeys(parser.titles))[:20]
    if not titles:
        return []
    pages = wiki_pages(
        client,
        pace,
        timeout,
        titles="|".join(titles),
        prop="extracts|pageprops",
        exintro="1",
        explaintext="1",
        exsentences="1",
        exlimit=str(len(titles)),
    )
    candidates = [
        {
            "title": p["title"],
            "summary": str(p.get("extract", ""))[:240],
            "url": article_url(WIKI_HOST, p["title"]),
        }
        for p in pages
        if not p.get("missing")
        and wiki_link_title(p.get("title"))
        and "disambiguation" not in p.get("pageprops", {})
    ]
    return sorted(
        candidates,
        key=lambda item: -hint_score(hint, item["title"], item["summary"]),
    )[:MAX_CANDIDATES]


def collect(
    settings: RuntimeSettings,
    pace: Pace,
    name: str | None,
    url: str | None,
    hint: str | None = None,
) -> CollectionResult:
    if url:
        target = source_target(url)
        parts = urlsplit(target)
        if parts.hostname == BAIKE_HOST:
            return fetch_baike(settings, pace, target)
        title = unquote(parts.path.removeprefix("/wiki/")).replace("_", " ")
    else:
        title = name or ""
    if not wiki_link_title(title):
        raise CollectionError("姓名或维基条目标题不正确")
    timeout = settings.llm_timeout_seconds
    with httpx.Client(
        trust_env=False,
        follow_redirects=False,
        proxy=proxy_for(settings),
        timeout=timeout,
        headers={"User-Agent": USER_AGENT, "Accept-Encoding": "identity"},
    ) as client:
        page = wiki_pages(
            client,
            pace,
            timeout,
            titles=title,
            redirects="1",
            converttitles="1",
            prop="extracts|pageprops",
            explaintext="1",
        )[0]
        if not page.get("missing"):
            props = page.get("pageprops", {})
            if "disambiguation" in props:
                choices = wiki_choices(page, client, pace, timeout, hint)
                if not choices:
                    raise CollectionError("未找到可选的维基人物条目，请提交原文")
                return CollectionResult(candidates=choices)
            text, canonical = page.get("extract"), page.get("title")
            if not isinstance(text, str) or not text.strip() or not wiki_link_title(canonical):
                raise CollectionError("维基词条未返回可解析原文，请提交原文")
            if len(text) > MAX_TEXT:
                raise CollectionError("词条正文过长，请粘贴要核对的履历段落")
            code = props.get("wikibase_item")
            code = code if isinstance(code, str) and re.fullmatch(r"Q[1-9]\d*", code) else None
            return CollectionResult(
                source=Source("wikipedia", article_url(WIKI_HOST, canonical), text, code)
            )
    if url:
        raise CollectionError("维基条目不存在，请检查链接或提交原文")
    return fetch_baike(settings, pace, article_url(BAIKE_HOST, title))
