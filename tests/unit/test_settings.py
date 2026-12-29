import base64
import json
import secrets
import sqlite3
from contextlib import closing

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def test_settings_address_limit_and_legacy_roundtrip(instance):
    suffix = "a" * 1002
    raw = "https://例子.example/" + suffix
    legacy = "https://xn--fsqu00a.example/" + suffix
    path = "/api/settings"
    with instance.client() as client:
        assert instance.login(client).is_success
        assert client.patch(path, json={"llm_model": "original"}).is_success
        rejected = client.patch(path, json={"llm_base_url": raw, "llm_model": "changed"})
        assert (rejected.status_code, client.get(path).json()["llm_model"]) == (422, "original")
        limit = "https://xn--fsqu00a.example/" + "a" * 996
        assert len(limit) == 1024
        assert client.patch(path, json={"llm_base_url": limit}).is_success
        with client.app.state.database.write() as conn:
            conn.execute("UPDATE settings SET llm_base_url=?", (legacy,))
        assert client.get(path).json()["llm_base_url"] == legacy
        assert client.patch(
            path, json={"llm_base_url": legacy, "expected_addresses": {"llm_base_url": legacy}}
        ).is_success
        updated = client.patch(
            path,
            json={
                "llm_base_url": "https://model.example.test/v1",
                "expected_addresses": {"llm_base_url": legacy},
            },
        )
        assert updated.is_success
        assert updated.json()["llm_base_url"] == "https://model.example.test/v1"


def test_credentials_interoperate_and_use_independent_nonces(instance, monkeypatch):
    secret = secrets.token_urlsafe(32)
    with instance.client() as client:
        assert instance.login(client).is_success
        saved = client.patch(
            "/api/settings",
            json={
                "llm_base_url": "https://model.example.test/v1",
                "llm_api_key": secret,
                "proxy_url": "socks5://proxy.example.test:1080",
                "proxy_password": secret,
            },
        )
        assert saved.is_success
        assert saved.json()["llm_api_key"] == "****"
        with closing(sqlite3.connect(instance.path)) as disk:
            before = disk.execute("SELECT llm_api_key, proxy_password FROM settings").fetchone()
        assert before is not None
        assert before[0][:12] != before[1][:12]
        bindings = {
            "llm_api_key": "https://model.example.test/v1",
            "proxy_password": "socks5://proxy.example.test:1080",
        }
        for field, envelope in zip(bindings, before, strict=True):
            decrypted = AESGCM(instance.key).decrypt(envelope[:12], envelope[12:], field.encode())
            assert json.loads(decrypted) == {"address": bindings[field], "value": secret}
        assert client.patch("/api/settings", json={"llm_model": "updated"}).is_success
        with closing(sqlite3.connect(instance.path)) as disk:
            assert (
                disk.execute("SELECT llm_api_key, proxy_password FROM settings").fetchone()
                == before
            )
        from backend.settings import read_runtime_settings

        with client.app.state.database.read() as conn:
            assert read_runtime_settings(conn).llm_api_key == secret
        equivalent = client.patch(
            "/api/settings",
            json={
                "llm_base_url": "https://MODEL.example.test:443/v1/",
                "proxy_url": "socks5://PROXY.example.test:1080/",
            },
        )
        assert equivalent.is_success
        assert equivalent.json()["llm_credentials_need_update"] is False
        assert equivalent.json()["proxy_credentials_need_update"] is False

    monkeypatch.setenv("APP_SECRET_KEY", base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
    with pytest.raises(RuntimeError, match="主密钥"):
        with instance.client():
            pytest.fail("错误的主密钥不能打开设置")
