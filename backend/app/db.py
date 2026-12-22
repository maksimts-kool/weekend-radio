"""PostgreSQL storage: settings, schedule, playlist library, shows, play history, lookup caches."""

from __future__ import annotations

import copy
import json
import logging
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Any

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from . import config
from .schedule import DAY_NAMES

log = logging.getLogger("radio.db")

# Announcer scripts (Russian). One version per line; each show picks one at random.
# Names are kept in the nominative ("{first_artist} — «{first_title}»") so any artist fits.
DEFAULT_TEMPLATES = {
    "intro": (
        "{greeting}! Вы слушаете {station}. Сегодня {weekday}, и впереди {duration} отличной музыки "
        "из плейлиста «{playlist}»{plus_extra}{plus_related}{plus_favorites}. Открывает эфир: {first_artist} — «{first_title}».\n"
        "{greeting}! В эфире {station} — устраивайтесь поудобнее! Впереди {duration} музыки из плейлиста "
        "«{playlist}»{plus_extra}{plus_related}{plus_favorites}. Начинаем: {first_artist} — «{first_title}».\n"
        "Привет! Это {station}, и вы как раз вовремя: впереди {duration} любимой музыки из плейлиста "
        "«{playlist}»{plus_extra}{plus_related}{plus_favorites}. Первым звучит: {first_artist} — «{first_title}»."
    ),
    "playlist": (
        "Вы слушаете {station}. Возвращаемся к плейлисту «{playlist}»! В эфире: {first_artist} — «{first_title}».\n"
        "Снова основной плейлист «{playlist}» на {station}. Продолжаем: {first_artist} — «{first_title}»."
    ),
    "extra": (
        "А теперь музыка из плейлиста «{extra_playlist}» на {station}. Слушаем: {first_artist} — «{first_title}».\n"
        "Вы на волне {station}. Время подборки «{extra_playlist}» — в эфире: {first_artist} — «{first_title}»."
    ),
    "related": (
        "А теперь немного музыкальных открытий: треки на одной волне с {seeds}. "
        "Слушаем: {first_artist} — «{first_title}».\n"
        "Вы на волне {station}. Дальше — похожая музыка для тех, кому близки {seeds}. "
        "Открывает подборку: {first_artist} — «{first_title}»."
    ),
    "break": (
        "Вы слушаете {station}. Продолжаем плейлист «{playlist}» — в эфире: {first_artist} — «{first_title}».\n"
        "Это {station}, оставайтесь с нами! Дальше звучит: {first_artist} — «{first_title}»."
    ),
    "favorites": (
        "А теперь — выбор слушателей! Самые любимые треки по вашим отметкам на сайте {station}. "
        "Открывает рубрику: {first_artist} — «{first_title}».\n"
        "Время ваших фаворитов на {station}: звучат треки, которые набрали больше всего сердечек. "
        "Начинаем: {first_artist} — «{first_title}»."
    ),
    "requests": (
        "А теперь — заявки наших слушателей на {station}! "
        "Открывает рубрику: {first_artist} — «{first_title}».\n"
        "Время музыкальных заявок на {station}! Вы просили — мы ставим. "
        "Первым звучит: {first_artist} — «{first_title}»."
    ),
    "outro": (
        "На этом наш эфир подходит к концу. Спасибо, что провели {this_daypart} вместе с {station}! "
        "{next_show_line} Хорошего настроения и до встречи!\n"
        "Спасибо, что были на волне {station}! {next_show_line} До скорой встречи в эфире!"
    ),
}

