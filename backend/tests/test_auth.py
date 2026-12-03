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
