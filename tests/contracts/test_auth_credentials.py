import logging
import math
import re
import secrets
import sqlite3
import time
from contextlib import closing
from http.cookies import SimpleCookie

import pytest
from argon2.exceptions import VerificationError
from argon2.low_level import Type, verify_secret


def assert_no_plaintext(surface, secrets_to_check, label):
    for secret in secrets_to_check:
        if isinstance(surface, bytes):
            leaked = any(
                secret.encode(encoding) in surface
                for encoding in ("utf-8", "utf-16-le", "utf-16-be")
            )
        else:
            leaked = secret in surface
        if leaked:
            pytest.fail(f"{label}含明文凭据", pytrace=False)


def assert_no_plaintext_on_disk(database, secrets_to_check):
    assert database.is_file(), "约定的独立 SQLite 文件未落盘"
    for suffix in ("", "-wal", "-shm", "-journal"):
        artifact = database.with_name(f"{database.name}{suffix}")
        if artifact.is_file():
            assert_no_plaintext(artifact.read_bytes(), secrets_to_check, "SQLite 持久化文件")


def has_verifiable_argon2id_password(database, password):
    # 只依赖 SQLite 和 Argon2id 的标准编码，不预设表名或列名。
    with closing(sqlite3.connect(f"{database.as_uri()}?mode=ro", uri=True)) as connection:
        tables = connection.execute(
            "SELECT name FROM pragma_table_list WHERE schema = 'main' AND type = 'table'"
        )
        for (name,) in tables:
            quoted_name = name.replace('"', '""')
            for row in connection.execute(f'SELECT * FROM "{quoted_name}"'):
                for value in row:
                    if isinstance(value, str):
                        value = value.encode("utf-8")
                    if isinstance(value, bytes) and value.startswith(b"$argon2id$"):
                        try:
                            verify_secret(value, password.encode("utf-8"), Type.ID)
                        except VerificationError:
                            continue
                        return True
    return False


def assert_remaining_lock(response, started_at, established_at):
    checked_at = time.monotonic()
    assert response.status_code == 429, "冷却期间登录应被拒绝"
    retry_after = response.headers.get("Retry-After", "")
    assert retry_after.isascii() and retry_after.isdecimal(), "应返回剩余等待秒数"
    remaining = int(retry_after)
    # 允许落盘截止时间及 Retry-After 各自按整秒取值。
    assert math.floor(900 - (checked_at - started_at)) - 1 <= remaining
    assert remaining <= math.ceil(900 - (checked_at - established_at))


def test_ac01_anonymous_client_cannot_read_or_write_settings(security_instance):
    with security_instance.client() as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/settings").status_code == 401
        response = client.patch("/api/settings", json={"llm_model": "anonymous-change"})
        assert response.status_code == 401
        response = client.post(
            "/api/auth/password",
            json={
                "current_password": security_instance.password,
                "new_password": f"Aa9!{secrets.token_urlsafe(24)}",
            },
        )
        assert response.status_code == 401


def test_ac01_https_login_and_logout_revoke_the_session(security_instance):
    with security_instance.client() as client:
        login = security_instance.login(client)
        assert login.is_success

        cookies = SimpleCookie()
        for header in login.headers.get_list("Set-Cookie"):
            cookies.load(header)
        secure_session_cookies = [
            f"{cookie.key}={cookie.coded_value}"
            for cookie in cookies.values()
            if cookie["httponly"] and cookie["secure"] and cookie["samesite"].lower() == "lax"
        ]
        assert secure_session_cookies, "HTTPS 会话 Cookie 必须含 HttpOnly、Secure、SameSite=Lax"
        session_request = client.build_request(
            "GET", "/api/auth/me", headers={"Cookie": "; ".join(secure_session_cookies)}
        )
        me = client.send(session_request)
        assert me.status_code == 200
        assert me.json()["username"] == security_instance.username

        assert client.post("/api/auth/logout").is_success
        assert client.get("/api/auth/me").status_code == 401
        assert client.send(session_request).status_code == 401


