"""Shared yt-dlp options: cookies, proxy and the PO-token provider.

YouTube blocks most cloud IPs (Azure, AWS, GCP…) with "Sign in to confirm you're not a bot".
Three things help, in order of how much they usually fix:

* a PO-token provider (the ``pot`` service in docker-compose; ``YTDLP_POT_URL``),
* cookies from a logged-in (throwaway) account in ``config/cookies.txt``,
* a residential proxy (``YTDLP_PROXY``).
"""

from __future__ import annotations

import shutil

from . import config

_BOT_HINT = (
    " (YouTube is blocking this server's IP. Check that the 'pot' service is running, "
    "add config/cookies.txt, or set YTDLP_PROXY. See README → Operating it.)"
)


def base_opts(cookie_copy: str) -> dict:
    """Options every yt-dlp call uses. ``cookie_copy`` names this caller's private cookie copy."""
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "cachedir": str(config.DATA_DIR / "ytdlp-cache"),
    }
    if config.YTDLP_COOKIES.exists():
        # yt-dlp writes cookies back on exit, so give it a private copy.
        tmp = config.TMP_DIR / cookie_copy
        shutil.copyfile(config.YTDLP_COOKIES, tmp)
        opts["cookiefile"] = str(tmp)
    if config.YTDLP_PROXY:
        opts["proxy"] = config.YTDLP_PROXY
    if config.YTDLP_POT_URL:
        opts["extractor_args"] = {"youtubepot-bgutilhttp": {"base_url": [config.YTDLP_POT_URL]}}
    return opts


def describe_error(exc: Exception) -> str:
    """A short, readable yt-dlp error: keep its start, where the reason is."""
    msg = " ".join(str(exc).split())
    msg = msg.removeprefix("ERROR: ")
    if "confirm you" in msg and "not a bot" in msg:
        return msg.split(". Use --cookies")[0] + _BOT_HINT
    return msg if len(msg) <= 300 else msg[:297] + "…"