# Short station IDs played between songs, voiced with "jingle" processing.
DEFAULT_JINGLES = (
    "{station}!\n"
    "Музыка выходного дня — {station}!\n"
    "Пятница, суббота, воскресенье — {station}!\n"
    "На одной волне с вами — {station}!\n"
    "Вы слушаете {station}!"
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "station_name": "SBA Weekend Radio",
    "station_spoken": "Эс Би Эй Уикенд Радио",  # how the announcer pronounces it
    "tagline": "Пятница, суббота и воскресенье. Два часа музыки, которую мы любим.",
    "tts_engine": "piper",  # piper | espeak
    "voice": "ru_RU-irina-medium",
    "voice_cyrillic": "ru_RU-irina-medium",  # only used when the main voice is not Russian
    "music_bed": True,  # instrumental under announcements, ducked under the voice
    "bed_style": "lounge",  # lounge | deep | ambient
    "jingle_every": 4,  # a station ID after every N songs (0 = off)
    "jingle_music": "songs",  # songs = ride on hooks of tonight's songs; generated = synth backing
    "jingles": DEFAULT_JINGLES,
    "no_repeat_days": 30,  # a playlist song airs at most once in this many days (0 = off)
    "prep_lead_minutes": 180,
    # Which services suggest related songs.
    "related_listenbrainz": True,
    "related_deezer": True,
    "related_youtube_mix": "fallback",  # off | fallback (only when the others run short) | always
    "related_max_per_artist": 2,
    "related_min_seconds": 90,
    "related_max_seconds": 480,
    "cache_days": 21,
    # "Most favorited" section: songs listeners liked on the radio page.
    "favorites_min_likes": 2,  # a song needs at least this many likes to be played
    "favorites_days": 0,  # count likes from the last N days (0 = all time)
    "favorites_rest_days": 6,  # a favorite that aired in the last N days waits its turn
    "favorites_max_per_artist": 2,
    "favorites_order": "countdown",  # countdown = most liked plays last; top = most liked first
    # Listener song requests (site + Telegram).
    "requests_enabled": True,
    "requests_auto_approve": True,  # False = an admin approves each request first
    "requests_max_per_user": 2,  # active requests, or requests played within the last 6 hours, per listener
    "requests_max_seconds": 420,  # longest song that can be requested
    "requests_cooldown_minutes": 10,  # wait between two requests of one listener (0 = off)
    "templates": DEFAULT_TEMPLATES,
}

DEFAULT_DAY = {
    "enabled": True,
    "source": "rotation",  # rotation = from the 2-month library, fixed = playlist_url below
    "rotation_offset": 0,  # 0 = current period, 1 = previous, 2 = two back
    "playlist_url": "",  # only used when source == "fixed"
    "playlist_name": "",
    "start_time": "20:00",
    "duration_min": 120,
    "sections": 3,
    "shuffle": False,
    "long_playlist": "rotate",  # rotate = fit the show, least recently aired first; all = play everything
    "favorites_min": 15,  # minutes of "most favorited" songs at the end of the show (0 = none)
    "extra_playlists": [],  # additional playlists mixed into the show: [{"url", "playlist_id", "name", "share_pct", ...}]
}

