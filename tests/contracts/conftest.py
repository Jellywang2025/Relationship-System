import base64
import ipaddress
import secrets
import socket
from dataclasses import dataclass, field
from importlib import import_module
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@dataclass(frozen=True)
class SecurityInstance:
    database: Path
    username: str
    password: str = field(repr=False)
    master_key: str = field(repr=False)

    def client(self) -> TestClient:
        try:
            module = import_module("backend.main")
        except ModuleNotFoundError as error:
            if error.name not in {"backend", "backend.main"}:
                raise
            raise AssertionError(
                "缺少约定的 FastAPI 公开入口 backend.main.create_app，"
                "鉴权与设置 API 无法访问"
            ) from None
        create_app = getattr(module, "create_app", None)
        assert callable(create_app), "缺少可调用的公开应用工厂 backend.main.create_app"
        return TestClient(
            create_app(),
            base_url="https://app.example.test",
            follow_redirects=False,
            raise_server_exceptions=False,
        )

    def login(self, client: TestClient, *, password: str | None = None):
        return client.post(
            "/api/auth/login",
            json={
                "username": self.username,
                "password": self.password if password is None else password,
            },
        )


@pytest.fixture
def security_instance(tmp_path, monkeypatch):
    instance = SecurityInstance(
        database=tmp_path / "instance.sqlite",
        username=f"owner-{secrets.token_hex(6)}",
        password=f"Aa9!{secrets.token_urlsafe(24)}",
        master_key=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii"),
    )
    monkeypatch.setenv("APP_DB_PATH", str(instance.database))
    monkeypatch.setenv("APP_ADMIN_USERNAME", instance.username)
    monkeypatch.setenv("APP_ADMIN_PASSWORD", instance.password)
    monkeypatch.setenv("APP_SECRET_KEY", instance.master_key)

    def require_loopback(host):
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            pytest.fail("安全契约禁止外部 DNS 和网络访问", pytrace=False)

    getaddrinfo = socket.getaddrinfo

    def lookup(host, *args, **kwargs):
        require_loopback(host)
        return getaddrinfo(host, *args, **kwargs)

    def guard_connection(connect):
        def local_connection(sock, address):
            if sock.family in {socket.AF_INET, socket.AF_INET6}:
                require_loopback(address[0])
            return connect(sock, address)

        return local_connection

    # TestClient 在进程内送达 ASGI，保留 Windows 事件循环所需的回环连接。
    monkeypatch.setattr(socket, "getaddrinfo", lookup)
    monkeypatch.setattr(socket.socket, "connect", guard_connection(socket.socket.connect))
    monkeypatch.setattr(socket.socket, "connect_ex", guard_connection(socket.socket.connect_ex))
    return instance
