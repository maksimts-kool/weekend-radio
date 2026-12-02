"""HTTP + WebSocket API. The React frontend and the audio stream are served by nginx."""

from __future__ import annotations

import asyncio
import hmac
import logging
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.sessions import SessionMiddleware

from . import config, db, logbuf, net, recommend, rotation, tts, youtube
from .liquidsoap import liquidsoap
from .schedule import DAY_NAMES, occurrences
from .station import Station, resume_point

logbuf.setup_logging()
log = logging.getLogger("radio.web")
config.ensure_dirs()

station = Station()
ADMIN_PASSWORD = config.admin_password()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.open_pool()
    await station.start()
    log.info("SBA Weekend Radio API started (timezone %s)", config.TZ_NAME)
    if not config.YOUTUBE_API_KEY:
        log.warning("YOUTUBE_API_KEY is not set: using yt-dlp for playlists and search")
    if config.MUSICBRAINZ_CONTACT == "self-hosted":
        log.warning("MUSICBRAINZ_CONTACT is not set: MusicBrainz may throttle lookups")
    log.info("Related songs from %s", recommend.sources_summary(await db.get_settings()))
    yield
    await station.shutdown()
    await net.close()
    await db.close_pool()


app = FastAPI(title="SBA Weekend Radio", lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
app.add_middleware(
    SessionMiddleware, secret_key=config.secret_key(), session_cookie="wr_session",
    max_age=14 * 24 * 3600, same_site="lax", https_only=False,
)


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse({"error": exc.detail}, status_code=exc.status_code)


async def body(request: Request) -> dict:
    """Request JSON as a dict (400 instead of a crash on bad input)."""
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(400, "Request body must be JSON")
    if not isinstance(data, dict):
        raise HTTPException(400, "Request body must be a JSON object")
    return data


def require_admin(request: Request) -> None:
    if not request.session.get("admin"):
        raise HTTPException(status_code=401, detail="Login required")


def _int(value, lo: int, hi: int, name: str) -> int:
    try:
        v = int(value)
    except (TypeError, ValueError):
        raise HTTPException(400, f"{name} must be a number")
    if not lo <= v <= hi:
        raise HTTPException(400, f"{name} must be between {lo} and {hi}")
    return v


# ====================================================================== public


@app.get("/healthz")
async def healthz() -> dict:
    return {"ok": True, "on_air": station.broadcast.on_air}


@app.get("/api/now")
async def api_now() -> dict:
    return await station.now_payload()


@app.websocket("/ws")
async def ws(websocket: WebSocket) -> None:
    """Live "now playing" updates: a full payload on connect and on every change."""
    await websocket.accept()
    station.hub.clients.add(websocket)
    try:
        await websocket.send_json(await station.now_payload())
        while True:
            # Clients may send "ping"; we answer with a fresh payload.
            msg = await asyncio.wait_for(websocket.receive_text(), timeout=60)
            if msg == "ping":
                await websocket.send_json(await station.now_payload())
    except (WebSocketDisconnect, asyncio.TimeoutError, RuntimeError):
        pass
    finally:
        station.hub.clients.discard(websocket)


@app.post("/api/internal/track")
async def liquidsoap_track(request: Request) -> dict:
    """Liquidsoap's track-change callback (see liquidsoap/radio.liq)."""
    if config.INTERNAL_TOKEN and not hmac.compare_digest(
        request.headers.get("x-token", ""), config.INTERNAL_TOKEN
    ):
        raise HTTPException(403, "Bad token")
    data = await body(request)
    try:
        index = int(data.get("index", -1))
        cue = float(data.get("cue_in") or 0)
    except ValueError:
        raise HTTPException(400, "Bad payload")
    await station.broadcast.track_started(str(data.get("show") or ""), index, cue)
    return {"ok": True}


# ====================================================================== admin: auth


@app.post("/api/admin/login")
async def login(request: Request) -> dict:
    data = await body(request)
    if not hmac.compare_digest(str(data.get("password", "")).encode(), ADMIN_PASSWORD.encode()):
        await asyncio.sleep(1.0)
        raise HTTPException(status_code=401, detail="Wrong password")
    request.session["admin"] = True
    return {"ok": True}


@app.post("/api/admin/logout")
async def logout(request: Request) -> dict:
    request.session.clear()
    return {"ok": True}


# ====================================================================== admin: state


@app.get("/api/admin/state", dependencies=[Depends(require_admin)])
async def admin_state() -> dict:
    now = station.now()
    schedule = await station.schedule_list()
    library = await db.get_library()
    days = await db.get_days()
    resolved = {}
    for d in schedule:
        when = datetime.fromisoformat(d["next_start"]) if d["next_start"] else now
        resolved[d["day"]] = rotation.resolve(days[d["day"]], library, when.date())
    settings = await db.get_settings()
    shows = await db.list_shows(30)
    for s in shows:
        s["progress"] = station.progress.get(s["id"])
        s["resume_at"] = resume_point(s)
    b = station.broadcast
    return {
        "now": await station.now_payload(),
        "engine": {"on_air": b.on_air, "show_id": b.show_id, "index": b.index, "title": b.stream_title,
                   "listeners": b.listeners, "peak_listeners": b.peak_listeners,
                   "liquidsoap": await liquidsoap.alive()},
        "settings": settings,
        "defaults": {"templates": db.DEFAULT_TEMPLATES, "jingles": db.DEFAULT_JINGLES},
        "days": days,
        "resolved": resolved,
        "library": library,
        "periods": [{"key": k, "label": rotation.label(k)} for k in rotation.all_keys_around(now.date())],
        "current_period": rotation.key_for(now.date()),
        "voices": [{"id": v, "label": label} for v, label in tts.VOICES],
        "cyrillic_voices": [{"id": v, "label": label} for v, label in tts.CYRILLIC_VOICES],
        "shows": shows,
        "upcoming": [
            {"id": o.show_id, "day": o.day, "start": o.start.isoformat(), "duration_min": o.duration_min}
            for o in occurrences(days, now) if o.end > now
        ][:6],
        "timezone": config.TZ_NAME,
        "server_time": time.time(),
        "integrations": {
            "youtube_api": bool(config.YOUTUBE_API_KEY),
            "musicbrainz_contact": config.MUSICBRAINZ_CONTACT != "self-hosted",
            "recommendations": recommend.sources_summary(settings),
            "cookies": config.YTDLP_COOKIES.exists(),
        },
    }


@app.get("/api/admin/logs", dependencies=[Depends(require_admin)])
async def admin_logs(since: float = 0.0) -> dict:
    return {"lines": logbuf.recent(since)}


# ====================================================================== admin: settings & days

_HHMM = re.compile(r"^([01]?\d|2[0-3]):[0-5]\d$")


@app.put("/api/admin/settings", dependencies=[Depends(require_admin)])
async def put_settings(request: Request) -> dict:
    data = await body(request)
    patch: dict = {}
    for key in ("station_name", "station_spoken", "tagline", "voice"):
        if key in data:
            patch[key] = str(data[key]).strip()[:200]
    if "jingles" in data:
        patch["jingles"] = str(data["jingles"])[:4000]
    for key in ("music_bed", "related_listenbrainz", "related_deezer"):
        if key in data:
            patch[key] = bool(data[key])
    if "related_youtube_mix" in data:
        if data["related_youtube_mix"] not in recommend.YOUTUBE_MIX_MODES:
            raise HTTPException(400, "YouTube Mix must be off, fallback or always")
        patch["related_youtube_mix"] = data["related_youtube_mix"]
    if "jingle_music" in data:
        patch["jingle_music"] = "generated" if data["jingle_music"] == "generated" else "songs"
    if "station_name" in patch and not patch["station_name"]:
        raise HTTPException(400, "Station name cannot be empty")
    if "voice_cyrillic" in data:
        patch["voice_cyrillic"] = str(data["voice_cyrillic"]).strip()[:100]
    if "tts_engine" in data:
        patch["tts_engine"] = "espeak" if data["tts_engine"] == "espeak" else "piper"
    limits = {
        "prep_lead_minutes": (20, 1440, "Preparation lead time"),
        "related_max_per_artist": (1, 10, "Songs per artist"),
        "related_min_seconds": (30, 600, "Shortest related song"),
        "related_max_seconds": (60, 1800, "Longest related song"),
        "cache_days": (1, 365, "Cache days"),
        "jingle_every": (0, 20, "Jingle every N songs"),
    }
    for key, (lo, hi, name) in limits.items():
        if key in data:
            patch[key] = _int(data[key], lo, hi, name)
    if isinstance(data.get("templates"), dict):
        patch["templates"] = {k: str(v)[:4000] for k, v in data["templates"].items()}
    saved = await db.save_settings(patch)
    await station.publish()
    return saved


@app.put("/api/admin/days/{day}", dependencies=[Depends(require_admin)])
async def put_day(day: str, request: Request) -> dict:
    if day not in DAY_NAMES:
        raise HTTPException(404, "Unknown day")
    data = await body(request)
    patch: dict = {}
    for key in ("enabled", "shuffle"):
        if key in data:
            patch[key] = bool(data[key])
    if "source" in data:
        patch["source"] = "fixed" if data["source"] == "fixed" else "rotation"
    if "rotation_offset" in data:
        patch["rotation_offset"] = _int(data["rotation_offset"], 0, 11, "Rotation offset")
    if "long_playlist" in data:
        patch["long_playlist"] = "all" if data["long_playlist"] == "all" else "rotate"
    if "start_time" in data:
        if not _HHMM.match(str(data["start_time"])):
            raise HTTPException(400, "Start time must look like 20:00")
        hh, mm = str(data["start_time"]).split(":")
        patch["start_time"] = f"{int(hh):02d}:{mm}"
    if "duration_min" in data:
        patch["duration_min"] = _int(data["duration_min"], 10, 360, "Duration")
    if "sections" in data:
        patch["sections"] = _int(data["sections"], 1, 8, "Sections")
    if "playlist_url" in data:
        url = str(data["playlist_url"]).strip()
        name = ""
        if url:
            try:
                pl = await youtube.fetch_playlist(url)
            except youtube.PlaylistError as exc:
                raise HTTPException(400, str(exc))
            url, name = f"https://music.youtube.com/playlist?list={pl['id']}", pl["name"]
        patch["playlist_url"], patch["playlist_name"] = url, name
    saved = await db.save_day(day, patch)
    await station.sync()
    await station.publish()
    return saved


# ====================================================================== admin: playlist library


async def _library_entry(period: str, url: str) -> dict:
    try:
        rotation.parse(period)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    try:
        pl = await youtube.fetch_playlist(url)
    except youtube.PlaylistError as exc:
        raise HTTPException(400, str(exc))
    entry = {
        "period": period,
        "url": f"https://music.youtube.com/playlist?list={pl['id']}",
        "playlist_id": pl["id"],
        "name": pl["name"],
        "thumbnail": pl["thumbnail"],
        "track_count": len(pl["tracks"]),
        "duration": round(pl["duration"]),
    }
    await db.save_library_entry(entry)
    await station.publish()
    return entry


@app.post("/api/admin/library", dependencies=[Depends(require_admin)])
async def add_library_entry(request: Request) -> dict:
    data = await body(request)
    entry = await _library_entry(str(data.get("period", "")), str(data.get("url", "")))
    return {"entry": entry, "library": await db.get_library()}


@app.post("/api/admin/library/{period}/refresh", dependencies=[Depends(require_admin)])
async def refresh_library_entry(period: str) -> dict:
    current = next((e for e in await db.get_library() if e["period"] == period), None)
    if not current:
        raise HTTPException(404, "No playlist for that period")
    entry = await _library_entry(period, current["url"])
    return {"entry": entry, "library": await db.get_library()}


@app.delete("/api/admin/library/{period}", dependencies=[Depends(require_admin)])
async def delete_library_entry(period: str) -> dict:
    await db.delete_library_entry(period)
    await station.publish()
    return {"library": await db.get_library()}


# ====================================================================== admin: shows & live


@app.get("/api/admin/shows/{sid}", dependencies=[Depends(require_admin)])
async def get_show(sid: str) -> dict:
    show = await db.get_show(sid)
    if not show:
        raise HTTPException(404, "No such show")
    show["progress"] = station.progress.get(sid)
    return show


async def _require_playlist(day: str) -> None:
    if day not in DAY_NAMES:
        raise HTTPException(400, "Pick Friday, Saturday or Sunday")
    if not await station.resolve_playlist(day):
        raise HTTPException(400, f"No playlist for {day.title()} yet. Add one on the Playlists page first.")


@app.post("/api/admin/shows/prepare", dependencies=[Depends(require_admin)])
async def prepare_show(request: Request) -> dict:
    day = (await body(request)).get("day")
    await _require_playlist(day)
    return {"id": await station.prepare_next(day)}


@app.post("/api/admin/shows/{sid}/rebuild", dependencies=[Depends(require_admin)])
async def rebuild_show(sid: str) -> dict:
    await station.rebuild(sid)
    return {"ok": True}


@app.post("/api/admin/shows/{sid}/air", dependencies=[Depends(require_admin)])
async def air_show(sid: str) -> dict:
    try:
        await station.air_prepared(sid)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.post("/api/admin/shows/{sid}/resume", dependencies=[Depends(require_admin)])
async def resume_show(sid: str) -> dict:
    try:
        await station.resume(sid)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.post("/api/admin/shows/{sid}/end", dependencies=[Depends(require_admin)])
async def end_show(sid: str) -> dict:
    try:
        await station.end(sid)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@app.delete("/api/admin/shows/{sid}", dependencies=[Depends(require_admin)])
async def delete_show(sid: str) -> dict:
    await station.cancel(sid)
    await db.delete_show(sid)
    return {"ok": True}


@app.post("/api/admin/live/start", dependencies=[Depends(require_admin)])
async def live_start(request: Request) -> dict:
    data = await body(request)
    day = data.get("day")
    await _require_playlist(day)
    days = await db.get_days()
    duration = _int(data.get("duration_min", days[day]["duration_min"]), 5, 360, "Length")
    try:
        sid = await station.go_live_now(day, duration)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))
    return {"id": sid}


