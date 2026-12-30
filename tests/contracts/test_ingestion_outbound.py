"""Spec AC-02 私有研判零外发及 AC-03 政府域发包前与逐跳阻断。"""

import json
import secrets
import socket
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from importlib import import_module

import httpx
import pytest

TASKS = "/api/ingestion/tasks"
MODEL_URL = "https://model.example.test/v1"
WIKI_ARTICLE = "https://zh.wikipedia.org/wiki/合成履历"
WIKI_NEXT = "/w/api.php?action=query&titles=FixtureRedirect&format=json&formatversion=2"


@dataclass
class OfflineEgress:
    requests: list[httpx.Request] = field(default_factory=list, repr=False)
    respond: Callable[[httpx.Request], httpx.Response] | None = None

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.respond is None:
            pytest.fail("应在发包前拒绝，HTTP 传输层却收到请求", pytrace=False)
        return self.respond(request)


@pytest.fixture
def offline_egress(monkeypatch):
    egress = OfflineEgress()
    transport = httpx.MockTransport(egress.handle)

    def send(_transport, request):
        return transport.handle_request(request)

    async def async_send(_transport, request):
        return await transport.handle_async_request(request)

    # 保持应用的客户端、重定向决策、请求构造及显式代理配置，替换最终传输。
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", send)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", async_send)

    attempts = []

    def block_dns(*args, **kwargs):
        attempts.append("DNS")
        pytest.fail("离线契约拦截了实际 DNS 调用", pytrace=False)

    for name in ("getaddrinfo", "gethostbyname", "gethostbyname_ex"):
        monkeypatch.setattr(socket, name, block_dns)

    # Windows 的事件循环用 socketpair 自建回环唤醒通道。
    # 仅允许该标准库调用内部的连接，应用的直连和回环代理均不能联网。
    socketpair = socket.socketpair
    creating_pair = ContextVar("creating_pair", default=False)

    def local_pair(*args, **kwargs):
        token = creating_pair.set(True)
        try:
            return socketpair(*args, **kwargs)
        finally:
            creating_pair.reset(token)

    def guarded_network_call(operation, kind):
        def guarded(sock, *args, **kwargs):
            if sock.family in (socket.AF_INET, socket.AF_INET6) and not creating_pair.get():
                attempts.append(kind)
                pytest.fail(f"离线契约拦截了实际 {kind} 调用", pytrace=False)
            return operation(sock, *args, **kwargs)

        return guarded

    monkeypatch.setattr(socket, "socketpair", local_pair)
    for name, kind in (("connect", "TCP"), ("connect_ex", "TCP"), ("sendto", "UDP")):
        guarded = guarded_network_call(getattr(socket.socket, name), kind)
        monkeypatch.setattr(socket.socket, name, guarded)

    yield egress
    assert attempts == [], "应用必须在实际 DNS、TCP 或代理外发前作出拒绝"


@pytest.fixture
def ingestion_client(instance, offline_egress):
    with instance.client() as client:
        assert instance.login(client).status_code == 200, "无法登录隔离应用"
        yield client


def post_json(client, path, payload):
    response = client.post(path, json=payload)
    assert response.status_code != 404, f"缺少公开入口 POST {path}"
    assert response.is_success, f"POST {path} 应成功，实际 HTTP {response.status_code}"
    return response.json()


def run_queue_step(client):
    try:
        ingestion = import_module("backend.ingestion")
    except ModuleNotFoundError as error:
        if error.name != "backend.ingestion":
            raise
        pytest.fail("缺少约定的生产队列入口 backend.ingestion.process_next", pytrace=False)

    process_next = getattr(ingestion, "process_next", None)
    assert callable(process_next), "缺少约定的生产队列入口 backend.ingestion.process_next"
    return process_next(client.app)


def process_task(client, task):
    task_id = task.get("id")
    assert task_id, "采集入队响应缺少任务 id"
    assert run_queue_step(client) is True, "生产队列未处理已经入队的采集任务"
    response = client.get(f"{TASKS}/{task_id}")
    assert response.is_success, f"GET {TASKS}/{{id}} 应可读取任务，实际 HTTP {response.status_code}"
    return response.json()


def enable_proxy(client):
    response = client.patch(
        "/api/settings",
        json={"proxy_enabled": True, "proxy_url": "http://proxy.example.test:8080"},
    )
    assert response.is_success, "无法配置离线维基代理地址"


def assert_government_rejection(message):
    explicit = isinstance(message, str) and ("政府" in message or "gov.cn" in message.lower())
    assert explicit, "公开响应应明确说明政府域合规拒绝"


def test_offline_transport_records_approved_proxied_wikipedia_request(
    ingestion_client, offline_egress
):
    enable_proxy(ingestion_client)
    offline_egress.respond = lambda _: httpx.Response(200, json={"query": {"general": {}}})

    response = ingestion_client.post("/api/settings/test-wikipedia")

    assert response.is_success and response.json().get("ok") is True, "离线维基探针应成功"
    recorded = [(request.method, request.url.host) for request in offline_egress.requests]
    assert recorded == [("GET", "zh.wikipedia.org")], "离线传输必须实际记录获准请求"


