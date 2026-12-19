"""HTTP + WebSocket API. The React frontend and the audio stream are served by nginx."""

from __future__ import annotations

import asyncio
import hmac
import ipaddress
import logging
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.sessions import SessionMiddleware

from . import auth, config, db, favorites, logbuf, net, recommend, rotation, sound, telegram, tts, youtube
from .liquidsoap import liquidsoap
from .schedule import DAY_NAMES, occurrences
from .station import Station, personal_request, public_request, resume_point

logbuf.setup_logging()
log = logging.getLogger("radio.web")
config.ensure_dirs()

station = Station()
_background: set[asyncio.Task] = set()  # keeps fire-and-forget tasks alive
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
    max_age=90 * 24 * 3600, same_site="lax", https_only=False,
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
    if not auth.is_admin(request.session, request.headers):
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
    tg_user = websocket.session.get("tg_user") if isinstance(websocket.scope.get("session"), dict) else None
    tg_id = int(tg_user["id"]) if isinstance(tg_user, dict) and tg_user.get("id") else None
    station.hub.add(websocket, tg_id)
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
        station.hub.discard(websocket)


# ---------------------------------------------------------------- Telegram listener auth & likes

LIKE_BURST = 30  # like/unlike presses per listener per minute
TG_LOGIN_BURST = 10  # login attempts per address per minute
_like_presses: dict[str, deque] = defaultdict(deque)
_login_attempts: dict[str, deque] = defaultdict(deque)
_VIDEO_ID = re.compile(r"^[\w-]{6,20}$")


def client_ip(request: Request) -> str:
    """The listener's address: the last public one in X-Forwarded-For (proxies append theirs), else the peer."""
    chain = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
    for candidate in reversed(chain):
        try:
            if ipaddress.ip_address(candidate).is_global:
                return candidate
        except ValueError:
            continue
    return chain[0] if chain else (request.client.host if request.client else "")


def _rate_ok(bucket: dict[str, deque], key: str, limit: int) -> bool:
    presses = bucket[key]
    now = time.monotonic()
    while presses and presses[0] < now - 60:
        presses.popleft()
    if len(presses) >= limit:
        return False
    presses.append(now)
    return True


def _tg_user(request: Request) -> dict | None:
    u = request.session.get("tg_user")
    if isinstance(u, dict) and isinstance(u.get("id"), int):
        return u
    return None


@app.get("/api/auth/me")
async def auth_me(request: Request) -> dict:
    return {
        "user": _tg_user(request),
        "telegram_ready": telegram.login_ready(),
        "bot_username": telegram.bot_username() or None,
    }


@app.post("/api/auth/telegram/start")
async def auth_telegram_start(request: Request) -> dict:
    if not _rate_ok(_login_attempts, client_ip(request), TG_LOGIN_BURST):
        raise HTTPException(429, "Слишком много попыток входа. Попробуйте через минуту.")
    if not telegram.login_ready():
        raise HTTPException(503, "Вход через Telegram сейчас недоступен. Попробуйте чуть позже.")
    sid = request.session.get("tg_login_sid")
    if not sid:
        sid = secrets.token_urlsafe(16)
        request.session["tg_login_sid"] = sid
    nonce, ttl = auth.create_tg_challenge(sid)
    return {"url": f"https://t.me/{telegram.bot_username()}?start=login_{nonce}", "expires_in": ttl}


@app.get("/api/auth/telegram/status")
async def auth_telegram_status(request: Request) -> dict:
    sid = request.session.get("tg_login_sid")
    if not sid:
        return {"status": "expired"}
    status, user = auth.check_tg_challenge(sid)
    if status == "ok" and user:
        request.session["tg_user"] = user
        request.session.pop("tg_login_sid", None)
        return {"status": "ok", "user": user}
    if status == "expired":
        request.session.pop("tg_login_sid", None)
    return {"status": status}


