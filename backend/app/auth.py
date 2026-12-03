"""Who may use the control panel: a password session, or a user the auth proxy vouches for."""

from __future__ import annotations

from collections.abc import Mapping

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
