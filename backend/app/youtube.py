"""YouTube: playlist metadata and song search.

Uses the YouTube Data API v3 when ``YOUTUBE_API_KEY`` is set. Without a key, or when the
daily quota runs out, it falls back to yt-dlp, so the station keeps working.
"""

from __future__ import annotations

import asyncio
import logging
import re
import shutil
import time

from . import config, db
from .matching import is_clean_title, iso_duration, score_result, split_artist_title
from .net import client

log = logging.getLogger("radio.youtube")

API = "https://www.googleapis.com/youtube/v3"
_LIST_PARAM = re.compile(r"[?&]list=([A-Za-z0-9_-]+)")
_ID_ONLY = re.compile(r"^[A-Za-z0-9_-]{10,}$")
_quota_exhausted_until = 0.0


class PlaylistError(Exception):
    pass


class QuotaExceeded(Exception):
    pass


def parse_playlist_id(value: str) -> str:
    value = (value or "").strip()
    m = _LIST_PARAM.search(value)
    pid = m.group(1) if m else value
    if pid.startswith("VL"):
        pid = pid[2:]
    if not _ID_ONLY.match(pid):
        raise PlaylistError("That does not look like a YouTube Music playlist link or ID.")
    return pid


def thumb(video_id: str) -> str:
    return f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"


def _track(video_id: str, raw_title: str, channel: str, duration: float, source: str) -> dict:
    artist, title = split_artist_title(raw_title, channel)
    return {
        "video_id": video_id,
        "title": title or raw_title,
        "artist": artist,
        "duration": float(duration or 0),
        "thumbnail": thumb(video_id),
        "source": source,
    }


def _use_api() -> bool:
    return bool(config.YOUTUBE_API_KEY) and time.time() > _quota_exhausted_until


async def _api(path: str, **params) -> dict:
    global _quota_exhausted_until
    params["key"] = config.YOUTUBE_API_KEY
    r = await client().get(f"{API}/{path}", params=params)
    if r.status_code == 403 and ("quota" in r.text.lower() or "dailyLimit" in r.text):
        _quota_exhausted_until = time.time() + 3600
        log.warning("YouTube Data API quota exhausted; using yt-dlp for the next hour")
        raise QuotaExceeded()
    if r.status_code >= 400:
        try:
            reason = r.json()["error"]["message"]
        except Exception:
            reason = r.text[:200]
        raise PlaylistError(f"YouTube API error {r.status_code}: {reason}")
    return r.json()


# ---------------------------------------------------------------- yt-dlp fallback (blocking)


def _ytdlp_flat(url: str) -> dict:
    from yt_dlp import YoutubeDL

    opts = {"extract_flat": "in_playlist", "quiet": True, "no_warnings": True, "skip_download": True,
            "cachedir": str(config.DATA_DIR / "ytdlp-cache")}
    if config.YTDLP_COOKIES.exists():
        tmp = config.TMP_DIR / "cookies-flat.txt"
        shutil.copyfile(config.YTDLP_COOKIES, tmp)
        opts["cookiefile"] = str(tmp)
    with YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False) or {}


# ---------------------------------------------------------------- playlists


async def fetch_playlist(url_or_id: str) -> dict:
    """{id, name, author, thumbnail, tracks: [...], skipped, duration}"""
    pid = parse_playlist_id(url_or_id)
    api_error: PlaylistError | None = None
    if _use_api():
        try:
            return await _playlist_api(pid)
        except QuotaExceeded:
            pass
        except PlaylistError as exc:  # e.g. YouTube Music-only playlist IDs the Data API doesn't know
            log.info("Data API could not read %s (%s); trying yt-dlp", pid, exc)
            api_error = exc
    try:
        return await _playlist_ytdlp(pid)
    except PlaylistError:
        if api_error:
            raise api_error
        raise



async def _playlist_api(pid: str) -> dict:
    meta = await _api("playlists", part="snippet,contentDetails", id=pid, maxResults=1)
    if not meta.get("items"):
        raise PlaylistError(f"Playlist {pid} was not found. Is it public or unlisted?")
    snip = meta["items"][0]["snippet"]
    ids: list[str] = []
    skipped = 0
    token = None
    while True:
        params = {"part": "contentDetails,status", "playlistId": pid, "maxResults": 50}
        if token:
            params["pageToken"] = token
        page = await _api("playlistItems", **params)
        for it in page.get("items", []):
            if (it.get("status") or {}).get("privacyStatus") == "private":
                skipped += 1
                continue
            ids.append(it["contentDetails"]["videoId"])
        token = page.get("nextPageToken")
        if not token:
            break
    details: dict[str, dict] = {}
    for i in range(0, len(ids), 50):
        page = await _api("videos", part="snippet,contentDetails", id=",".join(ids[i:i + 50]), maxResults=50)
        for v in page.get("items", []):
            details[v["id"]] = v
    tracks = []
    for vid in ids:
        v = details.get(vid)
        if not v:  # deleted or blocked
            skipped += 1
            continue
        tracks.append(_track(vid, v["snippet"]["title"], v["snippet"].get("channelTitle", ""),
                             iso_duration(v["contentDetails"].get("duration", "")), "playlist"))
    thumbs = snip.get("thumbnails") or {}
    best = (thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}).get("url", "")
    return {"id": pid, "name": snip.get("title") or "Untitled playlist", "author": snip.get("channelTitle", ""),
            "thumbnail": best, "tracks": tracks, "skipped": skipped,
            "duration": sum(t["duration"] for t in tracks)}