@app.post("/api/auth/telegram/cancel")
async def auth_telegram_cancel(request: Request) -> dict:
    sid = request.session.pop("tg_login_sid", None)
    if sid:
        auth.cancel_tg_challenge(sid)
    return {"ok": True}


@app.post("/api/auth/logout")
async def auth_logout(request: Request) -> dict:
    request.session.pop("tg_user", None)
    sid = request.session.pop("tg_login_sid", None)
    if sid:
        auth.cancel_tg_challenge(sid)
    return {"ok": True}


@app.get("/api/likes/mine")
async def my_likes(request: Request) -> dict:
    user = _tg_user(request)
    return {"video_ids": await db.liked_by(f"tg:{user['id']}") if user else []}


@app.post("/api/likes")
async def like(request: Request) -> dict:
    user = _tg_user(request)
    if not user:
        raise HTTPException(401, "Войдите через Telegram, чтобы ставить лайки.")
    data = await body(request)
    video_id = str(data.get("video_id") or "")
    if not _VIDEO_ID.match(video_id):
        raise HTTPException(400, "Bad song")
    listener = f"tg:{user['id']}"
    if not _rate_ok(_like_presses, listener, LIKE_BURST):
        raise HTTPException(429, "Слишком много нажатий. Попробуйте через минуту.")
    liked = bool(data.get("liked", True))
    if liked:
        item = station.likeable(video_id)
        if not item:
            raise HTTPException(409, "Отметить можно только трек, который звучит или уже прозвучал в эфире.")
        await db.like(item, listener, "", station.broadcast.show_id or "", 0)
    else:
        await db.unlike(video_id, listener)
    await station.liked(video_id, actor_tg_id=user["id"], is_liked=liked)
    count = (await db.like_counts([video_id])).get(video_id, 0)
    return {"video_id": video_id, "liked": liked, "count": count}


# ---------------------------------------------------------------- song requests

REQUEST_SEARCH_BURST = 20  # searches per listener per minute
REQUEST_BURST = 10  # request submissions per listener per minute
_request_searches: dict[str, deque] = defaultdict(deque)
_request_posts: dict[str, deque] = defaultdict(deque)


@app.get("/api/requests")
async def api_requests() -> dict:
    settings = await db.get_settings()
    rows = await db.list_requests(statuses=("pending", "queued", "playing", "played"), limit=30)
    return {
        "enabled": bool(settings.get("requests_enabled", True)),
        "auto_approve": bool(settings.get("requests_auto_approve", True)),
        "max_seconds": int(settings.get("requests_max_seconds") or 0),
        "max_per_user": int(settings.get("requests_max_per_user") or 0),
        "requests": [public_request(r) for r in rows],
    }


@app.get("/api/requests/mine")
async def api_requests_mine(request: Request) -> dict:
    user = _tg_user(request)
    if not user:
        return {"requests": []}
    return {"requests": [personal_request(r) for r in await db.list_user_requests(f"tg:{user['id']}", limit=25)]}


@app.get("/api/requests/search")
async def api_requests_search(request: Request, q: str = "") -> dict:
    user = _tg_user(request)
    if not user:
        raise HTTPException(401, "Войдите через Telegram, чтобы заказывать треки.")
    if not _rate_ok(_request_searches, f"tg:{user['id']}", REQUEST_SEARCH_BURST):
        raise HTTPException(429, "Слишком много запросов. Попробуйте через минуту.")
    q = q.strip()[:200]
    if not q:
        return {"results": []}
    vid = youtube.parse_video_id(q)
    if vid:
        found = await youtube.fetch_video(vid)
        return {"results": [found] if found else []}
    return {"results": await youtube.search_songs(q, limit=5)}


