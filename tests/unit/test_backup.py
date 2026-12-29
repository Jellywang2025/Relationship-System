import io
import sqlite3
from contextlib import closing


def upload(client, path, content, **fields):
    return client.post(path, files={"file": ("snapshot.sqlite", content)}, data=fields)


def test_backup_rejects_bad_schema_and_only_restores_after_confirmation(instance, tmp_path):
    with instance.client() as client:
        assert instance.login(client).is_success
        session = client.build_request("GET", "/api/auth/me")
        assert client.patch("/api/settings", json={"llm_model": "in-backup"}).is_success
        snapshot = client.get("/api/backup")
        assert snapshot.is_success
        assert snapshot.content.startswith(b"SQLite format 3\x00")
        assert client.patch("/api/settings", json={"llm_model": "live"}).is_success

        incompatible = tmp_path / "incompatible.sqlite"
        incompatible.write_bytes(snapshot.content)
        with closing(sqlite3.connect(incompatible)) as conn:
            conn.execute("CREATE TABLE unrecognized (id INTEGER)")
        for content in (b"bad file", incompatible.read_bytes()):
            assert upload(client, "/api/backup/validate", content).status_code == 400
            assert upload(client, "/api/backup/restore", content, confirm="true").status_code == 400
            assert client.get("/api/settings").json()["llm_model"] == "live"

        assert upload(client, "/api/backup/validate", snapshot.content).is_success
        assert upload(client, "/api/backup/restore", snapshot.content).status_code == 400
        assert client.get("/api/settings").json()["llm_model"] == "live"
        assert upload(
            client, "/api/backup/restore", io.BytesIO(snapshot.content), confirm="true"
        ).is_success
        assert client.send(session).status_code == 401
        assert instance.login(client).is_success
        assert client.get("/api/settings").json()["llm_model"] == "in-backup"

    with instance.client() as restarted:
        assert instance.login(restarted).is_success
        assert restarted.get("/api/settings").json()["llm_model"] == "in-backup"


def test_restore_rejects_corrupt_admin_hash_and_keeps_live_session(instance, tmp_path):
    with instance.client() as client:
        assert instance.login(client).is_success
        assert client.patch("/api/settings", json={"llm_model": "live"}).is_success
        copied = tmp_path / "damaged.sqlite"
        copied.write_bytes(client.get("/api/backup").content)
        with closing(sqlite3.connect(copied)) as conn:
            stored = conn.execute("SELECT password_hash FROM admin").fetchone()[0]
            prefix, digest = stored.rsplit("$", 1)
            conn.execute("UPDATE admin SET password_hash = ?", (prefix + "$!" + digest[1:],))
            conn.commit()
            assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        content = copied.read_bytes()
        assert upload(client, "/api/backup/validate", content).status_code == 400
        assert upload(client, "/api/backup/restore", content, confirm="true").status_code == 400
        assert client.get("/api/auth/me").status_code == 200
        assert client.get("/api/settings").json()["llm_model"] == "live"


def test_restore_preserves_stale_binding_and_rejects_damaged_envelope(instance, tmp_path):
    from backend.settings import read_runtime_settings

    with instance.client() as client:
        assert instance.login(client).is_success
        assert client.patch(
            "/api/settings",
            json={
                "llm_base_url": "https://old.example.test/v1",
                "llm_api_key": "fixture-key",
            },
        ).is_success
        assert client.patch(
            "/api/settings",
            json={
                "llm_base_url": "https://new.example.test/v1",
            },
        ).is_success
        snapshot = client.get("/api/backup").content

        assert client.patch("/api/settings", json={"llm_api_key": None}).is_success
        assert upload(client, "/api/backup/restore", snapshot, confirm="true").is_success
        assert instance.login(client).is_success
        restored = client.get("/api/settings").json()
        assert restored["llm_api_key"] == "****"
        assert restored["llm_credentials_need_update"] is True
        with client.app.state.database.read() as conn:
            assert read_runtime_settings(conn).llm_api_key is None

        corrupted = tmp_path / "credential.sqlite"
        corrupted.write_bytes(snapshot)
        with closing(sqlite3.connect(corrupted)) as conn:
            envelope = conn.execute("SELECT llm_api_key FROM settings").fetchone()[0]
            damaged = envelope[:-1] + bytes([envelope[-1] ^ 1])
            conn.execute("UPDATE settings SET llm_api_key = ?", (damaged,))
            conn.commit()
        content = corrupted.read_bytes()
        assert upload(client, "/api/backup/validate", content).status_code == 400
        assert upload(client, "/api/backup/restore", content, confirm="true").status_code == 400
        assert client.get("/api/auth/me").status_code == 200
        assert client.get("/api/settings").json() == restored