async def _playlist_ytdlp(pid: str) -> dict:
    try:
        info = await asyncio.to_thread(_ytdlp_flat, f"https://www.youtube.com/playlist?list={pid}")
    except Exception as exc:
        raise PlaylistError(f"Could not read playlist {pid}: {str(exc)[-200:]}") from exc
    tracks, skipped = [], 0
    for e in info.get("entries") or []:
        if not e or not e.get("id") or e.get("title") in ("[Private video]", "[Deleted video]"):
            skipped += 1
            continue
        tracks.append(_track(e["id"], e.get("title", ""), e.get("channel") or e.get("uploader") or "",
                             e.get("duration") or 0, "playlist"))
    return {"id": pid, "name": info.get("title") or "Untitled playlist",
            "author": info.get("channel") or info.get("uploader") or "",
            "thumbnail": tracks[0]["thumbnail"] if tracks else "", "tracks": tracks, "skipped": skipped,
            "duration": sum(t["duration"] for t in tracks)}


# ---------------------------------------------------------------- search


async def find_song(artist: str, title: str, duration_hint: float = 0.0) -> dict | None:
    """Find the YouTube video for a song (cached). Returns a track dict or None."""
    key = f"{artist}|{title}".lower()
    cached = await db.cache_get("ytsearch", key, max_age_days=120)
    if cached is not None:
        return cached or None
    results: list[tuple[str, str, str, float]] = []  # (id, title, channel, duration)
    if _use_api():
        try:
            found = await _api("search", part="snippet", q=f"{artist} - {title}", type="video",
                               videoCategoryId="10", maxResults=6)
            ids = [it["id"]["videoId"] for it in found.get("items", []) if it.get("id", {}).get("videoId")]
            if ids:
                det = await _api("videos", part="snippet,contentDetails", id=",".join(ids))
                results = [(v["id"], v["snippet"]["title"], v["snippet"].get("channelTitle", ""),
                            iso_duration(v["contentDetails"].get("duration", ""))) for v in det.get("items", [])]
        except (QuotaExceeded, PlaylistError) as exc:
            log.debug("API search failed (%s), using yt-dlp", exc)
    if not results:
        try:
            info = await asyncio.to_thread(_ytdlp_flat, f"ytsearch6:{artist} - {title}")
            results = [(e["id"], e.get("title", ""), e.get("channel") or e.get("uploader") or "", e.get("duration") or 0)
                       for e in info.get("entries") or [] if e and e.get("id")]
        except Exception as exc:
            log.warning("Search failed for %s - %s: %s", artist, title, exc)
            return None
    best, best_score = None, 2.5
    for vid, vtitle, channel, dur in results:
        s = score_result(artist, title, vtitle, channel, dur, duration_hint)
        if s > best_score:
            best, best_score = (vid, vtitle, channel, dur), s
    track = None
    if best:
        track = {**_track(best[0], best[1], best[2], best[3], "related"), "artist": artist, "title": title}
    await db.cache_set("ytsearch", key, track or {})
    return track


async def youtube_mix(video_id: str) -> list[dict]:
    """YouTube's own "Mix" (radio) for a video: related songs as ready-to-play tracks (cached)."""
    cached = await db.cache_get("ytmix", video_id, max_age_days=7)
    if cached is not None:
        return cached
    try:
        info = await asyncio.to_thread(_ytdlp_flat, f"https://www.youtube.com/watch?v={video_id}&list=RD{video_id}")
    except Exception as exc:
        log.warning("Mix lookup failed for %s: %s", video_id, exc)
        return []
    out = []
    for e in info.get("entries") or []:
        if e and e.get("id") and e["id"] != video_id:
            t = _track(e["id"], e.get("title", ""), e.get("channel") or e.get("uploader") or "",
                       e.get("duration") or 0, "related")
            if is_clean_title(t["title"]):
                out.append(t)
    await db.cache_set("ytmix", video_id, out)
    return out