@app.post("/api/requests")
async def api_requests_submit(request: Request) -> dict:
    user = _tg_user(request)
    if not user:
        raise HTTPException(401, "Войдите через Telegram, чтобы заказывать треки.")
    data = await body(request)
    video_id = str(data.get("video_id") or "").strip()
    query = str(data.get("query") or "").strip()[:200]
    if video_id and not _VIDEO_ID.match(video_id):
        raise HTTPException(400, "Bad song")
    if not video_id and not query:
        raise HTTPException(400, "Выберите трек или введите название.")
    if not _rate_ok(_request_posts, f"tg:{user['id']}", REQUEST_BURST):
        raise HTTPException(429, "Слишком много заявок. Попробуйте через минуту.")
    try:
        req = await station.submit_request(video_id=video_id, query=query, user=user, source="site")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"request": req}


@app.post("/api/internal/track")
async def liquidsoap_track(request: Request) -> dict:
    """Liquidsoap's track-change callback (see liquidsoap/radio.liq)."""
    if config.INTERNAL_TOKEN and not hmac.compare_digest(
        request.headers.get("x-token", ""), config.INTERNAL_TOKEN
    ):
        raise HTTPException(403, "Bad token")
    data = await body(request)
    try:
        raw_index = data.get("index")
        index = int(raw_index) if raw_index not in (None, "") else -1  # listener requests have no show index
        cue = float(data.get("cue_in") or 0)
    except ValueError:
        raise HTTPException(400, "Bad payload")
    await station.broadcast.track_started(
        str(data.get("show") or ""), index, cue, request_id=str(data.get("request_id") or ""))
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
    request.session.pop("admin", None)
    return {"ok": True}


# ====================================================================== admin: state


