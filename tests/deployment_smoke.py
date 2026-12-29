"""用独立 Compose 项目验证首启、鉴权和重建后的数据持久化。"""

import argparse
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


def run_smoke(performance: Path | None = None) -> None:
    project = f"relationship-smoke-{secrets.token_hex(5)}"
    password = secrets.token_urlsafe(24)
    key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")
    with tempfile.TemporaryDirectory(prefix="relationship-compose-") as directory:
        config = Path(directory) / "app.env"
        config.write_text(
            f"APP_BIND_PORT=0\nAPP_SECRET_KEY={key}\n"
            "APP_ADMIN_USERNAME=deploy-fixture\nAPP_PUBLIC_ORIGIN=\n",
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

        def compose(*args: str, capture: bool = False, stdin: str | None = None) -> str:
            result = subprocess.run(
                [*base, *args],
                cwd=ROOT,
                check=True,
                text=True,
                capture_output=capture,
                env=environment,
                input=stdin,
            )
            if capture and (password in result.stdout or password in result.stderr):
                raise AssertionError("部署命令输出包含引导密码")
            return result.stdout.strip() if capture else ""

        def container_id() -> str:
            return compose("ps", "-q", "app", capture=True)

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
            rendered = json.loads(compose("config", "--format", "json", capture=True))
            assert "APP_ADMIN_PASSWORD" not in rendered["services"]["app"]["environment"], (
                "常驻服务不得接收明文引导密码"
            )
            compose("build", "app")
            compose(
                "run",
                "--rm",
                "-T",
                "app",
                "/app/.venv/bin/python",
                "-m",
                "backend.bootstrap",
                capture=True,
                stdin=password + "\n",
            )
            compose("up", "-d", "--wait", "--wait-timeout", "90")
            call = client("http://" + compose("port", "app", "8000", capture=True))
            assert (
                json.loads(call("/api/settings", "PATCH", {"llm_model": "deploy-fixture"}))[
                    "llm_model"
                ]
                == "deploy-fixture"
            )
            first_id = container_id()
            compose("up", "-d", "--force-recreate", "--wait", "--wait-timeout", "90")
            second_id = container_id()
            assert first_id and second_id and first_id != second_id
            call = client("http://" + compose("port", "app", "8000", capture=True))
            assert json.loads(call("/api/settings"))["llm_model"] == "deploy-fixture"
            compose("logs", "--no-color", "app", capture=True)
            assert password not in config.read_text(encoding="utf-8")
            print("PASS Compose 一次性首启、健康检查、鉴权和重建持久化")
            if performance is not None:
                from scripts.performance_records import run_queries

                raw_limits = subprocess.check_output(
                    [
                        "docker",
                        "inspect",
                        "--format",
                        "{{.HostConfig.NanoCpus}} {{.HostConfig.Memory}}",
                        second_id,
                    ],
                    text=True,
                )
                cpu, ram = map(int, raw_limits.split())
                operating_system = subprocess.check_output(
                    ["docker", "info", "--format", "{{.OSType}}"],
                    text=True,
                ).strip()
                inside = compose(
                    "exec",
                    "-T",
                    "app",
                    "cat",
                    "/sys/fs/cgroup/cpu.max",
                    "/sys/fs/cgroup/memory.max",
                    capture=True,
                )
                quota, period, memory = map(int, inside.split())
                assert operating_system == "linux" and 0 < cpu <= 2_000_000_000
                assert 0 < ram <= 4 * 1024**3 and 0 < quota <= 2 * period and 0 < memory <= ram
                limits = {
                    "os": operating_system,
                    "docker_nano_cpus": cpu,
                    "docker_memory_bytes": ram,
                    "cgroup_cpu_quota_us": quota,
                    "cgroup_cpu_period_us": period,
                    "cgroup_memory_bytes": memory,
                }
                fixture = json.loads(
                    compose(
                        "exec",
                        "-T",
                        "app",
                        "/app/.venv/bin/python",
                        "-",
                        "seed",
                        capture=True,
                        stdin=(ROOT / "scripts/performance_records.py").read_text(encoding="utf-8"),
                    )
                )
                run_queries(call, performance, fixture, limits)
        finally:
            compose("down", "--volumes", "--rmi", "local")


def run_fixed_performance(output: Path) -> None:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    source = git("rev-parse", "HEAD")
    if git("status", "--porcelain"):
        raise SystemExit("性能验收需要已提交的干净工作树")
    if output.exists():
        raise SystemExit("统计文件已存在，请指定新的路径")
    if not output.parent.is_dir():
        raise SystemExit("统计文件所在目录不存在")
    result = 1
    try:
        run_smoke(output)
        if git("rev-parse", "HEAD") != source or git("status", "--porcelain"):
            raise SystemExit("性能验收期间候选源码发生变化")
        result = 0
    except KeyboardInterrupt:
        result = 130
        raise SystemExit(result) from None
    finally:
        data = (
            json.loads(output.read_text(encoding="utf-8"))
            if output.exists()
            else {
                "scenarios": {},
            }
        )
        data["execution"] = {
            "source_sha": source,
            "command": [
                "python",
                "-m",
                "tests.deployment_smoke",
                "--performance-json",
                output.name,
            ],
            "exit_code": result,
        }
        output.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--performance-json", type=Path)
    arguments = parser.parse_args()
    if arguments.performance_json is None:
        run_smoke()
    else:
        run_fixed_performance(arguments.performance_json)
