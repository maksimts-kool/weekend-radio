"""Related-song recommendations.

For each seed song:

1. **MusicBrainz** cleans up the artist/title and gives the artist's MBID.
2. **ListenBrainz** (MusicBrainz's sister project, free, no key) returns popular songs by
   artists that listeners pair with the seed artist.
3. **Deezer** (free, no key) adds songs from its "artist radio".

YouTube's own "Mix" for a seed video lives in ``youtube.youtube_mix``. Each service can be
turned on or off in the settings (``enabled``).

Everything is cached in Postgres. MusicBrainz allows about one request per second and
answers 503 when busy, so calls are spaced out and retried.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time

from . import db
from .matching import is_clean_title
from .net import client
from .planner import interleave

log = logging.getLogger("radio.recommend")

MB_API = "https://musicbrainz.org/ws/2/recording"
LB_API = "https://api.listenbrainz.org/1"
DEEZER_API = "https://api.deezer.com"

_mb_lock = asyncio.Lock()
_mb_last = 0.0
_LUCENE = re.compile(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)')


def _lucene(text: str) -> str:
    return _LUCENE.sub(r"\\\1", text)


def _song(artist: str, title: str, duration: float = 0.0, source: str = "") -> dict:
    return {"artist": artist, "title": title, "duration": float(duration or 0), "via": source}


# ---------------------------------------------------------------- MusicBrainz


async def _mb_search(query: str) -> dict | None:
    """One MusicBrainz search, spaced ≥1.1 s apart and retried when the server is busy."""
    global _mb_last
    for attempt in range(4):
        async with _mb_lock:
            wait = 1.1 - (time.monotonic() - _mb_last)
            if wait > 0:
                await asyncio.sleep(wait)
            try:
                r = await client().get(MB_API, params={"query": query, "fmt": "json", "limit": 3})
            except Exception as exc:
                log.info("MusicBrainz request failed: %s", exc)
                r = None
            _mb_last = time.monotonic()
        if r is not None and r.status_code == 200:
            return r.json()
        if r is not None and r.status_code not in (429, 503):
            log.info("MusicBrainz HTTP %s", r.status_code)
            return None
        await asyncio.sleep(2 * (attempt + 1))  # busy: back off and retry
    return None


async def canonical(artist: str, title: str) -> dict:
    """{artist, title, mbid, artist_mbid} from MusicBrainz (the input when not found)."""
    key = f"{artist}|{title}".casefold()
    cached = await db.cache_get("musicbrainz2", key, max_age_days=180)
    if cached is not None:
        return cached
    result = {"artist": artist, "title": title, "mbid": None, "artist_mbid": None}
    query = f'recording:"{_lucene(title)}" AND artist:"{_lucene(artist.split(",")[0])}"'
    data = await _mb_search(query)
    if data is None:
        return result  # don't cache failures
    for rec in data.get("recordings", []):
        if int(rec.get("score", 0)) >= 85 and rec.get("artist-credit"):
            credit = rec["artist-credit"]
            name = "".join((c.get("name") or c["artist"]["name"]) + c.get("joinphrase", "") for c in credit)
            result = {"artist": name or artist, "title": rec.get("title") or title,
                      "mbid": rec.get("id"), "artist_mbid": credit[0]["artist"]["id"]}
            break
    await db.cache_set("musicbrainz2", key, result)
    return result


# ---------------------------------------------------------------- ListenBrainz


def order_lb_radio(data: dict, seed_artist_mbid: str) -> list[dict]:
    """Flatten an LB-radio response round-robin across artists; the seed artist goes last."""
    groups = [recs for mbid, recs in data.items() if mbid != seed_artist_mbid]
    groups.append(data.get(seed_artist_mbid, []))
    for g in groups:
        g.sort(key=lambda r: -int(r.get("total_listen_count") or 0))
    return interleave(groups)


async def listenbrainz(artist_mbid: str, limit: int = 30) -> list[dict]:
    """Popular songs by artists similar to ``artist_mbid`` (ListenBrainz "LB Radio")."""
    cached = await db.cache_get("listenbrainz", artist_mbid, max_age_days=14)
    if cached is not None:
        return cached
    try:
        r = await client().get(
            f"{LB_API}/lb-radio/artist/{artist_mbid}",
            params={"mode": "easy", "max_similar_artists": 12, "max_recordings_per_artist": 3,
                    "pop_begin": 30, "pop_end": 100},
        )
        r.raise_for_status()
        recs = order_lb_radio(r.json(), artist_mbid)[:limit]
        if not recs:
            await db.cache_set("listenbrainz", artist_mbid, [])
            return []
        meta = await client().get(
            f"{LB_API}/metadata/recording/",
            params={"recording_mbids": ",".join(x["recording_mbid"] for x in recs), "inc": "artist"},
        )
        meta.raise_for_status()
        info = meta.json()
    except Exception as exc:
        log.info("ListenBrainz lookup failed for %s: %s", artist_mbid, exc)
        return []
    out = []
    for x in recs:
        m = info.get(x["recording_mbid"]) or {}
        title = (m.get("recording") or {}).get("name") or ""
        artist = (m.get("artist") or {}).get("name") or x.get("similar_artist_name") or ""
        length = ((m.get("recording") or {}).get("length") or 0) / 1000
        if artist and is_clean_title(title):
            out.append(_song(artist, title, length, "listenbrainz"))
    await db.cache_set("listenbrainz", artist_mbid, out)
    return out


# ---------------------------------------------------------------- Deezer


async def deezer(artist: str, title: str, limit: int = 25) -> list[dict]:
    """Songs from Deezer's "artist radio" for the seed's artist."""
    key = f"{artist}|{title}".casefold()
    cached = await db.cache_get("deezer", key, max_age_days=14)
    if cached is not None:
        return cached
    first_artist = artist.split(",")[0].strip()
    try:
        r = await client().get(f"{DEEZER_API}/search",
                               params={"q": f'artist:"{first_artist}" track:"{title}"', "limit": 1})
        hits = r.json().get("data") or []
        artist_id = hits[0]["artist"]["id"] if hits else None
        if artist_id is None:
            r = await client().get(f"{DEEZER_API}/search/artist", params={"q": first_artist, "limit": 1})
            found = r.json().get("data") or []
            artist_id = found[0]["id"] if found else None
        if artist_id is None:
            await db.cache_set("deezer", key, [])
            return []
        r = await client().get(f"{DEEZER_API}/artist/{artist_id}/radio", params={"limit": limit})
        tracks = r.json().get("data") or []
    except Exception as exc:
        log.info("Deezer lookup failed for %s - %s: %s", artist, title, exc)
        return []
    out = [
        _song(t["artist"]["name"], t.get("title_short") or t["title"], t.get("duration") or 0, "deezer")
        for t in tracks
        if t.get("artist", {}).get("name") and is_clean_title(t.get("title", ""))
    ]
    # Other artists first; the seed artist's own songs at the end.
    out.sort(key=lambda s: s["artist"].casefold() == first_artist.casefold())
    await db.cache_set("deezer", key, out)
    return out


# ---------------------------------------------------------------- combined


YOUTUBE_MIX_MODES = ("off", "fallback", "always")


def enabled(settings: dict) -> dict:
    """Which related-song services the settings turn on."""
    mix = settings.get("related_youtube_mix", "fallback")
    return {
        "listenbrainz": bool(settings.get("related_listenbrainz", True)),
        "deezer": bool(settings.get("related_deezer", True)),
        "youtube_mix": mix if mix in YOUTUBE_MIX_MODES else "fallback",
    }


def any_enabled(settings: dict) -> bool:
    on = enabled(settings)
    return on["listenbrainz"] or on["deezer"] or on["youtube_mix"] != "off"


async def similar(artist: str, title: str, use_listenbrainz: bool = True, use_deezer: bool = True) -> list[dict]:
    """Related songs for one seed, best sources first, sources mixed for variety."""
    if not (use_listenbrainz or use_deezer):
        return []
    canon = await canonical(artist, title)
    lists = []
    if use_listenbrainz and canon.get("artist_mbid"):
        lists.append(await listenbrainz(canon["artist_mbid"]))
    if use_deezer:
        lists.append(await deezer(canon["artist"], canon["title"]))
    return interleave([x for x in lists if x])


def sources_summary(settings: dict) -> str:
    on = enabled(settings)
    names = []
    if on["listenbrainz"]:
        names.append("ListenBrainz")
    if on["deezer"]:
        names.append("Deezer")
    if on["youtube_mix"] == "always":
        names.append("YouTube Mix")
    text = " + ".join(names)
    if on["youtube_mix"] == "fallback":
        text = f"{text} (falls back to YouTube Mix)" if text else "YouTube Mix (fallback only)"
    return text or "off"