@app.get("/api/admin/state", dependencies=[Depends(require_admin)])
async def admin_state(request: Request) -> dict:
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
        "favorites": await favorites.ranking(settings, now, 100),
        "requests": await db.list_requests(limit=100),
        "days": days,
        "extra_playlists": await db.get_extra_playlists(),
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
        "proxy_user": auth.proxy_user(request.headers) or None,
        "telegram": telegram.public_config(await telegram.get_config()),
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
    for key in ("music_bed", "related_listenbrainz", "related_deezer", "requests_enabled", "requests_auto_approve"):
        if key in data:
            patch[key] = bool(data[key])
    if "related_youtube_mix" in data:
        if data["related_youtube_mix"] not in recommend.YOUTUBE_MIX_MODES:
            raise HTTPException(400, "YouTube Mix must be off, fallback or always")
        patch["related_youtube_mix"] = data["related_youtube_mix"]
    if "favorites_order" in data:
        patch["favorites_order"] = "top" if data["favorites_order"] == "top" else "countdown"
    if "jingle_music" in data:
        patch["jingle_music"] = "generated" if data["jingle_music"] == "generated" else "songs"
    if "bed_style" in data:
        if data["bed_style"] not in sound.BED_STYLES:
            raise HTTPException(400, "Bed style must be lounge, deep or ambient")
        patch["bed_style"] = data["bed_style"]
    if "station_name" in patch and not patch["station_name"]:
        raise HTTPException(400, "Station name cannot be empty")
    if "voice_cyrillic" in data:
        patch["voice_cyrillic"] = str(data["voice_cyrillic"]).strip()[:100]
    if "tts_engine" in data:
        patch["tts_engine"] = "espeak" if data["tts_engine"] == "espeak" else "piper"
    limits = {
        "prep_lead_minutes": (20, 1440, "Preparation lead time"),
        "no_repeat_days": (0, 365, "No-repeat window (days)"),
        "related_max_per_artist": (1, 10, "Songs per artist"),
        "related_min_seconds": (30, 600, "Shortest related song"),
        "related_max_seconds": (60, 1800, "Longest related song"),
        "cache_days": (1, 365, "Cache days"),
        "jingle_every": (0, 20, "Jingle every N songs"),
        "favorites_min_likes": (1, 1000, "Likes a favorite needs"),
        "favorites_days": (0, 3650, "Count likes from the last days"),
        "favorites_rest_days": (0, 365, "Days before a favorite plays again"),
        "favorites_max_per_artist": (1, 20, "Favorites per artist"),
        "requests_max_per_user": (1, 20, "Requests per listener"),
        "requests_max_seconds": (60, 1800, "Longest requested song"),
        "requests_cooldown_minutes": (0, 1440, "Minutes between a listener's requests"),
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
    if "favorites_min" in data:
        patch["favorites_min"] = _int(data["favorites_min"], 0, 180, "Most favorited minutes")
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
    if "extra_playlists" in data:
        raw_extras = data["extra_playlists"]
        if not isinstance(raw_extras, list):
            raise HTTPException(400, "Additional playlists must be a list")
        if len(raw_extras) > 8:
            raise HTTPException(400, "At most 8 additional playlists per day")
        existing_day = (await db.get_days())[day]
        existing_by_id = {
            ep.get("playlist_id"): ep
            for ep in (existing_day.get("extra_playlists") or [])
            if isinstance(ep, dict) and ep.get("playlist_id")
        }
        normalized: list[dict] = []
        seen_ids: set[str] = set()
        for item in raw_extras:
            if not isinstance(item, dict):
                raise HTTPException(400, "Each additional playlist must be an object")
            raw_url = str(item.get("url") or "").strip()
            if not raw_url:
                raise HTTPException(400, "Additional playlist link cannot be empty")
            share_pct = _int(item.get("share_pct", 20), 1, 90, "Playlist share")
            try:
                pid = youtube.parse_playlist_id(raw_url)
            except youtube.PlaylistError as exc:
                raise HTTPException(400, str(exc))
            if pid in seen_ids:
                raise HTTPException(400, "Duplicate additional playlist")
            seen_ids.add(pid)
            canon_url = f"https://music.youtube.com/playlist?list={pid}"
            cached = existing_by_id.get(pid)
            if cached and cached.get("name") and not item.get("refresh"):
                entry = {
                    "url": canon_url,
                    "playlist_id": pid,
                    "name": cached["name"],
                    "thumbnail": cached.get("thumbnail", ""),
                    "track_count": int(cached.get("track_count") or 0),
                    "duration": int(cached.get("duration") or 0),
                    "share_pct": share_pct,
                }
            else:
                try:
                    pl = await youtube.fetch_playlist(raw_url)
                except youtube.PlaylistError as exc:
                    raise HTTPException(400, str(exc))
                entry = {
                    "url": f"https://music.youtube.com/playlist?list={pl['id']}",
                    "playlist_id": pl["id"],
                    "name": pl["name"],
                    "thumbnail": pl["thumbnail"],
                    "track_count": len(pl["tracks"]),
                    "duration": round(pl["duration"]),
                    "share_pct": share_pct,
                }
            normalized.append(entry)
        if sum(ep["share_pct"] for ep in normalized) > 90:
            raise HTTPException(400, "Additional playlists can take at most 90% of the show in total")
        patch["extra_playlists"] = normalized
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


def _parse_extra_days(raw_days, default_share: int = 20) -> dict[str, dict]:
    out = {d: {"enabled": False, "share_pct": default_share} for d in DAY_NAMES}
    if isinstance(raw_days, list):
        for d in raw_days:
            if d in out:
                out[d]["enabled"] = True
        return out
    if isinstance(raw_days, dict):
        for d in DAY_NAMES:
            dc = raw_days.get(d)
            if isinstance(dc, dict):
                out[d] = {
                    "enabled": bool(dc.get("enabled", False)),
                    "share_pct": _int(dc.get("share_pct", default_share), 1, 90, f"{d.title()} share"),
                }
            elif isinstance(dc, bool):
                out[d] = {"enabled": dc, "share_pct": default_share}
    return out


def _validate_extra_totals(items: list[dict]) -> None:
    for d in DAY_NAMES:
        total = sum(int(e["days"][d]["share_pct"]) for e in items if e["days"][d]["enabled"])
        if total > 90:
            raise HTTPException(400, f"{d.title()} additional playlists total {total}% (max 90%)")
        count = sum(1 for e in items if e["days"][d]["enabled"])
        if count > 8:
            raise HTTPException(400, f"At most 8 additional playlists on {d.title()}")


@app.post("/api/admin/extra-playlists", dependencies=[Depends(require_admin)])
async def add_extra_playlist(request: Request) -> dict:
    data = await body(request)
    url = str(data.get("url") or "").strip()
    if not url:
        raise HTTPException(400, "Paste a YouTube Music playlist link first")
    default_share = _int(data.get("share_pct", 20), 1, 90, "Share")
    days_cfg = _parse_extra_days(data.get("days"), default_share)
    try:
        pl = await youtube.fetch_playlist(url)
    except youtube.PlaylistError as exc:
        raise HTTPException(400, str(exc))
    items = await db.get_extra_playlists()
    if any(e["playlist_id"] == pl["id"] for e in items):
        raise HTTPException(400, "That playlist is already in Additional playlists")
    entry = {
        "playlist_id": pl["id"],
        "url": f"https://music.youtube.com/playlist?list={pl['id']}",
        "name": pl["name"],
        "thumbnail": pl["thumbnail"],
        "track_count": len(pl["tracks"]),
        "duration": round(pl["duration"]),
        "days": days_cfg,
    }
    updated = [*items, entry]
    _validate_extra_totals(updated)
    saved = await db.save_extra_playlists(updated)
    await station.publish()
    return {"entry": entry, "extra_playlists": saved}


@app.put("/api/admin/extra-playlists/{playlist_id}", dependencies=[Depends(require_admin)])
async def update_extra_playlist(playlist_id: str, request: Request) -> dict:
    data = await body(request)
    items = await db.get_extra_playlists()
    idx = next((i for i, e in enumerate(items) if e["playlist_id"] == playlist_id), None)
    if idx is None:
        raise HTTPException(404, "Additional playlist not found")
    cur = items[idx]
    days_cfg = _parse_extra_days(data.get("days", cur["days"]))
    updated = [e if i != idx else {**cur, "days": days_cfg} for i, e in enumerate(items)]
    _validate_extra_totals(updated)
    saved = await db.save_extra_playlists(updated)
    await station.publish()
    return {"entry": saved[idx], "extra_playlists": saved}


@app.post("/api/admin/extra-playlists/{playlist_id}/refresh", dependencies=[Depends(require_admin)])
async def refresh_extra_playlist(playlist_id: str) -> dict:
    items = await db.get_extra_playlists()
    idx = next((i for i, e in enumerate(items) if e["playlist_id"] == playlist_id), None)
    if idx is None:
        raise HTTPException(404, "Additional playlist not found")
    cur = items[idx]
    try:
        pl = await youtube.fetch_playlist(cur["url"])
    except youtube.PlaylistError as exc:
        raise HTTPException(400, str(exc))
    refreshed = {
        **cur,
        "url": f"https://music.youtube.com/playlist?list={pl['id']}",
        "name": pl["name"],
        "thumbnail": pl["thumbnail"],
        "track_count": len(pl["tracks"]),
        "duration": round(pl["duration"]),
    }
    updated = [e if i != idx else refreshed for i, e in enumerate(items)]
    saved = await db.save_extra_playlists(updated)
    await station.publish()
    return {"entry": saved[idx], "extra_playlists": saved}


@app.delete("/api/admin/extra-playlists/{playlist_id}", dependencies=[Depends(require_admin)])
async def delete_extra_playlist(playlist_id: str) -> dict:
    items = await db.get_extra_playlists()
    updated = [e for e in items if e["playlist_id"] != playlist_id]
    saved = await db.save_extra_playlists(updated)
    await station.publish()
    return {"extra_playlists": saved}


@app.post("/api/admin/playlists/inspect", dependencies=[Depends(require_admin)])
async def inspect_playlist(request: Request) -> dict:
    """Read a YouTube Music playlist link to preview its name, track count and length."""
    url = str((await body(request)).get("url") or "").strip()
    if not url:
        raise HTTPException(400, "Paste a YouTube Music playlist link first")
    try:
        pl = await youtube.fetch_playlist(url)
    except youtube.PlaylistError as exc:
        raise HTTPException(400, str(exc))
    return {
        "url": f"https://music.youtube.com/playlist?list={pl['id']}",
        "playlist_id": pl["id"],
        "name": pl["name"],
        "thumbnail": pl["thumbnail"],
        "track_count": len(pl["tracks"]),
        "duration": round(pl["duration"]),
    }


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


# ====================================================================== admin: favorites


@app.put("/api/admin/favorites/{video_id}", dependencies=[Depends(require_admin)])
async def put_favorite(video_id: str, request: Request) -> dict:
    data = await body(request)
    if "hidden" in data:
        await db.set_favorite_hidden(video_id, bool(data["hidden"]))
    return {"ok": True}


@app.delete("/api/admin/favorites/{video_id}", dependencies=[Depends(require_admin)])
async def clear_favorite(video_id: str) -> dict:
    """Remove every like of a song."""
    await db.clear_likes(video_id)
    await station.liked(video_id)
    return {"ok": True}


# ====================================================================== admin: song requests


@app.post("/api/admin/requests", dependencies=[Depends(require_admin)])
async def admin_add_request(request: Request) -> dict:
    data = await body(request)
    try:
        req = await station.submit_request(
            video_id=str(data.get("video_id") or "").strip(), query=str(data.get("query") or "").strip()[:200],
            source="admin", is_admin=True)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"request": req}