DEFAULT_DAYS = {
    "friday": {**DEFAULT_DAY, "start_time": "20:00", "rotation_offset": 0},
    "saturday": {**DEFAULT_DAY, "start_time": "20:00", "rotation_offset": 1},
    "sunday": {**DEFAULT_DAY, "start_time": "18:00", "rotation_offset": 2},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value JSONB NOT NULL
);
CREATE TABLE IF NOT EXISTS playlists (
    period      TEXT PRIMARY KEY,           -- '2026-11' = Nov–Dec 2026
    url         TEXT NOT NULL,
    playlist_id TEXT NOT NULL,
    name        TEXT NOT NULL DEFAULT '',
    thumbnail   TEXT NOT NULL DEFAULT '',
    track_count INTEGER NOT NULL DEFAULT 0,
    duration    INTEGER NOT NULL DEFAULT 0,
    checked_at  TIMESTAMPTZ
);
CREATE TABLE IF NOT EXISTS shows (
    id              TEXT PRIMARY KEY,
    day             TEXT NOT NULL,
    scheduled_start TIMESTAMPTZ NOT NULL,
    duration_min    INTEGER NOT NULL,
    manual          BOOLEAN NOT NULL DEFAULT FALSE,
    status          TEXT NOT NULL,
    playlist_id     TEXT,
    playlist_name   TEXT,
    timeline        JSONB,
    error           TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    started_at      TIMESTAMPTZ,
    ended_at        TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS shows_start ON shows (scheduled_start);
CREATE TABLE IF NOT EXISTS plays (
    video_id  TEXT NOT NULL,
    show_id   TEXT NOT NULL,
    played_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (video_id, show_id)
);
CREATE INDEX IF NOT EXISTS plays_video ON plays (video_id, played_at);
-- Listener likes. A listener is an anonymous id kept in the signed session cookie.
CREATE TABLE IF NOT EXISTS liked_tracks (
    video_id       TEXT PRIMARY KEY,
    title          TEXT NOT NULL,
    artist         TEXT NOT NULL,
    thumbnail      TEXT NOT NULL DEFAULT '',
    duration       REAL NOT NULL DEFAULT 0,
    hidden         BOOLEAN NOT NULL DEFAULT FALSE,  -- left out of the "most favorited" section
    first_liked_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS likes (
    video_id   TEXT NOT NULL,
    listener   TEXT NOT NULL,
    ip_hash    TEXT NOT NULL DEFAULT '',
    show_id    TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (video_id, listener)
);
CREATE INDEX IF NOT EXISTS likes_listener ON likes (listener, created_at);
CREATE INDEX IF NOT EXISTS likes_ip ON likes (video_id, ip_hash);
-- Listener song requests (from the site or Telegram).
CREATE TABLE IF NOT EXISTS song_requests (
    id             BIGSERIAL PRIMARY KEY,
    video_id       TEXT NOT NULL,
    title          TEXT NOT NULL,
    artist         TEXT NOT NULL,
    thumbnail      TEXT NOT NULL DEFAULT '',
    duration       REAL NOT NULL DEFAULT 0,
    requester_id   TEXT NOT NULL,
    requester_name TEXT NOT NULL DEFAULT '',
    source         TEXT NOT NULL DEFAULT 'site',
    status         TEXT NOT NULL DEFAULT 'queued',
    show_id        TEXT NOT NULL DEFAULT '',
    note           TEXT NOT NULL DEFAULT '',
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    played_at      TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS song_requests_status ON song_requests (status, created_at);
CREATE INDEX IF NOT EXISTS song_requests_requester ON song_requests (requester_id, created_at);
CREATE TABLE IF NOT EXISTS lookup_cache (
    kind       TEXT NOT NULL,               -- musicbrainz2 | listenbrainz | deezer | ytsearch | ytmix
    key        TEXT NOT NULL,
    value      JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (kind, key)
);
"""

pool: AsyncConnectionPool | None = None


async def open_pool() -> None:
    global pool
    pool = AsyncConnectionPool(
        config.DATABASE_URL, min_size=1, max_size=8, open=False, kwargs={"row_factory": dict_row}
    )
    await pool.open(wait=True, timeout=60)
    async with pool.connection() as conn:
        await conn.execute(SCHEMA)
    await _migrate_audio_defaults()
    log.info("Database ready")


async def _migrate_audio_defaults() -> None:
    """One-time upgrade from the old default voice (dmitri) and stiff 'исполнитель —' scripts."""
    if await kv_get("audio_v2_migrated"):
        return
    stored = await kv_get("settings")
    if isinstance(stored, dict):
        changed = False
        if stored.get("voice") == "ru_RU-dmitri-medium":
            stored["voice"] = DEFAULT_SETTINGS["voice"]
            changed = True
        if stored.get("voice_cyrillic") == "ru_RU-dmitri-medium":
            stored["voice_cyrillic"] = DEFAULT_SETTINGS["voice_cyrillic"]
            changed = True
        if stored.get("station_spoken") == "Эс-Би-Эй Уикенд Радио":
            stored["station_spoken"] = DEFAULT_SETTINGS["station_spoken"]
            changed = True
        tpls = stored.get("templates")
        if isinstance(tpls, dict):
            for k, old_marker in (("intro", "исполнитель —"), ("playlist", "исполнитель —"),
                                  ("related", "исполнитель —"), ("break", "исполнитель —"),
                                  ("favorites", "исполнитель —"), ("outro", "Это был {station}")):
                if old_marker in str(tpls.get(k, "")):
                    tpls[k] = DEFAULT_TEMPLATES[k]
                    changed = True
        if changed:
            await kv_set("settings", stored)
    await kv_set("audio_v2_migrated", True)


async def close_pool() -> None:
    if pool:
        await pool.close()


async def fetch(sql: str, *args: Any) -> list[dict]:
    assert pool, "database not open"
    async with pool.connection() as conn:
        cur = await conn.execute(sql, args)
        return await cur.fetchall() if cur.description else []


async def fetchone(sql: str, *args: Any) -> dict | None:
    rows = await fetch(sql, *args)
    return rows[0] if rows else None


async def execute(sql: str, *args: Any) -> None:
    assert pool, "database not open"
    async with pool.connection() as conn:
        await conn.execute(sql, args)


def now_iso() -> str:
    return datetime.now(config.TZ).isoformat(timespec="seconds")


def _iso(v: Any) -> Any:
    return v.astimezone(config.TZ).isoformat(timespec="seconds") if isinstance(v, datetime) else v


# ---------------------------------------------------------------- key/value


async def kv_get(key: str, default: Any = None) -> Any:
    row = await fetchone("SELECT value FROM kv WHERE key = %s", key)
    return row["value"] if row else default


async def kv_set(key: str, value: Any) -> None:
    await execute(
        "INSERT INTO kv (key, value) VALUES (%s, %s) ON CONFLICT (key) DO UPDATE SET value = EXCLUDED.value",
        key, Jsonb(value),
    )


async def get_settings() -> dict[str, Any]:
    stored = await kv_get("settings", {}) or {}
    merged = copy.deepcopy(DEFAULT_SETTINGS)
    for k, v in stored.items():
        if k == "templates" and isinstance(v, dict):
            merged["templates"].update({tk: tv for tk, tv in v.items() if tk in DEFAULT_TEMPLATES})
        elif k in merged:
            merged[k] = v
    return merged


async def save_settings(patch: dict[str, Any]) -> dict[str, Any]:
    current = await get_settings()
    for k, v in patch.items():
        if k not in DEFAULT_SETTINGS:
            continue
        if k == "templates" and isinstance(v, dict):
            current["templates"].update({tk: str(tv) for tk, tv in v.items() if tk in DEFAULT_TEMPLATES})
        else:
            current[k] = v
    await kv_set("settings", current)
    return current


async def get_days() -> dict[str, dict[str, Any]]:
    stored = await kv_get("days", {}) or {}
    days = copy.deepcopy(DEFAULT_DAYS)
    for name in DAY_NAMES:
        if isinstance(stored.get(name), dict):
            days[name].update({k: v for k, v in stored[name].items() if k in DEFAULT_DAY})
        if not isinstance(days[name].get("extra_playlists"), list):
            days[name]["extra_playlists"] = []
    return days


async def save_day(name: str, patch: dict[str, Any]) -> dict[str, Any]:
    days = await get_days()
    days[name].update({k: v for k, v in patch.items() if k in DEFAULT_DAY})
    await kv_set("days", days)
    return days[name]


def _default_extra_days() -> dict[str, dict[str, Any]]:
    return {d: {"enabled": False, "share_pct": 20} for d in DAY_NAMES}


def _normalize_extra_record(raw: dict[str, Any]) -> dict[str, Any]:
    days_in = raw.get("days") if isinstance(raw.get("days"), dict) else {}
    days_out: dict[str, dict[str, Any]] = {}
    for d in DAY_NAMES:
        dc = days_in.get(d) if isinstance(days_in.get(d), dict) else {}
        days_out[d] = {
            "enabled": bool(dc.get("enabled", False)),
            "share_pct": max(1, min(90, int(dc.get("share_pct") or 20))),
        }
    return {
        "playlist_id": str(raw.get("playlist_id") or ""),
        "url": str(raw.get("url") or ""),
        "name": str(raw.get("name") or ""),
        "thumbnail": str(raw.get("thumbnail") or ""),
        "track_count": int(raw.get("track_count") or 0),
        "duration": int(raw.get("duration") or 0),
        "days": days_out,
    }


async def get_extra_playlists() -> list[dict[str, Any]]:
    """Playlist-centric list of additional playlists and which days/shares each plays on."""
    stored = await kv_get("extra_playlists")
    if isinstance(stored, list):
        return [_normalize_extra_record(e) for e in stored if isinstance(e, dict) and e.get("playlist_id")]
    # One-time projection from legacy per-day storage if present.
    days = await get_days()
    by_id: dict[str, dict[str, Any]] = {}
    for d in DAY_NAMES:
        for ep in days[d].get("extra_playlists") or []:
            if not isinstance(ep, dict):
                continue
            pid = str(ep.get("playlist_id") or ep.get("url") or "")
            if not pid:
                continue
            rec = by_id.setdefault(pid, _normalize_extra_record({**ep, "playlist_id": pid, "days": _default_extra_days()}))
            rec["days"][d] = {"enabled": True, "share_pct": max(1, min(90, int(ep.get("share_pct") or 20)))}
    return list(by_id.values())


async def save_extra_playlists(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Persist additional playlists and project active entries onto each day's schedule."""
    normalized = [_normalize_extra_record(e) for e in items]
    await kv_set("extra_playlists", normalized)
    days = await get_days()
    for d in DAY_NAMES:
        days[d]["extra_playlists"] = [
            {
                "url": e["url"],
                "playlist_id": e["playlist_id"],
                "name": e["name"],
                "thumbnail": e["thumbnail"],
                "track_count": e["track_count"],
                "duration": e["duration"],
                "share_pct": e["days"][d]["share_pct"],
            }
            for e in normalized
            if e["days"][d]["enabled"]
        ]
    await kv_set("days", days)
    return normalized


async def refresh_extra_playlist_metadata(pl: dict) -> None:
    """Update stored metadata for an additional playlist after fetching it from YouTube."""
    pid = pl.get("id")
    if not pid:
        return
    items = await get_extra_playlists()
    idx = next((i for i, e in enumerate(items) if e["playlist_id"] == pid), None)
    if idx is None:
        return
    cur = items[idx]
    refreshed = {
        **cur,
        "url": f"https://music.youtube.com/playlist?list={pid}",
        "name": pl.get("name", cur["name"]),
        "thumbnail": pl.get("thumbnail", cur["thumbnail"]),
        "track_count": len(pl.get("tracks") or []),
        "duration": round(float(pl.get("duration") or 0)),
    }
    if refreshed == cur:
        return
    updated = [e if i != idx else refreshed for i, e in enumerate(items)]
    await save_extra_playlists(updated)


async def refresh_fixed_playlist_name(day: str, playlist_id: str, name: str) -> None:
    """Update a day's stored fixed-playlist name if it still points to ``playlist_id``."""
    if not playlist_id or not name:
        return
    days = await get_days()
    cfg = days.get(day)
    if not cfg or cfg.get("source") != "fixed" or cfg.get("playlist_name") == name:
        return
    url = (cfg.get("playlist_url") or "").strip()
    if not url or playlist_id not in url:
        return
    days[day]["playlist_name"] = name
    await kv_set("days", days)


# ---------------------------------------------------------------- playlist library


async def get_library() -> list[dict]:
    rows = await fetch("SELECT * FROM playlists ORDER BY period DESC")
    return [{**r, "checked_at": _iso(r["checked_at"])} for r in rows]


async def save_library_entry(e: dict) -> None:
    await execute(
        """INSERT INTO playlists (period, url, playlist_id, name, thumbnail, track_count, duration, checked_at)
           VALUES (%s, %s, %s, %s, %s, %s, %s, now())
           ON CONFLICT (period) DO UPDATE SET url = EXCLUDED.url, playlist_id = EXCLUDED.playlist_id,
             name = EXCLUDED.name, thumbnail = EXCLUDED.thumbnail, track_count = EXCLUDED.track_count,
             duration = EXCLUDED.duration, checked_at = now()""",
        e["period"], e["url"], e["playlist_id"], e.get("name", ""), e.get("thumbnail", ""),
        int(e.get("track_count") or 0), int(e.get("duration") or 0),
    )


async def refresh_library_metadata(period: str, pl: dict) -> None:
    """Update stored metadata for a library playlist after fetching it from YouTube."""
    pid = pl.get("id")
    if not period or not pid:
        return
    await execute(
        """UPDATE playlists
           SET name = %s, thumbnail = %s, track_count = %s, duration = %s, checked_at = now()
           WHERE period = %s AND playlist_id = %s""",
        pl.get("name", ""), pl.get("thumbnail", ""), len(pl.get("tracks") or []),
        round(float(pl.get("duration") or 0)), period, pid,
    )


async def delete_library_entry(period: str) -> None:
    await execute("DELETE FROM playlists WHERE period = %s", period)


# ---------------------------------------------------------------- play history


async def record_play(video_id: str, show_id: str) -> None:
    await execute(
        "INSERT INTO plays (video_id, show_id) VALUES (%s, %s) ON CONFLICT (video_id, show_id) DO UPDATE SET played_at = now()",
        video_id, show_id,
    )


async def last_played(video_ids: list[str]) -> dict[str, float]:
    if not video_ids:
        return {}
    rows = await fetch(
        "SELECT video_id, EXTRACT(EPOCH FROM MAX(played_at))::float AS t FROM plays WHERE video_id = ANY(%s) GROUP BY video_id",
        video_ids,
    )
    return {r["video_id"]: r["t"] for r in rows}


async def recently_played_ids(days: int, before: datetime | None = None) -> set[str]:
    """Video ids that aired within ``days`` days before ``before`` (default: now). 0 days = none."""
    if days <= 0:
        return set()
    if before is not None:
        rows = await fetch(
            "SELECT DISTINCT video_id FROM plays WHERE played_at > (%s::timestamptz - make_interval(days => %s))",
            before, days,
        )
    else:
        rows = await fetch(
            "SELECT DISTINCT video_id FROM plays WHERE played_at > (now() - make_interval(days => %s))",
            days,
        )
    return {r["video_id"] for r in rows}


# ---------------------------------------------------------------- likes


async def like(item: dict, listener: str, ip_hash: str, show_id: str, per_ip: int) -> bool:
    """Record a like. False when this address already liked the song ``per_ip`` times."""
    vid = item["video_id"]
    if await fetchone("SELECT 1 FROM likes WHERE video_id = %s AND listener = %s", vid, listener):
        return True
    row = await fetchone("SELECT count(*) AS n FROM likes WHERE video_id = %s AND ip_hash = %s", vid, ip_hash)
    if ip_hash and row and row["n"] >= per_ip:
        return False
    await execute(
        """INSERT INTO liked_tracks (video_id, title, artist, thumbnail, duration) VALUES (%s, %s, %s, %s, %s)
           ON CONFLICT (video_id) DO UPDATE SET title = EXCLUDED.title, artist = EXCLUDED.artist,
             thumbnail = EXCLUDED.thumbnail, duration = EXCLUDED.duration""",
        vid, item.get("title") or "", item.get("artist") or "", item.get("thumbnail") or "",
        float(item.get("duration") or 0),
    )
    await execute(
        "INSERT INTO likes (video_id, listener, ip_hash, show_id) VALUES (%s, %s, %s, %s) ON CONFLICT DO NOTHING",
        vid, listener, ip_hash, show_id,
    )
    return True


async def unlike(video_id: str, listener: str) -> None:
    await execute("DELETE FROM likes WHERE video_id = %s AND listener = %s", video_id, listener)


async def like_counts(video_ids: list[str]) -> dict[str, int]:
    if not video_ids:
        return {}
    rows = await fetch(
        "SELECT video_id, count(*)::int AS n FROM likes WHERE video_id = ANY(%s) GROUP BY video_id", video_ids)
    return {r["video_id"]: r["n"] for r in rows}


async def liked_by(listener: str, limit: int = 2000) -> list[str]:
    rows = await fetch(
        "SELECT video_id FROM likes WHERE listener = %s ORDER BY created_at DESC LIMIT %s", listener, limit)
    return [r["video_id"] for r in rows]


async def favorite_ranking(days: int, limit: int = 200) -> list[dict]:
    """Liked songs, most liked first. ``likes`` counts the last ``days`` days (0 = all time)."""
    rows = await fetch(
        """SELECT t.video_id, t.title, t.artist, t.thumbnail, t.duration, t.hidden,
                  count(*) FILTER (WHERE %s = 0 OR l.created_at > now() - make_interval(days => %s))::int AS likes,
                  count(*)::int AS total_likes,
                  max(l.created_at) AS last_liked,
                  (SELECT max(p.played_at) FROM plays p WHERE p.video_id = t.video_id) AS last_aired
           FROM liked_tracks t JOIN likes l ON l.video_id = t.video_id
           GROUP BY t.video_id
           ORDER BY likes DESC, total_likes DESC, last_liked DESC
           LIMIT %s""",
        days, days, limit,
    )
    return [{k: _iso(v) for k, v in r.items()} for r in rows]


async def set_favorite_hidden(video_id: str, hidden: bool) -> None:
    await execute("UPDATE liked_tracks SET hidden = %s WHERE video_id = %s", hidden, video_id)


async def clear_likes(video_id: str) -> None:
    await execute("DELETE FROM likes WHERE video_id = %s", video_id)


# ---------------------------------------------------------------- song requests

ACTIVE_REQUEST_STATUSES = ("pending", "queued", "playing")
_REQUEST_COLUMNS = {"status", "show_id", "played_at", "duration", "title", "artist", "thumbnail", "note"}


def _request(row: dict | None) -> dict | None:
    return {k: _iso(v) for k, v in row.items()} if row else None


async def create_request(track: dict, requester_id: str, requester_name: str, source: str, status: str,
                         show_id: str = "", note: str = "") -> dict:
    row = await fetchone(
        """INSERT INTO song_requests (video_id, title, artist, thumbnail, duration, requester_id, requester_name,
                                      source, status, show_id, note)
           VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING *""",
        track["video_id"], track.get("title") or "", track.get("artist") or "", track.get("thumbnail") or "",
        float(track.get("duration") or 0), str(requester_id), requester_name or "", source, status, show_id, note,
    )
    return _request(row)  # type: ignore[return-value]


async def get_request(req_id: int) -> dict | None:
    return _request(await fetchone("SELECT * FROM song_requests WHERE id = %s", req_id))


async def list_requests(statuses: Sequence[str] | None = None, limit: int = 100) -> list[dict]:
    """Requests, newest first. Filtering by active statuses only gives the queue, oldest first."""
    if statuses and set(statuses) <= set(ACTIVE_REQUEST_STATUSES):
        rows = await fetch(
            "SELECT * FROM song_requests WHERE status = ANY(%s) ORDER BY id ASC LIMIT %s", list(statuses), limit)
    elif statuses:
        rows = await fetch(
            "SELECT * FROM song_requests WHERE status = ANY(%s) ORDER BY created_at DESC, id DESC LIMIT %s",
            list(statuses), limit)
    else:
        rows = await fetch("SELECT * FROM song_requests ORDER BY created_at DESC, id DESC LIMIT %s", limit)
    return [_request(r) for r in rows]  # type: ignore[misc]


async def list_user_requests(requester_id: str, limit: int = 25) -> list[dict]:
    """One listener's requests, whatever their status, newest first."""
    rows = await fetch(
        "SELECT * FROM song_requests WHERE requester_id = %s ORDER BY created_at DESC, id DESC LIMIT %s",
        str(requester_id), limit)
    return [_request(r) for r in rows]  # type: ignore[misc]


async def queued_requests(limit: int = 20) -> list[dict]:
    rows = await fetch("SELECT * FROM song_requests WHERE status = 'queued' ORDER BY id ASC LIMIT %s", limit)
    return [_request(r) for r in rows]  # type: ignore[misc]


async def update_request(req_id: int, **fields: Any) -> dict | None:
    fields = {k: v for k, v in fields.items() if k in _REQUEST_COLUMNS}
    if not fields:
        return await get_request(req_id)
    values = [datetime.now(timezone.utc) if k == "played_at" and v == "now" else v for k, v in fields.items()]
    cols = ", ".join(f"{k} = %s" for k in fields)
    return _request(await fetchone(f"UPDATE song_requests SET {cols} WHERE id = %s RETURNING *", *values, req_id))


async def delete_request(req_id: int) -> None:
    await execute("DELETE FROM song_requests WHERE id = %s", req_id)


async def user_recent_request_stats(requester_id: str, window_hours: int = 6) -> dict:
    """How many requests count against a listener's limit, and when they last made one.

    Counts requests that are still waiting/playing, or that were made within ``window_hours``;
    rejected ones never count.
    """
    row = await fetchone(
        """SELECT count(*)::int AS n, max(created_at) AS last_at
           FROM song_requests
           WHERE requester_id = %s AND status <> 'rejected'
             AND (status IN ('pending', 'queued', 'playing')
                  OR created_at > now() - make_interval(hours => %s))""",
        str(requester_id), window_hours,
    )
    return {"count": int((row or {}).get("n") or 0), "last_at": (row or {}).get("last_at")}


async def has_active_request_video(video_id: str) -> bool:
    row = await fetchone(
        "SELECT 1 FROM song_requests WHERE video_id = %s AND status IN ('pending', 'queued', 'playing') LIMIT 1",
        video_id,
    )
    return row is not None


# ---------------------------------------------------------------- lookup cache


async def cache_get(kind: str, key: str, max_age_days: int = 60) -> Any:
    row = await fetchone(
        "SELECT value FROM lookup_cache WHERE kind = %s AND key = %s AND created_at > now() - make_interval(days => %s)",
        kind, key, max_age_days,
    )
    return row["value"] if row else None


async def cache_set(kind: str, key: str, value: Any) -> None:
    await execute(
        """INSERT INTO lookup_cache (kind, key, value) VALUES (%s, %s, %s)
           ON CONFLICT (kind, key) DO UPDATE SET value = EXCLUDED.value, created_at = now()""",
        kind, key, Jsonb(value),
    )


# ---------------------------------------------------------------- shows


def _show(row: dict | None, with_timeline: bool = True) -> dict | None:
    if row is None:
        return None
    show = {k: _iso(v) for k, v in row.items()}
    if not with_timeline:
        show["timeline"] = None
    return show


async def get_show(show_id: str, with_timeline: bool = True) -> dict | None:
    return _show(await fetchone("SELECT * FROM shows WHERE id = %s", show_id), with_timeline)


async def list_shows(limit: int = 40) -> list[dict]:
    rows = await fetch(
        """SELECT id, day, scheduled_start, duration_min, manual, status, playlist_id, playlist_name, error,
                  created_at, started_at, ended_at, (timeline->>'total')::float AS total,
                  timeline->'playlist'->>'period_label' AS period_label
           FROM shows WHERE status <> 'deleted' ORDER BY scheduled_start DESC LIMIT %s""",
        limit,
    )
    return [_show(r, False) for r in rows]  # type: ignore[misc]


async def shows_with_status(*statuses: str) -> list[dict]:
    rows = await fetch("SELECT * FROM shows WHERE status = ANY(%s) ORDER BY scheduled_start", list(statuses))
    return [_show(r) for r in rows]  # type: ignore[misc]


async def create_show(show_id: str, day: str, start: datetime, duration_min: int, manual: bool = False) -> dict:
    await execute(
        """INSERT INTO shows (id, day, scheduled_start, duration_min, manual, status)
           VALUES (%s, %s, %s, %s, %s, 'planned') ON CONFLICT (id) DO NOTHING""",
        show_id, day, start, duration_min, manual,
    )
    return await get_show(show_id)  # type: ignore[return-value]


_SHOW_COLUMNS = {"status", "playlist_id", "playlist_name", "timeline", "error", "started_at", "ended_at", "duration_min"}


async def update_show(show_id: str, **fields: Any) -> None:
    fields = {k: v for k, v in fields.items() if k in _SHOW_COLUMNS}
    if not fields:
        return
    values = []
    for k, v in fields.items():
        if k == "timeline" and v is not None:
            v = Jsonb(v)
        elif k in ("started_at", "ended_at") and v == "now":
            v = datetime.now(timezone.utc)
        values.append(v)
    cols = ", ".join(f"{k} = %s" for k in fields)
    await execute(f"UPDATE shows SET {cols} WHERE id = %s", *values, show_id)


async def delete_show(show_id: str) -> None:
    await execute("DELETE FROM shows WHERE id = %s", show_id)


def dumps(v: Any) -> str:
    return json.dumps(v, default=str)
