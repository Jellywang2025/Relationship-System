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
    actual_client = httpx.Client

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

    monkeypatch.setattr(outbound.httpx, "Client", offline_client)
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