@app.post("/api/admin/requests/{req_id}/approve", dependencies=[Depends(require_admin)])
async def admin_approve_request(req_id: int) -> dict:
    try:
        return {"request": await station.approve_request(req_id)}
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.post("/api/admin/requests/{req_id}/reject", dependencies=[Depends(require_admin)])
async def admin_reject_request(req_id: int, request: Request) -> dict:
    try:
        data = await request.json()
    except ValueError:
        data = {}
    note = str(data.get("note") or "").strip() if isinstance(data, dict) else ""
    try:
        req = await (station.reject_request(req_id, note) if note else station.reject_request(req_id))
        return {"request": req}
    except LookupError as exc:
        raise HTTPException(404, str(exc))
    except ValueError as exc:
        raise HTTPException(409, str(exc))


@app.delete("/api/admin/requests/{req_id}", dependencies=[Depends(require_admin)])
async def admin_delete_request(req_id: int) -> dict:
    await db.delete_request(req_id)
    await station.publish()
    return {"ok": True}


# ====================================================================== admin: Telegram


@app.put("/api/admin/telegram", dependencies=[Depends(require_admin)])
async def put_telegram(request: Request) -> dict:
    data = await body(request)
    patch: dict = {}
    for key in ("enabled", "pin_live", "song_button", "like_button"):
        if key in data:
            patch[key] = bool(data[key])
    if "thread_id" in data:
        thread = str(data["thread_id"] or "").strip()
        if thread and not thread.isdigit():
            raise HTTPException(400, "Topic ID is a number (leave it empty for the main chat)")
        patch["thread_id"] = thread
    if data.get("token"):  # an empty field keeps the saved token
        token = str(data["token"]).strip()
        if not re.fullmatch(r"\d+:[\w-]{20,}", token):
            raise HTTPException(400, "That doesn't look like a bot token (123456789:AA…) from @BotFather")
        patch["token"] = token
    if data.get("clear_token"):
        patch["token"] = ""
    if "chat_id" in data:
        chat = str(data["chat_id"]).strip()
        if chat and not re.fullmatch(r"-?\d+|@\w{4,}", chat):
            raise HTTPException(400, "Chat ID is a number like -1001234567890, or @channelname")
        patch["chat_id"] = chat
    if "site_url" in data:
        url = str(data["site_url"]).strip()
        if url and not re.match(r"^https?://[^\s/]+\.[^\s]+$", url):
            raise HTTPException(400, "Site link must be a public address like https://radio.example.com")
        patch["site_url"] = url[:300]
    if "button_text" in data:
        patch["button_text"] = str(data["button_text"]).strip()[:60] or telegram.DEFAULT_CONFIG["button_text"]
    if "announce_minutes" in data:
        patch["announce_minutes"] = _int(data["announce_minutes"], 5, 720, "Announce time")
    if "queue_before_end" in data:
        patch["queue_before_end"] = _int(data["queue_before_end"], 0, 300, "Queue before a song ends")
    if "queue_size" in data:
        patch["queue_size"] = _int(data["queue_size"], 1, 10, "Songs in the intro")
    cfg = await telegram.save_config(patch)
    if telegram.ready(cfg):
        await station.sync()  # a show starting soon gets its announcement now
    return telegram.public_config(cfg)


