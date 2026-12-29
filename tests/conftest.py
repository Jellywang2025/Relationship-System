import base64
import secrets
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@dataclass(frozen=True)
class Instance:
    path: Path
    password: str = field(repr=False)
    key: bytes = field(repr=False)

    def client(self):
        return TestClient(import_module("backend.main").create_app(), base_url="https://app.test")

    def login(self, client, password=None):
        return client.post(
            "/api/auth/login",
            json={"username": "fixture-owner", "password": password or self.password},
        )


@pytest.fixture
def instance(tmp_path, monkeypatch):
    config = Instance(tmp_path / "store.sqlite", secrets.token_urlsafe(24), secrets.token_bytes(32))
    monkeypatch.setenv("APP_DB_PATH", str(config.path))
    monkeypatch.setenv("APP_SECRET_KEY", base64.urlsafe_b64encode(config.key).decode("ascii"))
    monkeypatch.setenv("APP_ADMIN_USERNAME", "fixture-owner")
    monkeypatch.setenv("APP_ADMIN_PASSWORD", config.password)
    monkeypatch.delenv("APP_PUBLIC_ORIGIN", raising=False)
    return config
