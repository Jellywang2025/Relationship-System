import time


def test_lock_expires_after_restart(instance, monkeypatch):
    credentials = {"username": "fixture-owner", "password": "x"}
    with instance.client() as client:
        for expected in (401, 401, 401, 401, 429):
            assert client.post("/api/auth/login", json=credentials).status_code == expected
        expires = time.time() + 901

    with instance.client() as client:
        assert instance.login(client).status_code == 429
        monkeypatch.setattr(time, "time", lambda: expires)
        assert instance.login(client).status_code == 200
        assert client.get("/api/auth/me").json() == {"username": "fixture-owner"}
