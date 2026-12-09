from app import auth, config

HEADER = "X-Authentik-Username"


def test_header_ignored_when_proxy_auth_is_off(monkeypatch):
    monkeypatch.setattr(config, "AUTH_PROXY_HEADER", "")
    assert auth.proxy_user({HEADER: "alice"}) == ""
    assert not auth.is_admin({}, {HEADER: "alice"})


def test_proxy_user_is_admin_without_password(monkeypatch):
    monkeypatch.setattr(config, "AUTH_PROXY_HEADER", HEADER)
    assert auth.proxy_user({HEADER: " alice "}) == "alice"
    assert auth.is_admin({}, {HEADER: "alice"})


def test_missing_or_blank_header_still_needs_password(monkeypatch):
    monkeypatch.setattr(config, "AUTH_PROXY_HEADER", HEADER)
    assert not auth.is_admin({}, {})
    assert not auth.is_admin({}, {HEADER: "  "})
    assert auth.is_admin({"admin": True}, {})


def test_tg_challenge_lifecycle_and_session_isolation():
    auth.reset_tg_challenges()
    nonce, ttl = auth.create_tg_challenge("sess-a", now=100.0)
    assert ttl == int(auth.TG_CHALLENGE_TTL)
    assert len(f"login_{nonce}") <= 64
    assert auth.check_tg_challenge("sess-a", now=105.0) == ("pending", None)
    assert auth.check_tg_challenge("sess-b", now=105.0) == ("expired", None)

    assert auth.confirm_tg_challenge(nonce, {"id": 77, "first_name": "Maksim", "username": "maksim"}, now=110.0)
    # Confirming the same nonce twice fails.
    assert not auth.confirm_tg_challenge(nonce, {"id": 88, "first_name": "Other"}, now=111.0)
    # Another browser session cannot claim sess-a's confirmed login.
    assert auth.check_tg_challenge("sess-b", now=112.0) == ("expired", None)
    # The initiating session claims it once; a second claim sees expired (single-use).
    status, user = auth.check_tg_challenge("sess-a", now=112.0)
    assert status == "ok" and user == {"id": 77, "name": "Maksim", "username": "maksim"}
    assert auth.check_tg_challenge("sess-a", now=113.0) == ("expired", None)


def test_tg_challenge_expiry_and_cancel():
    auth.reset_tg_challenges()
    nonce, _ = auth.create_tg_challenge("sess-x", now=100.0)
    assert not auth.confirm_tg_challenge(nonce, {"id": 1, "first_name": "Late"}, now=500.0)
    assert auth.check_tg_challenge("sess-x", now=500.0) == ("expired", None)

    nonce2, _ = auth.create_tg_challenge("sess-y", now=600.0)
    auth.cancel_tg_challenge("sess-y")
    assert not auth.confirm_tg_challenge(nonce2, {"id": 2, "first_name": "Cancelled"}, now=601.0)


def test_tg_user_name_fallbacks():
    assert auth.tg_user_from({"id": 1, "first_name": "Ada", "last_name": "Lovelace"})["name"] == "Ada Lovelace"
    assert auth.tg_user_from({"id": 2, "username": "dj_sba"})["name"] == "@dj_sba"
    assert auth.tg_user_from({"id": 3})["name"] == "User 3"


def test_likes_api_requires_telegram_login_and_syncs_identity(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-pass")

    from fastapi.testclient import TestClient
    from app import db, main, telegram

    liked_rows: set[tuple[str, str]] = set()
    ws_events: list[tuple[int | None, bool | None]] = []

    async def fake_like(item, listener, ip_hash, show_id, per_ip):
        liked_rows.add((item["video_id"], listener))
        return True

    async def fake_unlike(video_id, listener):
        liked_rows.discard((video_id, listener))

    async def fake_counts(vids):
        return {v: sum(1 for vid, _ in liked_rows if vid == v) for v in vids}

    async def fake_liked_by(listener, limit=2000):
        return [vid for vid, l in liked_rows if l == listener]

    async def fake_station_liked(video_id, actor_tg_id=None, is_liked=None):
        ws_events.append((actor_tg_id, is_liked))

    monkeypatch.setattr(db, "like", fake_like)
    monkeypatch.setattr(db, "unlike", fake_unlike)
    monkeypatch.setattr(db, "like_counts", fake_counts)
    monkeypatch.setattr(db, "liked_by", fake_liked_by)
    monkeypatch.setattr(main.station, "likeable", lambda vid: {"video_id": vid, "title": "Track"})
    monkeypatch.setattr(main.station, "liked", fake_station_liked)
    monkeypatch.setitem(telegram._poll, "ok", True)
    monkeypatch.setitem(telegram._poll, "bot_username", "sba_radio_bot")
    auth.reset_tg_challenges()

    client = TestClient(main.app)
    # Signed out: liking is rejected with 401.
    assert client.post("/api/likes", json={"video_id": "abc_12345", "liked": True}).status_code == 401
    assert client.get("/api/likes/mine").json() == {"video_ids": []}

    # Start Telegram deep-link login.
    start = client.post("/api/auth/telegram/start")
    assert start.status_code == 200
    url = start.json()["url"]
    assert url.startswith("https://t.me/sba_radio_bot?start=login_")
    nonce = url.split("start=login_", 1)[1]
    assert client.get("/api/auth/telegram/status").json() == {"status": "pending"}

    # Simulate user tapping Start in Telegram bot DM.
    assert auth.confirm_tg_challenge(nonce, {"id": 4242, "first_name": "Maksim", "username": "maksim"})
    done = client.get("/api/auth/telegram/status").json()
    assert done["status"] == "ok" and done["user"]["id"] == 4242

    # Now liking succeeds under listener "tg:4242".
    res = client.post("/api/likes", json={"video_id": "abc_12345", "liked": True})
    assert res.status_code == 200 and res.json() == {"video_id": "abc_12345", "liked": True, "count": 1}
    assert ("abc_12345", "tg:4242") in liked_rows
    assert ws_events[-1] == (4242, True)
    assert client.get("/api/likes/mine").json() == {"video_ids": ["abc_12345"]}

    # Admin logout must not sign out the Telegram listener session.
    assert client.post("/api/admin/logout").status_code == 200
    assert client.get("/api/auth/me").json()["user"]["id"] == 4242

    # Listener logout clears only Telegram auth; likes now return 401 again.
    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/auth/me").json()["user"] is None
    assert client.post("/api/likes", json={"video_id": "abc_12345", "liked": False}).status_code == 401

    telegram._poll.update(ok=False, bot_username="", token="", error="")