@app.post("/api/admin/telegram/check", dependencies=[Depends(require_admin)])
async def telegram_check() -> dict:
    try:
        return await telegram.check(await telegram.get_config())
    except telegram.TelegramError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/admin/telegram/chats", dependencies=[Depends(require_admin)])
async def telegram_chats() -> dict:
    try:
        return {"chats": await telegram.recent_chats((await telegram.get_config())["token"])}
    except telegram.TelegramError as exc:
        raise HTTPException(400, str(exc))


@app.get("/api/admin/telegram/preview", dependencies=[Depends(require_admin)])
async def telegram_preview() -> dict:
    cfg = await telegram.get_config()
    views = await station.telegram_samples()
    return {"views": [{**v, "keyboard": (telegram.markup(cfg, v, likes=True) or {}).get("inline_keyboard", [])}
                      for v in views]}


@app.post("/api/admin/telegram/test", dependencies=[Depends(require_admin)])
async def telegram_test() -> dict:
    cfg = await telegram.get_config()
    if not cfg["token"] or not str(cfg["chat_id"]).strip():
        raise HTTPException(400, "Save the bot token and the chat first")
    views = await station.telegram_samples()

    async def run() -> None:
        try:
            await telegram.play_through(cfg, views)
        except telegram.TelegramError as exc:
            log.warning("Telegram test failed: %s", exc)

    task = asyncio.create_task(run())
    _background.add(task)
    task.add_done_callback(_background.discard)
    return {"states": len(views)}


