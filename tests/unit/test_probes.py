import asyncio
import json

import httpx
import pytest


@pytest.mark.parametrize(
    "host", ["GOV.CN.", "a.gov.cn", "abc.gov.cn。", "www.usa.gov", "127.0.0.1", "2130706433"]
)
def test_settings_rejects_unsafe_addresses_before_probing(instance, host):
    with instance.client() as client:
        assert instance.login(client).is_success
        assert (
            client.patch("/api/settings", json={"llm_base_url": f"https://{host}/v1"}).status_code
            == 422
        )


def test_offline_model_and_wiki_probes_use_separate_destinations(instance, monkeypatch):
    from backend import outbound

    requests = []
    proxy_options = []
    actual_client = httpx.AsyncClient

    def transport(request):
        requests.append(request)
        if request.url.host == "model.example.test":
            assert json.loads(request.content)["model"] == "fixture-model"
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        return httpx.Response(302, headers={"Location": "https://example.gov.cn"})

    def offline_client(**kwargs):
        proxy_options.append(kwargs.pop("proxy", None))
        assert kwargs["trust_env"] is False
        assert kwargs["follow_redirects"] is False
        return actual_client(transport=httpx.MockTransport(transport), **kwargs)

    monkeypatch.setattr(outbound.httpx, "AsyncClient", offline_client)
    with instance.client() as client:
        assert instance.login(client).is_success
        saved = client.patch(
            "/api/settings",
            json={
                "llm_base_url": "https://model.example.test/v1",
                "llm_api_key": "synthetic",
                "llm_model": "fixture-model",
                "proxy_enabled": True,
                "proxy_url": "http://proxy.example.test:8080",
            },
        )
        assert saved.is_success
        assert client.post("/api/settings/test-llm").json()["ok"] is True
        wiki = client.post("/api/settings/test-wikipedia").json()
        assert wiki["ok"] is False
        assert wiki["latency_ms"] >= 0

    assert [request.url.host for request in requests] == ["model.example.test", "zh.wikipedia.org"]
    assert "Authorization" not in requests[1].headers
    assert proxy_options[0] is None
    assert proxy_options[1] is not None


def test_switching_addresses_blocks_old_credentials_even_when_patch_preserves_them(
    instance, monkeypatch
):
    from backend import settings

    calls = []

    async def offline_probe(*args, **kwargs):
        calls.append(True)
        return settings.Probe(False, 0, "离线替身")

    monkeypatch.setattr(settings, "probe_llm", offline_probe)
    monkeypatch.setattr(settings, "probe_wikipedia", offline_probe)
    with instance.client() as client:
        assert instance.login(client).is_success
        assert client.patch(
            "/api/settings",
            json={
                "llm_base_url": "https://old.example.test/v1",
                "llm_model": "fixture-model",
                "llm_api_key": "fixture-key",
                "proxy_enabled": True,
                "proxy_url": "http://old-proxy.example.test:8080",
                "proxy_username": "fixture-user",
                "proxy_password": "fixture-password",
            },
        ).is_success
        changed = client.patch(
            "/api/settings",
            json={
                "llm_base_url": "https://new.example.test/v1",
                "llm_api_key": "****",
                "proxy_url": "http://new-proxy.example.test:8080",
            },
        )
        assert changed.is_success
        assert changed.json()["llm_api_key"] == "****"
        assert changed.json()["proxy_username"] == "****"
        assert changed.json()["proxy_password"] == "****"
        for path in ("test-llm", "test-wikipedia"):
            result = client.post(f"/api/settings/{path}")
            assert result.status_code == 422
            assert "重填" in result.json()["detail"]
        assert calls == []
        assert changed.json()["llm_credentials_need_update"] is True
        assert changed.json()["proxy_credentials_need_update"] is True

        with client.app.state.database.read() as conn:
            current = settings.read_runtime_settings(conn)
            assert current.llm_api_key is None
            assert current.proxy_username is None
            assert current.proxy_password is None

        rebound = client.patch(
            "/api/settings",
            json={
                "llm_api_key": None,
                "proxy_username": "current-user",
                "proxy_password": None,
            },
        )
        assert rebound.is_success
        assert rebound.json()["llm_credentials_need_update"] is False
        assert rebound.json()["proxy_credentials_need_update"] is False
        with client.app.state.database.read() as conn:
            assert settings.read_runtime_settings(conn).proxy_username == "current-user"


def test_probe_has_a_deadline_for_a_dripping_response(monkeypatch):
    from backend import outbound

    class SlowAsyncBody(httpx.AsyncByteStream):
        async def __aiter__(self):
            for _ in range(12):
                await asyncio.sleep(0.25)
                yield b" "

    async_client = httpx.AsyncClient
    monkeypatch.setattr(
        outbound.httpx,
        "AsyncClient",
        lambda **kwargs: async_client(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, stream=SlowAsyncBody())),
            **kwargs,
        ),
    )

    result = asyncio.run(outbound.probe_llm("https://model.example.test/v1", "fixture", None, 1))
    assert result.ok is False
    assert result.detail == "连接超时"
    assert result.latency_ms < 2400
