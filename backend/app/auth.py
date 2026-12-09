"""Who may use the control panel (password or auth proxy) and listener Telegram login challenges."""

from __future__ import annotations

import secrets
import time
from collections.abc import Mapping
from typing import Any

from . import config


def proxy_user(headers: Mapping[str, str]) -> str:
    """The user the auth proxy (Authentik) signed in, or "" when it's off or the header is absent.

    Only trusted when AUTH_PROXY_HEADER is set: the proxy must strip copies sent by clients, and
    nginx drops it on the localhost port, so localhost still asks for the password.
    """
    if not config.AUTH_PROXY_HEADER:
        return ""
    return (headers.get(config.AUTH_PROXY_HEADER) or "").strip()


def is_admin(session: Mapping, headers: Mapping[str, str]) -> bool:
    return bool(session.get("admin")) or bool(proxy_user(headers))


# ---------------------------------------------------------------- Telegram listener login

TG_CHALLENGE_TTL = 300.0  # 5 minutes to tap Start in Telegram
TG_CHALLENGE_MAX = 1000
_tg_challenges: dict[str, dict[str, Any]] = {}


def tg_user_from(raw: Mapping[str, Any]) -> dict[str, Any]:
    """Minimal verified Telegram profile stored in the signed session cookie."""
    uid = int(raw["id"])
    first = str(raw.get("first_name") or "").strip()
    last = str(raw.get("last_name") or "").strip()
    username = str(raw.get("username") or "").strip()
    name = " ".join(p for p in (first, last) if p).strip()
    if not name:
        name = f"@{username}" if username else f"User {uid}"
    return {"id": uid, "name": name[:80], "username": username[:64]}


def _prune_tg_challenges(now: float) -> None:
    expired = [k for k, v in _tg_challenges.items() if v["expires_at"] <= now]
    for k in expired:
        _tg_challenges.pop(k, None)
    while len(_tg_challenges) > TG_CHALLENGE_MAX:
        oldest = min(_tg_challenges, key=lambda k: _tg_challenges[k]["expires_at"])
        _tg_challenges.pop(oldest, None)


def create_tg_challenge(session_id: str, now: float | None = None) -> tuple[str, int]:
    """Create a single-use deep-link login nonce bound to this browser's signed session."""
    t = time.monotonic() if now is None else now
    _prune_tg_challenges(t)
    # One active challenge per browser session.
    for k in [k for k, v in _tg_challenges.items() if v["session_id"] == session_id]:
        _tg_challenges.pop(k, None)
    nonce = secrets.token_urlsafe(24)  # 32 chars; "login_" + nonce fits Telegram's 64-char limit
    _tg_challenges[nonce] = {"session_id": session_id, "expires_at": t + TG_CHALLENGE_TTL, "user": None}
    return nonce, int(TG_CHALLENGE_TTL)


def confirm_tg_challenge(nonce: str, raw_user: Mapping[str, Any], now: float | None = None) -> bool:
    """Mark a pending login challenge as confirmed by the Telegram user who sent /start."""
    t = time.monotonic() if now is None else now
    _prune_tg_challenges(t)
    entry = _tg_challenges.get(nonce)
    if not entry or entry["user"] is not None or not raw_user.get("id"):
        return False
    entry["user"] = tg_user_from(raw_user)
    return True


def check_tg_challenge(session_id: str, now: float | None = None) -> tuple[str, dict[str, Any] | None]:
    """Poll status for this browser session. Consumes the challenge once confirmed."""
    t = time.monotonic() if now is None else now
    _prune_tg_challenges(t)
    match = next(((k, v) for k, v in _tg_challenges.items() if v["session_id"] == session_id), None)
    if not match:
        return "expired", None
    nonce, entry = match
    if entry["user"] is None:
        return "pending", None
    _tg_challenges.pop(nonce, None)
    return "ok", entry["user"]


def cancel_tg_challenge(session_id: str) -> None:
    for k in [k for k, v in _tg_challenges.items() if v["session_id"] == session_id]:
        _tg_challenges.pop(k, None)


def reset_tg_challenges() -> None:
    _tg_challenges.clear()