@pytest.mark.parametrize(
    ("host", "with_proxy"),
    [("gov.cn", False), ("fixture.gov.cn", True), ("A.B.GOV.CN.", True)],
    ids=["root", "subdomain-with-proxy", "normalized-subdomain-with-proxy"],
)
def test_ac03_gov_url_is_rejected_before_enqueue_and_transport(
    ingestion_client, offline_egress, host, with_proxy
):
    if with_proxy:
        enable_proxy(ingestion_client)

    response = ingestion_client.post(TASKS, json={"url": f"https://{host}/synthetic-career"})

    assert response.status_code != 404, f"缺少公开入口 POST {TASKS}"
    assert 400 <= response.status_code < 500, "政府域 URL 应在入队前明确拒绝"
    assert_government_rejection(response.json().get("detail"))
    assert run_queue_step(ingestion_client) is False, "合规拒绝的任务不应留在队列中"
    assert not offline_egress.requests, "政府域 URL 不得进入任何 HTTP 或代理传输"


@pytest.mark.parametrize(
    ("allowed_hop", "blocked_location"),
    [
        (False, "https://gov.cn/synthetic-career"),
        (True, "//A.B.GOV.CN./synthetic-career"),
    ],
    ids=["first-hop-root", "second-hop-normalized-subdomain"],
)
def test_ac03_redirect_rechecks_government_domain_on_each_hop(
    ingestion_client, offline_egress, allowed_hop, blocked_location
):
    enable_proxy(ingestion_client)
    locations = [WIKI_NEXT, blocked_location] if allowed_hop else [blocked_location]

    def wiki_redirect(request):
        visit = len(offline_egress.requests) - 1
        if request.url.host != "zh.wikipedia.org" or visit >= len(locations):
            pytest.fail("重定向发出了超出批准维基跳数或来源的请求", pytrace=False)
        assert request.method == "GET", "采集应以 GET 请求读取批准来源"
        if visit == 1:
            # 收到这一跳才能区分逐跳守卫与一律拒绝重定向。
            reached = (
                request.url.path == "/w/api.php"
                and request.url.params.get("titles") == "FixtureRedirect"
            )
            assert reached, "第二个请求必须实际访问获准的重定向地址"
        return httpx.Response(302, headers={"Location": locations[visit]})

    offline_egress.respond = wiki_redirect
    task = post_json(ingestion_client, TASKS, {"url": WIKI_ARTICLE})
    result = process_task(ingestion_client, task)

    assert len(offline_egress.requests) == len(locations), (
        "应实际访问所有获准跳点并停止在政府域之前"
    )
    assert result.get("status") == "failed", "合规拒绝应反映在公开任务状态中"
    assert_government_rejection(result.get("error_message"))


def test_ac02_paste_for_existing_profile_sends_public_text_without_private_research(
    ingestion_client, offline_egress
):
    public_text = "合成履历：仿真人物甲于2022年3月至2024年7月任沙盘资料室资料员。"
    markers = {
        label: f"private-{label}-{secrets.token_hex(16)}"
        for label in ("family", "business", "tag", "topic", "note", "relation")
    }
    person = post_json(
        ingestion_client,
        "/api/officials",
        {
            "name": "仿真人物甲",
            "family_notes": markers["family"],
            "business_notes": markers["business"],
            "tags": [markers["tag"]],
            "topics": [markers["topic"]],
        },
    )
    person_id = person["id"]
    other = post_json(ingestion_client, "/api/officials", {"name": "仿真人物乙"})
    note = post_json(
        ingestion_client, f"/api/officials/{person_id}/notes", {"content_md": markers["note"]}
    )
    relation = post_json(
        ingestion_client,
        "/api/manual-relations",
        {
            "official_a_id": person_id,
            "official_b_id": other["id"],
            "status": "confirmed",
            "note": markers["relation"],
        },
    )
    stored = ingestion_client.get(f"/api/officials/{person_id}")
    assert stored.is_success, "无法从公开档案入口回读私有字段"
    stored_profile = json.dumps(stored.json(), ensure_ascii=False)
    missing = [
        label
        for label in ("family", "business", "tag", "topic")
        if markers[label] not in stored_profile
    ]
    assert not missing, f"私有档案哨兵未写入 {missing}"
    assert note.get("content_md") == markers["note"], "研判笔记哨兵未写入"
    assert relation.get("note") == markers["relation"], "人工关系哨兵未写入"
    markers.update({"note-id": note["id"], "relation-id": relation["id"]})

    response = ingestion_client.patch(
        "/api/settings",
        json={
            "llm_base_url": MODEL_URL,
            "llm_model": "fixture-model",
            "llm_api_key": secrets.token_urlsafe(24),
        },
    )
    assert response.is_success, "无法配置离线抽取模型"
    assert not offline_egress.requests, "保存私有资料与模型设置不能触发外发"

    def model_reply(request):
        expected = request.method == "POST" and request.url == httpx.URL(
            f"{MODEL_URL}/chat/completions"
        )
        assert expected, "粘贴抽取只应把请求送给已配置的离线模型入口"
        # 空对象故意不符合抽取 Schema，后续如有纠错也必须经过同一检查。
        return httpx.Response(
            200, json={"choices": [{"message": {"role": "assistant", "content": "{}"}}]}
        )

    offline_egress.respond = model_reply
    task = post_json(
        ingestion_client, TASKS, {"official_id": person_id, "input_raw_text": public_text}
    )
    process_task(ingestion_client, task)

    assert 1 <= len(offline_egress.requests) <= 2, "应发起抽取，纠错至多一次"
    for index, request in enumerate(offline_egress.requests):
        body = json.dumps(json.loads(request.content), ensure_ascii=False)
        headers = str(request.headers.raw)
        leaked = [label for label, marker in markers.items() if marker in body or marker in headers]
        assert not leaked, f"第 {index + 1} 次模型请求包含私有字段 {leaked}"
        if index == 0:
            has_public_text = public_text in body
            assert has_public_text, "首个模型请求必须实际包含提交的公开履历原文"
