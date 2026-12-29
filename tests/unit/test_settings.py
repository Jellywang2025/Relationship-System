import base64
import secrets
import sqlite3
from contextlib import closing

import pytest
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def test_credentials_interoperate_and_use_independent_nonces(instance, monkeypatch):
    secret = secrets.token_urlsafe(32)
    with instance.client() as client:
        assert instance.login(client).is_success
        saved = client.patch(
            "/api/settings", json={"llm_api_key": secret, "proxy_password": secret}
        )
        assert saved.is_success
        assert saved.json()["llm_api_key"] == "****"
        with closing(sqlite3.connect(instance.path)) as disk:
            before = disk.execute("SELECT llm_api_key, proxy_password FROM settings").fetchone()
        assert before is not None
        assert before[0][:12] != before[1][:12]
        for field, envelope in zip(("llm_api_key", "proxy_password"), before, strict=True):
            decrypted = AESGCM(instance.key).decrypt(envelope[:12], envelope[12:], field.encode())
            assert decrypted.decode() == secret
        assert client.patch("/api/settings", json={"llm_model": "updated"}).is_success
        with closing(sqlite3.connect(instance.path)) as disk:
            assert (
                disk.execute("SELECT llm_api_key, proxy_password FROM settings").fetchone()
                == before
            )
        from backend.settings import read_runtime_settings

        with client.app.state.database.read() as conn:
            assert read_runtime_settings(conn).llm_api_key == secret

    monkeypatch.setenv("APP_SECRET_KEY", base64.urlsafe_b64encode(secrets.token_bytes(32)).decode())
    with pytest.raises(RuntimeError, match="主密钥"):
        with instance.client():
            pytest.fail("错误的主密钥不能打开设置")