def test_ac01_password_change_revokes_old_sessions_and_persists(security_instance):
    new_password = f"Aa9!{secrets.token_urlsafe(24)}"
    with security_instance.client() as client:
        assert security_instance.login(client).is_success
        first_session = client.build_request("GET", "/api/auth/me")
        client.cookies.clear()
        assert security_instance.login(client).is_success
        second_session = client.build_request("GET", "/api/auth/me")
        assert client.send(first_session).status_code == 200
        assert client.send(second_session).status_code == 200

        response = client.post(
            "/api/auth/password",
            json={"current_password": security_instance.password, "new_password": new_password},
        )
        assert response.is_success
        assert client.send(first_session).status_code == 401
        assert client.send(second_session).status_code == 401

    with security_instance.client() as restarted:
        old_login = security_instance.login(restarted, password=security_instance.password)
        new_login = security_instance.login(restarted, password=new_password)
        assert old_login.status_code == 401
        assert new_login.is_success
        assert_no_plaintext_on_disk(
            security_instance.database, (security_instance.password, new_password)
        )
        password_verifies = has_verifiable_argon2id_password(security_instance.database, new_password)
        assert password_verifies, "落盘的 Argon2id 哈希应验证新密码"


def test_ac01_password_is_persisted_as_a_verifiable_argon2id_hash(security_instance):
    with security_instance.client() as client:
        assert security_instance.login(client).is_success
        assert_no_plaintext_on_disk(security_instance.database, (security_instance.password,))
        password_verifies = has_verifiable_argon2id_password(
            security_instance.database, security_instance.password
        )
        assert password_verifies, "SQLite 中未发现能验证管理员密码的 Argon2id 哈希"


def test_ac01_fifth_failure_starts_a_persistent_fifteen_minute_lock(security_instance):
    wrong_password = f"Aa9!{secrets.token_urlsafe(24)}"
    with security_instance.client() as client:
        for _ in range(4):
            rejection = security_instance.login(client, password=wrong_password)
            assert rejection.status_code == 401

    # 使用同一 SQLite 文件重新初始化应用，计数和锁定均应保持。
    with security_instance.client() as restarted:
        started_at = time.monotonic()
        fifth_failure = security_instance.login(restarted, password=wrong_password)
        established_at = time.monotonic()
        assert_remaining_lock(fifth_failure, started_at, established_at)

    # 让 Retry-After 跨过整秒边界，同时检查正确密码不会提前解锁或重置倒计时。
    time.sleep(2)
    with security_instance.client() as restarted:
        assert_remaining_lock(security_instance.login(restarted), started_at, established_at)
        assert restarted.get("/api/auth/me").status_code == 401


def test_ac01_foreign_origin_cannot_change_settings(security_instance):
    with security_instance.client() as client:
        assert security_instance.login(client).is_success
        written = client.patch(
            "/api/settings",
            json={"llm_model": "same-origin-model"},
            headers={"Origin": "https://app.example.test"},
        )
        assert written.is_success
        foreign = client.patch(
            "/api/settings",
            json={"llm_model": "foreign-origin-model"},
            headers={"Origin": "https://other.example.test"},
        )
        assert foreign.is_client_error
        after = client.get("/api/settings")
        assert after.status_code == 200
        assert after.json()["llm_model"] == "same-origin-model"


def assert_masks(response, secrets_to_check, *, api_key="****", proxy_password="****"):
    assert_no_plaintext(response.content, secrets_to_check, "设置响应")
    assert response.is_success
    fields = response.json()
    if (
        fields.get("llm_api_key", ...) != api_key
        or fields.get("proxy_password", ...) != proxy_password
    ):
        pytest.fail("设置响应中的凭据字段必须正确返回掩码或 null", pytrace=False)
    return fields


