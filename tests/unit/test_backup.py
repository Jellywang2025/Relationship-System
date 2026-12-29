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