@app.post("/api/admin/live/skip", dependencies=[Depends(require_admin)])
async def live_skip() -> dict:
    if not station.broadcast.on_air:
        raise HTTPException(409, "Nothing is on air")
    await station.broadcast.skip()
    return {"ok": True}


@app.post("/api/admin/live/stop", dependencies=[Depends(require_admin)])
async def live_stop() -> dict:
    await station.broadcast.stop()
    return {"ok": True}


# ====================================================================== admin: audio


@app.post("/api/admin/tts/preview", dependencies=[Depends(require_admin)])
async def tts_preview(request: Request) -> FileResponse:
    data = await body(request)
    text = str(data.get("text") or "This is a test of the station voice.")[:600]
    settings = {**await db.get_settings(), **{k: data[k] for k in ("voice", "tts_engine") if data.get(k)}}
    if "voice_cyrillic" in data:
        settings["voice_cyrillic"] = str(data["voice_cyrillic"])
    path = await tts.preview_wav(text, settings)
    return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})


@app.get("/api/admin/media", dependencies=[Depends(require_admin)])
async def admin_media(path: str) -> FileResponse:
    target = (config.DATA_DIR / path).resolve()
    allowed = (config.TTS_DIR.resolve(), config.AUDIO_DIR.resolve())
    if not any(target.is_relative_to(a) for a in allowed) or not target.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(target, media_type="audio/ogg")