def assert_logs_redacted(capfd, caplog, secrets_to_check):
    stream = capfd.readouterr()
    application_log = caplog.text
    caplog.clear()
    assert_no_plaintext(stream.out, secrets_to_check, "标准输出")
    assert_no_plaintext(stream.err, secrets_to_check, "标准错误")
    assert_no_plaintext(application_log, secrets_to_check, "应用日志")


def test_ac02_credentials_stay_masked_after_update_and_restart(security_instance, capfd, caplog):
    caplog.set_level(logging.DEBUG)
    api_key = secrets.token_urlsafe(24)
    proxy_password = secrets.token_urlsafe(24)
    secrets_to_check = (
        api_key,
        proxy_password,
        security_instance.master_key,
        security_instance.password,
    )
    with security_instance.client() as client:
        assert security_instance.login(client).is_success
        assert_masks(client.get("/api/settings"), secrets_to_check, api_key=None, proxy_password=None)

        saved = client.patch(
            "/api/settings",
            json={
                "llm_base_url": "https://model.example.test/v1",
                "llm_model": "synthetic-model",
                "llm_api_key": api_key,
                "proxy_enabled": True,
                "proxy_url": "http://proxy.example.test:8080",
                "proxy_username": "contract-proxy",
                "proxy_password": proxy_password,
            },
        )
        assert_masks(saved, secrets_to_check)
        assert_masks(client.get("/api/settings"), secrets_to_check)
        assert_no_plaintext_on_disk(security_instance.database, secrets_to_check)

        changed = client.patch("/api/settings", json={"llm_model": "updated-model"})
        fields = assert_masks(changed, secrets_to_check)
        assert fields["llm_model"] == "updated-model"
        masked = client.patch(
            "/api/settings", json={"llm_api_key": "****", "proxy_password": "****"}
        )
        assert_masks(masked, secrets_to_check)

    with security_instance.client() as restarted:
        assert security_instance.login(restarted).is_success
        current = assert_masks(restarted.get("/api/settings"), secrets_to_check)
        assert current["llm_model"] == "updated-model"
        assert_no_plaintext_on_disk(security_instance.database, secrets_to_check)

        cleared_key = restarted.patch("/api/settings", json={"llm_api_key": None})
        assert_masks(cleared_key, secrets_to_check, api_key=None)
        cleared_proxy = restarted.patch("/api/settings", json={"proxy_password": None})
        assert_masks(cleared_proxy, secrets_to_check, api_key=None, proxy_password=None)
        assert_masks(
            restarted.get("/api/settings"), secrets_to_check, api_key=None, proxy_password=None
        )
    assert_logs_redacted(capfd, caplog, secrets_to_check)


def test_ac02_errors_and_logs_do_not_expose_submitted_secrets(security_instance, capfd, caplog):
    caplog.set_level(logging.DEBUG)
    wrong_password = f"Aa9!{secrets.token_urlsafe(24)}"
    api_key = secrets.token_urlsafe(24)
    proxy_password = secrets.token_urlsafe(24)
    secrets_to_check = (
        wrong_password,
        api_key,
        proxy_password,
        security_instance.password,
        security_instance.master_key,
    )
    with security_instance.client() as client:
        rejected_login = security_instance.login(client, password=wrong_password)
        assert security_instance.login(client).is_success
        embedded = client.patch(
            "/api/settings",
            json={"llm_base_url": f"https://fixture:{api_key}@model.example.test/v1"},
        )
        invalid = client.patch(
            "/api/settings",
            json={"llm_api_key": {"key": api_key}, "proxy_password": {"key": proxy_password}},
        )
    assert_logs_redacted(capfd, caplog, secrets_to_check)

    assert rejected_login.status_code == 401
    assert embedded.is_client_error
    assert invalid.is_client_error
    for error in (rejected_login, embedded, invalid):
        assert_no_plaintext(error.content, secrets_to_check, "错误响应")
        detail = error.json().get("detail")
        if not detail or not re.search(r"[\u4e00-\u9fff]", str(detail)):
            pytest.fail("错误响应应包含脱敏的中文 detail", pytrace=False)
