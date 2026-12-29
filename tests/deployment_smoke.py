"""用独立的 Compose 项目验证健康检查、登录和重启后数据持久化。"""

import base64
import json
import os
import secrets
import subprocess
import tempfile
from http.cookiejar import CookieJar
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener

ROOT = Path(__file__).resolve().parents[1]


def run_smoke() -> None:
    project = f"relationship-smoke-{secrets.token_hex(5)}"
    password = secrets.token_urlsafe(24)
    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    with tempfile.TemporaryDirectory(prefix="relationship-compose-") as directory:
        config = Path(directory) / "app.env"
        config.write_text(
            f"APP_BIND_PORT=0\nAPP_SECRET_KEY={key}\n"
            f"APP_ADMIN_USERNAME=deploy-fixture\nAPP_ADMIN_PASSWORD={password}\nAPP_PUBLIC_ORIGIN=\n",
            encoding="utf-8",
        )
        base = [
            "docker",
            "compose",
            "--file",
            "compose.yaml",
            "--project-name",
            project,
            "--env-file",
            str(config),
        ]
        app_variables = {
            "APP_BIND_PORT",
            "APP_SECRET_KEY",
            "APP_ADMIN_USERNAME",
            "APP_ADMIN_PASSWORD",
            "APP_PUBLIC_ORIGIN",
        }
        environment = {
            name: value for name, value in os.environ.items() if name.upper() not in app_variables
        }

        def compose(*args: str, capture: bool = False) -> str:
            result = subprocess.run(
                [*base, *args],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=capture,
                env=environment,
            )
            return result.stdout.strip() if capture else ""

        def client(origin: str):
            assert origin.startswith("http://127.0.0.1:")
            opening = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

            def call(path: str, method: str = "GET", value: dict | None = None):
                data = json.dumps(value).encode() if value is not None else None
                request = Request(
                    origin + path,
                    data=data,
                    method=method,
                    headers={"Content-Type": "application/json", "Origin": origin},
                )
                with opening.open(request, timeout=15) as response:
                    return response.read()

            assert json.loads(call("/api/health")) == {"status": "ok"}
            assert '<html lang="zh-CN">' in call("/login").decode()
            try:
                call("/api/settings")
            except HTTPError as exc:
                assert exc.code == 401
            else:
                raise AssertionError("未登录的实例应拒绝读取设置")
            call("/api/auth/login", "POST", {"username": "deploy-fixture", "password": password})
            return call

        try:
            compose("up", "--build", "-d", "--wait", "--wait-timeout", "90")
            call = client("http://" + compose("port", "app", "8000", capture=True))
            assert (
                json.loads(call("/api/settings", "PATCH", {"llm_model": "deploy-fixture"}))[
                    "llm_model"
                ]
                == "deploy-fixture"
            )
            compose("stop", "app")
            compose("up", "-d", "--wait", "--wait-timeout", "90")
            call = client("http://" + compose("port", "app", "8000", capture=True))
            assert json.loads(call("/api/settings"))["llm_model"] == "deploy-fixture"
            print("PASS Compose 健康检查、静态入口、鉴权和重启持久化")
        finally:
            compose("down", "--volumes", "--rmi", "local")


if __name__ == "__main__":
    run_smoke()