# ====================================================================== admin: audio


@app.post("/api/admin/tts/preview", dependencies=[Depends(require_admin)])
async def tts_preview(request: Request) -> FileResponse:
    data = await body(request)
    kind = str(data.get("kind") or "announcement")
    default_text = "Музыка выходного дня — Эс Би Эй Уикенд Радио!" if kind == "jingle" else "Добрый вечер! Вы слушаете Эс Би Эй Уикенд Радио."
    text = str(data.get("text") or default_text)[:600]
    settings = {**await db.get_settings(), **{k: data[k] for k in ("voice", "tts_engine", "bed_style", "jingle_music") if data.get(k)}}
    if "voice_cyrillic" in data:
        settings["voice_cyrillic"] = str(data["voice_cyrillic"])
    if "music_bed" in data:
        settings["music_bed"] = bool(data["music_bed"])
    if kind == "raw":
        path = await tts.preview_wav(text, settings)
        return FileResponse(path, media_type="audio/wav", headers={"Cache-Control": "no-store"})
    path = await tts.preview_audio(text, settings, kind="jingle" if kind == "jingle" else "announcement")
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "no-store"})


@app.get("/api/admin/media", dependencies=[Depends(require_admin)])
async def admin_media(path: str) -> FileResponse:
    target = (config.DATA_DIR / path).resolve()
    allowed = (config.TTS_DIR.resolve(), config.AUDIO_DIR.resolve())
    if not any(target.is_relative_to(a) for a in allowed) or not target.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(target, media_type="audio/ogg")
