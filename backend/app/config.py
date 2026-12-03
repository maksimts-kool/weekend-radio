"""Environment configuration and filesystem layout."""

from __future__ import annotations

import logging
import os
import secrets
from pathlib import Path
from zoneinfo import ZoneInfo

log = logging.getLogger("radio.config")


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default).strip()


# --- storage ---------------------------------------------------------------------------
DATA_DIR = Path(env("DATA_DIR", "./data")).resolve()  # shared with Liquidsoap at the same path
CONFIG_DIR = Path(env("CONFIG_DIR", "/config"))
DATABASE_URL = env("DATABASE_URL", "postgresql://radio:radio@localhost:5432/radio")

AUDIO_DIR = DATA_DIR / "cache" / "audio"
RAW_DIR = DATA_DIR / "cache" / "raw"
TTS_DIR = DATA_DIR / "tts"
COVERS_DIR = DATA_DIR / "cache" / "covers"  # square pictures for Telegram
VOICES_DIR = DATA_DIR / "voices"
ASSETS_DIR = DATA_DIR / "assets"
TMP_DIR = DATA_DIR / "tmp"

YTDLP_COOKIES = CONFIG_DIR / "cookies.txt"  # optional, for age-restricted/blocked videos
YTDLP_PROXY = env("YTDLP_PROXY")  # optional, e.g. http://user:pass@host:port or socks5://host:port
YTDLP_POT_URL = env("YTDLP_POT_URL")  # PO-token provider (bgutil), e.g. http://pot:4416
PLAYLIST_SEED = CONFIG_DIR / "playlists.json"  # optional, imported into an empty library

# --- admin login -------------------------------------------------------------------------
# Behind an auth proxy (Authentik), the header naming the signed-in user, e.g. X-Authentik-Username.
# Requests carrying it skip the admin password. Leave empty when nothing strips spoofed copies of it.
AUTH_PROXY_HEADER = env("AUTH_PROXY_HEADER")

# --- time ------------------------------------------------------------------------------
TZ_NAME = env("TZ", "Europe/Tallinn")
TZ = ZoneInfo(TZ_NAME)

# --- external APIs -----------------------------------------------------------------------
YOUTUBE_API_KEY = env("YOUTUBE_API_KEY")
# MusicBrainz asks clients to identify themselves: "App/version ( contact )".
MUSICBRAINZ_CONTACT = env("MUSICBRAINZ_CONTACT", "self-hosted")
USER_AGENT = f"SBAWeekendRadio/1.0 ( {MUSICBRAINZ_CONTACT} )"

# --- radio services ------------------------------------------------------------------------
LIQUIDSOAP_HOST = env("LIQUIDSOAP_HOST", "liquidsoap")
LIQUIDSOAP_PORT = int(env("LIQUIDSOAP_PORT", "1234"))
ICECAST_URL = env("ICECAST_URL", "http://icecast:8000")
ICECAST_MOUNT = env("ICECAST_MOUNT", "radio.mp3")
INTERNAL_TOKEN = env("INTERNAL_TOKEN")  # Liquidsoap -> API callbacks


def ensure_dirs() -> None:
    for d in (DATA_DIR, AUDIO_DIR, RAW_DIR, TTS_DIR, COVERS_DIR, VOICES_DIR, ASSETS_DIR, TMP_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _persisted_secret(name: str, env_name: str, nbytes: int) -> str:
    """Use the env value, otherwise a random value stored in DATA_DIR."""
    value = env(env_name)
    if value:
        return value
    path = DATA_DIR / name
    if path.exists():
        return path.read_text().strip()
    value = secrets.token_urlsafe(nbytes)
    path.write_text(value)
    path.chmod(0o600)
    return value


def secret_key() -> str:
    return _persisted_secret("secret.key", "SECRET_KEY", 32)


def admin_password() -> str:
    generated = not env("ADMIN_PASSWORD")
    value = _persisted_secret("admin_password.txt", "ADMIN_PASSWORD", 12)
    if generated:
        log.warning("ADMIN_PASSWORD is not set; using the generated one in %s", DATA_DIR / "admin_password.txt")
    return value
