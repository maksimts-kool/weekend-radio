"""PostgreSQL storage: settings, schedule, playlist library, shows, play history, lookup caches."""

from __future__ import annotations

import copy
import json
import logging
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
        "{greeting}! Вы слушаете {station}. Сегодня {weekday}, и впереди {duration} музыки "
        "из плейлиста «{playlist}»{plus_related}. Начинаем: {first_artist} — «{first_title}».\n"
        "Привет! Это {station}, и вы как раз вовремя: впереди {duration} музыки из плейлиста "
        "«{playlist}»{plus_related}. Первым звучит трек «{first_title}», исполнитель — {first_artist}."
    ),
    "playlist": (
        "Вы слушаете {station}. Возвращаемся к плейлисту «{playlist}». В эфире: {first_artist} — «{first_title}».\n"
        "Снова плейлист «{playlist}». Дальше — трек «{first_title}», исполнитель — {first_artist}."
    ),
    "related": (
        "А теперь немного открытий: похожая музыка для тех, кому нравятся {seeds}. "
        "Начинаем: {first_artist} — «{first_title}».\n"
        "Вы на волне {station}. Дальше — похожие треки, подобранные под {seeds}. "
        "Первый из них — «{first_title}», исполнитель — {first_artist}."
    ),
    "break": (
        "Вы слушаете {station}. Продолжаем плейлист «{playlist}». В эфире: {first_artist} — «{first_title}».\n"
        "Это {station}. Дальше в программе — трек «{first_title}», исполнитель — {first_artist}."
    ),
    "outro": (
        "На этом наш эфир подходит к концу. Спасибо, что провели {this_daypart} с {station}! "
        "{next_show_line} До встречи!\n"
        "Это был {station}. Спасибо, что были с нами. {next_show_line} Всего доброго!"
    ),
}

# Short station IDs played between songs, voiced with "jingle" processing.
DEFAULT_JINGLES = (
    "{station}!\n"
    "Музыка выходного дня. {station}!\n"
    "Пятница, суббота, воскресенье — {station}!\n"
    "Только лучшая музыка. {station}!\n"
    "Вы слушаете {station}!"
)

DEFAULT_SETTINGS: dict[str, Any] = {
    "station_name": "SBA Weekend Radio",
    "station_spoken": "Эс-Би-Эй Уикенд Радио",  # how the announcer pronounces it
    "tagline": "Пятница, суббота и воскресенье. Два часа музыки, которую мы любим.",
    "tts_engine": "piper",  # piper | espeak
    "voice": "ru_RU-dmitri-medium",
    "voice_cyrillic": "ru_RU-dmitri-medium",  # only used when the main voice is not Russian
    "music_bed": True,  # instrumental under announcements, ducked under the voice
    "jingle_every": 4,  # a station ID after every N songs (0 = off)
    "jingle_music": "songs",  # songs = ride on hooks of tonight's songs; generated = synth backing
    "jingles": DEFAULT_JINGLES,
    "prep_lead_minutes": 180,
    # Which services suggest related songs.
    "related_listenbrainz": True,
    "related_deezer": True,
    "related_youtube_mix": "fallback",  # off | fallback (only when the others run short) | always
    "related_max_per_artist": 2,
    "related_min_seconds": 90,
    "related_max_seconds": 480,
    "cache_days": 21,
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
    log.info("Database ready")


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
    return days


async def save_day(name: str, patch: dict[str, Any]) -> dict[str, Any]:
    days = await get_days()
    days[name].update({k: v for k, v in patch.items() if k in DEFAULT_DAY})
    await kv_set("days", days)
    return days[name]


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
           FROM shows ORDER BY scheduled_start DESC LIMIT %s""",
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
