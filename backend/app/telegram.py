"""Telegram: one message per show in a group chat, edited in place as the show goes on.

    announce   some time before air (default 1 h): day, start time, length, playlist; no songs yet
    intro      on air, while the host opens the show: day, playlist and the songs coming up
    song       each song: its cover, title, artist, the day, where it comes from (playlist / related)
    next       the same, plus the songs coming up, sent shortly before the song ends
    ended      after the show: thanks, how many songs played, when the next show is
    cancelled  an announced show that never went on air

Every state is a square photo with a caption and buttons: one opens the radio site, and while a song
plays others like it (the same likes as the radio page, one per Telegram user) and open it on
YouTube Music. Like presses arrive by long-polling getUpdates; the count on the button follows likes
from both places. While the show is on air its message is pinned
(silently), so latecomers find it at the top of the chat.

Formatting uses Telegram's HTML parse mode rather than MarkdownV2: both produce the same
entities (bold, links, quotes…), but MarkdownV2 needs 18 characters escaped and song titles are
full of them ("Pt. 2", "(Remix)", "AC/DC"), so one missed escape makes Telegram reject the whole
message. In HTML only &, < and > need escaping. Used entities: <b>, <i>, <a href>, and
<blockquote expandable> for the queue, which shows a few lines and opens on tap.

Telegram limits: captions up to 1024 characters (enforced here), about 20 messages a minute per
group (one edit per song is far below that; bursts are coalesced and spaced out), and
retry_after on 429 is honoured. Only the first message notifies the group; edits never do.

The bot token, the chat and the timing are set on the control panel and stored in the database.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import logging
import os
import re
import time
from collections import deque
from datetime import date, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

from . import announce, config, db, media
from .net import client

log = logging.getLogger("radio.telegram")

API = "https://api.telegram.org"
COVER = Path(__file__).parent / "assets" / "telegram-cover.jpg"  # used when there is no song/playlist art
CAPTION_LIMIT = 1024  # Telegram's limit for photo captions
KEEP_POSTS = 20

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": False,
    "token": "",
    "chat_id": "",  # -100… for a group, or @channelname
    "site_url": "",  # the button opens this
    "announce_minutes": 60,
    "button_text": "🎧 Слушать эфир",
    "queue_size": 5,  # songs listed in the intro message
    "thread_id": "",  # topic in a forum-style group; empty = the main chat
    "pin_live": True,  # pin the message while the show is on air (needs the "pin messages" right)
    "song_button": True,  # a "YouTube Music" button under each song
    "like_button": True,  # a "like" button under each song (same likes as the radio page)
    "queue_before_end": 30,  # seconds before a song ends to add the songs coming up (0 = off)
}

MONTHS_GEN = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
              "сентября", "октября", "ноября", "декабря"]

# Telegram error texts that mean "that picture didn't work": fall back to the station cover.
_BAD_PHOTO = ("file identifier", "http url", "web page content", "photo", "image", "media_empty", "wrong remote file")
_GONE = ("message to edit not found", "message_id_invalid", "message can't be edited")


class TelegramError(Exception):
    def __init__(self, message: str, code: int = 0) -> None:
        super().__init__(message)
        self.code = code


# ====================================================================== configuration


async def get_config() -> dict[str, Any]:
    stored = await db.kv_get("telegram", {}) or {}
    return {**DEFAULT_CONFIG, **{k: v for k, v in stored.items() if k in DEFAULT_CONFIG}}


async def save_config(patch: dict[str, Any]) -> dict[str, Any]:
    cfg = {**await get_config(), **{k: v for k, v in patch.items() if k in DEFAULT_CONFIG}}
    await db.kv_set("telegram", cfg)
    return cfg


def ready(cfg: dict) -> bool:
    return bool(cfg.get("enabled") and cfg.get("token") and str(cfg.get("chat_id") or "").strip())


def public_config(cfg: dict) -> dict:
    """For the control panel: everything except the token itself."""
    token = str(cfg.get("token") or "")
    hint = f"{token.split(':')[0]}:…{token[-4:]}" if ":" in token else ("set" if token else "")
    return {
        **{k: v for k, v in cfg.items() if k != "token"},
        "token_set": bool(token),
        "token_hint": hint,
        "polling_ok": polling_ok(),
        "bot_username": bot_username(),
        "polling_error": polling_error(),
    }


# ====================================================================== message texts (pure)


def esc(value: Any) -> str:
    return html.escape(str(value or ""), quote=False)


def song_url(item: dict) -> str:
    vid = item.get("video_id")
    return f"https://music.youtube.com/watch?v={vid}" if vid else ""


def cut(value: Any, limit: int) -> str:
    s = " ".join(str(value or "").split())
    return s if len(s) <= limit else s[: limit - 1].rstrip() + "…"


def day_line(d: date) -> str:
    """"Пятница, 4 декабря"."""
    return f"{announce.WEEKDAYS[d.weekday()].capitalize()}, {d.day} {MONTHS_GEN[d.month - 1]}"


def mmss(seconds: float) -> str:
    s = int(round(seconds or 0))
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


def _header(icon: str, text: str, station: str) -> str:
    return f"{icon} <b>{esc(text)}</b> · {esc(station)}"


def _playlist_line(playlist: dict | None) -> str | None:
    if not playlist or not playlist.get("name"):
        return None
    return f"💿 Плейлист «{esc(cut(playlist['name'], 60))}»"


def _extra_playlists_line(extra_playlists: list[dict] | None) -> str | None:
    items = [ep for ep in (extra_playlists or []) if ep.get("name")]
    if not items:
        return None
    parts = [
        f"«{esc(cut(ep['name'], 40))}»" + (f" ({int(ep['share_pct'])}%)" if ep.get("share_pct") else "")
        for ep in items
    ]
    return ("🎶 Доп. плейлисты: " if len(parts) > 1 else "🎶 Доп. плейлист: ") + ", ".join(parts)


def _song_line(n: int, it: dict) -> str:
    mark = {"extra": " 🎶", "related": " ✨", "favorites": " ❤️", "request": " 🎤"}.get(it.get("source") or "", "")
    return f"{n}. {esc(cut(it.get('artist'), 40))} — {esc(cut(it.get('title'), 60))}{mark}"


def _quote(lines: list[str], expandable: bool) -> str:
    return f"<blockquote{' expandable' if expandable else ''}>" + "\n".join(lines) + "</blockquote>"


def _join(*lines: str | None) -> str:
    """Lines joined with newlines. None is left out; "" is a blank line between groups."""
    out: list[str] = []
    for ln in lines:
        if ln is None:
            continue
        if ln == "" and (not out or out[-1] == ""):
            continue
        out.append(ln)
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out)


def _next_line(next_start: datetime | None) -> str | None:
    if not next_start:
        return None
    return f"📅 Следующий эфир: {day_line(next_start.date()).lower()}, в {next_start:%H:%M}"


def view_announce(station: str, start: datetime, duration_min: int, playlist: dict | None,
                  extra_playlists: list[dict] | None = None) -> dict:
    caption = _join(
        _header("🔔", "Скоро в эфире", station),
        "",
        f"📅 {day_line(start.date())}, начало в {start:%H:%M}",
        f"⏱ {announce.duration_words(duration_min).capitalize()} музыки",
        _playlist_line(playlist),
        _extra_playlists_line(extra_playlists),
        "",
        "Подключайтесь — до встречи в эфире!",
    )
    return {"state": "announce", "photo": (playlist or {}).get("thumbnail") or "", "caption": caption}


def _with_queue(lines: list[str | None], up_next: list[dict]) -> str:
    """``lines`` plus "Далее в эфире" and the songs coming up, as many as fit in a caption."""
    queue = list(up_next)
    while True:
        caption = _join(
            *lines,
            "",
            "<b>Далее в эфире:</b>" if queue else None,
            # More than three songs: collapsed to a preview, the rest opens on tap.
            _quote([_song_line(i, it) for i, it in enumerate(queue, 1)], expandable=len(queue) > 3)
            if queue else None,
        )
        if len(caption) <= CAPTION_LIMIT or not queue:
            return caption
        queue.pop()


def view_intro(station: str, day: date, playlist: dict | None, up_next: list[dict], mixed: bool,
               favorites: bool = False, extra_playlists: list[dict] | None = None) -> dict:
    caption = _with_queue([
        _header("🔴", "В эфире", station),
        "",
        f"📅 {day_line(day)}",
        _playlist_line(playlist),
        _extra_playlists_line(extra_playlists),
        "✨ Плюс похожие треки, подобранные под плейлист" if mixed else None,
        "❤️ В финале — самые любимые треки слушателей" if favorites else None,
        "🎙 Ведущий открывает эфир",
    ], up_next)
    photo = (playlist or {}).get("thumbnail") or (up_next[0].get("thumbnail") if up_next else "") or ""
    return {"state": "intro", "photo": photo, "caption": caption}


def view_song(station: str, day: date, playlist: dict | None, item: dict, section: dict | None,
              up_next: list[dict] | None = None) -> dict:
    """The song on air. With ``up_next`` (sent as the song nears its end) the songs coming up are added."""
    if item.get("source") == "favorites":
        rank = item.get("rank")
        origin = "❤️ <i>Любимое слушателей" + (f" · №{rank} по лайкам" if rank else "") + "</i>"
    elif item.get("source") == "request":
        req = item.get("requester") or ""
        origin = f"🎤 <i>По заявке слушателя{f' · {esc(cut(req, 40))}' if req else ''}</i>"
    elif item.get("source") == "extra":
        name = item.get("playlist_name") or (section or {}).get("subtitle") or ""
        origin = f"🎶 <i>Доп. плейлист «{esc(cut(name, 60))}»</i>" if name else "🎶 <i>Доп. плейлист</i>"
    elif item.get("source") == "related":
        seeds = (section or {}).get("seeds") or []
        origin = "✨ <i>Похожий трек" + (f" · в духе: {esc(announce.join_names(seeds))}" if seeds else "") + "</i>"
    else:
        name = (playlist or {}).get("name")
        origin = f"💿 <i>Из плейлиста «{esc(cut(name, 60))}»</i>" if name else "💿 <i>Из плейлиста</i>"
    title = f"<b>{esc(cut(item.get('title'), 120))}</b>"
    url = song_url(item)
    if url:  # the title itself opens the song
        title = f'<a href="{html.escape(url, quote=True)}">{title}</a>'
    caption = _with_queue([
        _header("🔴", "В эфире", station),
        "",
        f"🎵 {title}",
        f"👤 {esc(cut(item.get('artist'), 100))}",
        f"⏱ {mmss(item.get('duration') or 0)}" if item.get("duration") else None,
        "",
        origin,
        f"📅 {day_line(day)}",
    ], up_next or [])
    buttons = [{"text": "▶️ Трек на YouTube Music", "url": url}] if url else []
    view = {"state": "next" if up_next else "song", "photo": item.get("thumbnail") or "", "caption": caption,
            "buttons": buttons}
    if item.get("video_id"):
        view["like"] = {"video_id": item["video_id"], "count": 0}  # filled in when sent
    return view


def like_text(count: int) -> str:
    return f"❤️ Нравится · {count}" if count else "🤍 Нравится"


def view_ended(station: str, day: date, played: int, next_start: datetime | None) -> dict:
    songs = f"Прозвучало {played} {announce.plural(played, ('трек', 'трека', 'треков'))}." if played else ""
    caption = _join(
        _header("⏹", "Эфир завершён", station),
        "",
        f"📅 {day_line(day)}",
        f"Спасибо, что были с нами! {songs}".strip(),
        "",
        _next_line(next_start),
    )
    return {"state": "ended", "photo": "", "caption": caption}


def view_cancelled(station: str, start: datetime, next_start: datetime | None) -> dict:
    caption = _join(
        _header("⚠️", "Эфир не состоялся", station),
        "",
        f"📅 {day_line(start.date())}, {start:%H:%M}: сегодня без эфира, простите!",
        "",
        _next_line(next_start),
    )
    return {"state": "cancelled", "photo": "", "caption": caption}


# ====================================================================== Bot API


async def call(token: str, method: str, data: dict | None = None, files: dict | None = None) -> Any:
    """One Bot API call. Errors never include the URL, which carries the token."""
    url = f"{API}/bot{token}/{method}"
    for attempt in range(3):
        try:
            if files:
                r = await client().post(url, data=data, files=files, timeout=60)
            else:
                r = await client().post(url, json=data or {}, timeout=30)
        except httpx.HTTPError as exc:
            if attempt < 2:  # a blip: try again shortly
                await asyncio.sleep(2 * (attempt + 1))
                continue
            raise TelegramError(f"Could not reach Telegram ({type(exc).__name__})") from None
        try:
            body = r.json()
        except ValueError:
            raise TelegramError(f"Telegram answered HTTP {r.status_code}", r.status_code) from None
        if body.get("ok"):
            return body.get("result")
        retry = (body.get("parameters") or {}).get("retry_after")
        if r.status_code == 429 and retry and attempt < 2:
            await asyncio.sleep(min(float(retry), 60))
            continue
        if r.status_code >= 500 and attempt < 2:
            await asyncio.sleep(2 * (attempt + 1))
            continue
        if r.status_code in (401, 404) and "chat" not in str(body.get("description", "")).lower():
            raise TelegramError("Telegram rejected the bot token", r.status_code)
        raise TelegramError(str(body.get("description") or f"HTTP {r.status_code}"), r.status_code)
    raise TelegramError("Telegram keeps failing or asking to slow down")


_file_ids: dict[tuple[str, str], str] = {}  # (bot token, picture) -> file_id of an uploaded picture
_YT_THUMB = re.compile(r"^https?://i\d?\.ytimg\.com/vi(?:_webp)?/([A-Za-z0-9_-]+)/")
# Centre square. YouTube thumbnails hold a 16:9 picture across the full width (4:3 ones add black
# bars above and below), so the square side is at most 9/16 of the width; other pictures just
# lose their longer sides.
_SQUARE = "crop=w='if(gt(iw,ih),min(ih,iw*9/16),min(iw,ih))':h='ow',scale='min(iw,1080)':-2"


def _sources(url: str) -> list[str]:
    """Where to get a picture: for YouTube thumbnails, the largest size first."""
    m = _YT_THUMB.match(url)
    if not m:
        return [url]
    base = f"https://i.ytimg.com/vi/{m.group(1)}/"
    return [base + name for name in ("maxresdefault.jpg", "sddefault.jpg", "hqdefault.jpg")]


async def square_photo(url: str) -> bytes | None:
    """The picture at ``url`` cropped to a square JPEG (cached on disk), or None."""
    path = config.COVERS_DIR / (hashlib.sha1(url.encode()).hexdigest()[:20] + ".jpg")
    if path.exists():
        os.utime(path)  # recently used: keep it through cache cleanup
        return path.read_bytes()
    for src in _sources(url):
        try:
            r = await client().get(src, timeout=15)
        except httpx.HTTPError:
            continue
        if r.status_code != 200 or len(r.content) < 1000 or not r.headers.get("content-type", "").startswith("image/"):
            continue
        raw = path.with_suffix(".src")
        tmp = path.with_suffix(".part.jpg")
        raw.write_bytes(r.content)
        try:
            code, out = await media.run("ffmpeg", "-v", "error", "-y", "-i", str(raw), "-vf", _SQUARE,
                                        "-frames:v", "1", "-q:v", "3", str(tmp), timeout=30)
        except media.MediaError as exc:
            code, out = 1, str(exc)
        finally:
            raw.unlink(missing_ok=True)
        if code == 0 and tmp.exists() and tmp.stat().st_size > 1000:
            os.replace(tmp, path)
            return path.read_bytes()
        tmp.unlink(missing_ok=True)
        log.info("Could not make a square picture from %s: %s", src, out.strip()[-200:])
    return None


def markup(cfg: dict, view: dict | None = None, likes: bool | None = None) -> dict | None:
    """Buttons under the message: the radio site, then the song's like button and its own link.

    The like button is there only while presses can be received (``likes``; by default whether
    the bot is polling Telegram right now). An edit without buttons removes the old ones, so the
    song buttons go away after the show.
    """
    rows = []
    url = str(cfg.get("site_url") or "").strip()
    if url:
        rows.append([{"text": cfg.get("button_text") or DEFAULT_CONFIG["button_text"], "url": url}])
    song_row = []
    like = (view or {}).get("like")
    if like and cfg.get("like_button", True) and (polling_ok() if likes is None else likes):
        song_row.append({"text": like_text(int(like.get("count") or 0)), "callback_data": f"like:{like['video_id']}"})
    if view and cfg.get("song_button", True) and view.get("buttons"):
        # Beside the like button the long label would be cut on phones.
        song_row += [{**b, "text": "▶️ YouTube Music"} for b in view["buttons"]] if song_row else view["buttons"]
    if song_row:
        rows.append(song_row)
    return {"inline_keyboard": rows} if rows else None


async def _photo_call(cfg: dict, method: str, view: dict, extra: dict) -> dict:
    """sendPhoto / editMessageMedia with the view's picture, cropped to a square.

    Each picture is uploaded once per bot, then reused by file id. Falls back to the (square)
    station cover when the view has no picture, it can't be fetched, or Telegram rejects it.
    """
    token = cfg["token"]
    url = view.get("photo") or ""
    sources: list[tuple[str, str, Any]] = []  # (picture key, "id" | "file", file id | JPEG bytes)
    if url:
        if (token, url) in _file_ids:
            sources.append((url, "id", _file_ids[(token, url)]))
        elif (jpeg := await square_photo(url)) is not None:
            sources.append((url, "file", jpeg))
    if (token, "cover") in _file_ids:
        sources.append(("cover", "id", _file_ids[(token, "cover")]))
    sources.append(("cover", "file", COVER.read_bytes()))

    last: TelegramError | None = None
    for i, (key, kind, value) in enumerate(sources):
        data: dict[str, Any] = dict(extra)
        files = None
        if method == "sendPhoto":
            data.update(caption=view["caption"], parse_mode="HTML")
            if kind == "file":
                files = {"photo": ("cover.jpg", value, "image/jpeg")}
            else:
                data["photo"] = value
        else:
            media_ref = "attach://pic" if kind == "file" else value
            data["media"] = {"type": "photo", "media": media_ref, "caption": view["caption"], "parse_mode": "HTML"}
            if kind == "file":
                files = {"pic": ("cover.jpg", value, "image/jpeg")}
        buttons = markup(cfg, view)  # leaving it out of an edit removes old buttons
        if buttons:
            data["reply_markup"] = buttons
        if files:  # multipart: nested values go as JSON strings
            data = {k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else str(v) for k, v in data.items()}
        try:
            result = await call(token, method, data, files)
        except TelegramError as exc:
            msg = str(exc).lower()
            is_last = i == len(sources) - 1
            if not is_last and exc.code == 400 and any(m in msg for m in _BAD_PHOTO) and "not modified" not in msg:
                if kind == "id":
                    _file_ids.pop((token, key), None)
                log.info("Telegram could not use the picture (%s); trying the next one", exc)
                last = exc
                continue
            raise
        if kind == "file" and isinstance(result, dict) and result.get("photo"):
            if len(_file_ids) > 2000:
                _file_ids.clear()
            _file_ids[(token, key)] = result["photo"][-1]["file_id"]
        return result if isinstance(result, dict) else {}
    raise last or TelegramError("Could not send the picture")


def _target(cfg: dict) -> dict:
    out: dict[str, Any] = {"chat_id": str(cfg["chat_id"]).strip()}
    thread = str(cfg.get("thread_id") or "").strip()
    if thread:
        out["message_thread_id"] = int(thread)
    return out


async def send(cfg: dict, view: dict, silent: bool = False) -> int:
    extra = _target(cfg)
    if silent:
        extra["disable_notification"] = True
    msg = await _photo_call(cfg, "sendPhoto", view, extra)
    return int(msg["message_id"])


async def pin(cfg: dict, message_id: int, on: bool) -> None:
    chat = str(cfg["chat_id"]).strip()
    if on:  # silently: no "pinned a message" ping
        await call(cfg["token"], "pinChatMessage", {"chat_id": chat, "message_id": message_id, "disable_notification": True})
    else:
        await call(cfg["token"], "unpinChatMessage", {"chat_id": chat, "message_id": message_id})


async def edit(cfg: dict, message_id: int, view: dict) -> None:
    try:
        await _photo_call(cfg, "editMessageMedia", view,
                          {"chat_id": str(cfg["chat_id"]).strip(), "message_id": message_id})
    except TelegramError as exc:
        if "not modified" not in str(exc).lower():
            raise


async def edit_buttons(cfg: dict, message_id: int, view: dict) -> None:
    """Only the buttons (a new like count), without touching the picture or the caption."""
    try:
        await call(cfg["token"], "editMessageReplyMarkup", {
            "chat_id": str(cfg["chat_id"]).strip(), "message_id": message_id,
            "reply_markup": markup(cfg, view) or {"inline_keyboard": []}})
    except TelegramError as exc:
        if "not modified" not in str(exc).lower():
            raise


async def with_like_count(view: dict) -> dict:
    """The view with the song's like count as it is now."""
    like = view.get("like")
    if not like:
        return view
    count = (await db.like_counts([like["video_id"]])).get(like["video_id"], 0)
    return {**view, "like": {**like, "count": count}}


async def check(cfg: dict) -> dict:
    """Bot name, and whether it can post in the chat."""
    if not cfg.get("token"):
        raise TelegramError("Paste the bot token first")
    me = await call(cfg["token"], "getMe")
    out: dict[str, Any] = {"bot": me.get("username"), "bot_name": me.get("first_name")}
    chat_id = str(cfg.get("chat_id") or "").strip()
    if chat_id:
        chat = await call(cfg["token"], "getChat", {"chat_id": chat_id})
        member = await call(cfg["token"], "getChatMember", {"chat_id": chat_id, "user_id": me["id"]})
        status = member.get("status")
        perms = chat.get("permissions") or {}
        can_post = status in ("administrator", "creator") or (
            status == "member" and chat.get("type") in ("group", "supergroup")
            and perms.get("can_send_photos", True) is not False
        )
        can_pin = status == "creator" or (status == "administrator" and bool(member.get("can_pin_messages", True)))
        out.update(chat=chat.get("title") or chat.get("username") or chat_id, chat_type=chat.get("type"),
                   status=status, can_post=bool(can_post), can_pin=can_pin, forum=bool(chat.get("is_forum")))
    return out


async def recent_chats(token: str) -> list[dict]:
    """Chats the bot has seen lately (being added to a group, messages there). Telegram keeps 24 h.

    While the like poller runs, it is the one reading updates (Telegram allows one reader), so
    the chats come from what it has seen.
    """
    if not token:
        raise TelegramError("Paste the bot token first")
    if polling_ok() and _poll["token"] == token:
        return _chats_from(list(_poll["recent"]))
    try:
        updates = await call(token, "getUpdates", {"timeout": 0, "allowed_updates": UPDATE_TYPES})
    except TelegramError as exc:
        if exc.code == 409:
            raise TelegramError("This bot has a webhook set, so it can't list chats. Enter the chat ID by hand.") from None
        raise
    return _chats_from(updates or [])


def _chats_from(updates: list[dict]) -> list[dict]:
    chats: dict[str, dict] = {}
    for u in updates:
        for key in ("message", "channel_post", "my_chat_member", "chat_member", "edited_message"):
            obj = u.get(key) or {}
            chat = obj.get("chat")
            if not chat or chat.get("type") == "private":
                continue
            cid = str(chat["id"])
            entry = chats.setdefault(cid, {"id": cid, "title": chat.get("title") or chat.get("username") or "",
                                           "type": chat.get("type"), "topics": {}})
            # In a group with topics, a message there carries the topic id (and its name when it opened the topic).
            if obj.get("is_topic_message") and obj.get("message_thread_id"):
                tid = str(obj["message_thread_id"])
                name = (obj.get("forum_topic_created") or (obj.get("reply_to_message") or {}).get("forum_topic_created")
                        or {}).get("name")
                entry["topics"][tid] = name or entry["topics"].get(tid) or f"Topic {tid}"
    return [{**c, "topics": [{"id": k, "name": v} for k, v in c["topics"].items()]} for c in chats.values()]


async def play_through(cfg: dict, views: list[dict], pause: float = 5.0) -> None:
    """Test: one message that steps through every state, like a real show does."""
    message_id = await send(cfg, views[0], silent=True)
    for v in views[1:]:
        await asyncio.sleep(pause)
        await edit(cfg, message_id, v)
    log.info("Telegram test message went through %d states", len(views))


# ====================================================================== like presses & login (getUpdates)

UPDATE_TYPES = ["message", "channel_post", "my_chat_member", "chat_member", "callback_query"]
OnLike = Callable[[str, dict], Awaitable[str]]  # (video id, Telegram user) -> the answer shown to them
OnStart = Callable[[str, dict], Awaitable[str]]  # (/start payload, Telegram user) -> reply in private chat
OnRequest = Callable[[str, dict], Awaitable[str]]  # (song name or link, Telegram user) -> HTML reply
_poll: dict[str, Any] = {"ok": False, "token": "", "bot_username": "", "error": "", "recent": deque(maxlen=300)}


def polling_ok() -> bool:
    """Whether updates (like presses and login confirmations) are being received right now."""
    return bool(_poll["ok"])


def bot_username() -> str:
    return str(_poll["bot_username"] or "")


def polling_error() -> str:
    return str(_poll["error"] or "")


def login_ready() -> bool:
    """Whether the website can sign listeners in via the Telegram bot right now."""
    return bool(_poll["ok"] and _poll["bot_username"])


def _private_start(u: dict) -> tuple[dict, str] | None:
    msg = u.get("message")
    if not isinstance(msg, dict) or (msg.get("chat") or {}).get("type") != "private":
        return None
    text = str(msg.get("text") or "").strip()
    if not text.startswith("/start"):
        return None
    parts = text.split(None, 1)
    if parts[0].split("@", 1)[0].lower() != "/start":
        return None
    return msg, (parts[1].strip() if len(parts) > 1 else "")


_REQUEST_COMMANDS = {"/request", "/req", "/заказ"}


def _request_message(u: dict, bot_user: str, group_chat_id: str) -> tuple[dict, str] | None:
    """(message, query) when ``u`` is a song request, else None.

    ``/request``, ``/req`` or ``/заказ`` (optionally ``@bot``) count in private chats and in the
    station's group (or in any group when addressed to this bot by name). In a private chat a plain
    message, or a YouTube link, is a request as well. The query is "" for a bare command.
    """
    msg = u.get("message")
    if not isinstance(msg, dict):
        return None
    text = str(msg.get("text") or "").strip()
    if not text:
        return None
    chat = msg.get("chat") or {}
    private = chat.get("type") == "private"
    if not text.startswith("/"):
        return (msg, text) if private else None
    parts = text.split(None, 1)
    command, _, target = parts[0].partition("@")
    if command.lower() not in _REQUEST_COMMANDS:
        return None
    if target and bot_user and target.lower() != bot_user.lower():
        return None  # meant for another bot
    query = parts[1].strip() if len(parts) > 1 else ""
    if private or target:
        return msg, query
    if group_chat_id and str(chat.get("id")) == group_chat_id:
        return msg, query
    return None


async def poll_updates(on_like: OnLike, on_start: OnStart | None = None, on_request: OnRequest | None = None) -> None:
    """Long-poll Telegram for like presses, private /start login confirmations and song requests."""
    offset, warned, first = 0, "", True
    while True:
        cfg = await get_config()
        token = str(cfg.get("token") or "").strip()
        if not token:
            _poll.update(ok=False, token="", bot_username="", error="")
            await asyncio.sleep(5)
            continue
        if token != _poll["token"]:
            offset, first = 0, True
            _poll.update(token=token, ok=False, bot_username="", error="")
            _poll["recent"].clear()
        try:
            updates = await call(token, "getUpdates",
                                 {"offset": offset, "timeout": 0 if first else 20, "allowed_updates": UPDATE_TYPES})
        except TelegramError as exc:
            _poll["ok"] = False
            webhook = "webhook" in str(exc).lower()
            _poll["error"] = "The bot has a webhook set" if webhook else str(exc)
            if str(exc) != warned:
                log.warning("Telegram polling is off: %s", _poll["error"])
                warned = str(exc)
            # Another reader (a redeploy overlapping this one) goes away soon; a webhook stays.
            await asyncio.sleep(300 if webhook else 10 if exc.code == 409 else 30)
            continue
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Telegram polling failed")
            _poll.update(ok=False, error="Polling failed")
            await asyncio.sleep(30)
            continue
        first = False
        if not _poll["ok"] and warned:
            log.info("Telegram polling is back")
        _poll["ok"], _poll["error"], warned = True, "", ""
        if not _poll["bot_username"]:
            try:
                me = await call(token, "getMe")
                if isinstance(me, dict) and me.get("username"):
                    _poll["bot_username"] = str(me["username"])
            except TelegramError as exc:
                log.info("Telegram: could not read bot username: %s", exc)
        for u in updates or []:
            offset = max(offset, int(u.get("update_id", 0)) + 1)
            if u.get("callback_query"):
                await _answer(cfg, u["callback_query"], on_like)
            elif on_start and (start := _private_start(u)) is not None:
                await _handle_start(cfg, start[0], start[1], on_start)
            else:
                if on_request and (req := _request_message(u, _poll["bot_username"], str(cfg.get("chat_id") or "").strip())):
                    await _handle_request(cfg, req[0], req[1], on_request)
                _poll["recent"].append(u)  # group messages also feed the chat picker


async def _handle_request(cfg: dict, msg: dict, query: str, on_request: OnRequest) -> None:
    user = msg.get("from") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    if not chat_id or not user.get("id") or user.get("is_bot"):
        return
    try:
        reply = await on_request(query, user)
    except Exception:
        log.exception("Telegram song request failed")
        reply = "Не получилось принять заявку. Попробуйте ещё раз чуть позже."
    if not reply:
        return
    data: dict[str, Any] = {
        "chat_id": chat_id, "text": reply, "parse_mode": "HTML", "disable_web_page_preview": True,
        "reply_to_message_id": msg["message_id"],
    }
    if msg.get("message_thread_id"):  # keep the answer in the same topic of a forum group
        data["message_thread_id"] = msg["message_thread_id"]
    try:
        try:
            await call(cfg["token"], "sendMessage", data)
        except TelegramError as exc:
            if "message_thread_id" not in data or "thread" not in str(exc).lower():
                raise
            data.pop("message_thread_id")  # not a forum topic after all
            await call(cfg["token"], "sendMessage", data)
    except TelegramError as exc:
        log.info("Telegram: could not answer a song request: %s", exc)


async def _handle_start(cfg: dict, msg: dict, payload: str, on_start: OnStart) -> None:
    user = msg.get("from") or {}
    chat_id = (msg.get("chat") or {}).get("id")
    if not chat_id or not user.get("id"):
        return
    try:
        reply = await on_start(payload, user)
    except Exception:
        log.exception("Telegram /start failed")
        reply = "Не получилось выполнить вход. Попробуйте ещё раз на сайте."
    if reply:
        try:
            await call(cfg["token"], "sendMessage", {
                "chat_id": chat_id, "text": reply, "parse_mode": "HTML", "disable_web_page_preview": True,
            })
        except TelegramError as exc:
            log.info("Telegram: could not reply to /start: %s", exc)


async def _answer(cfg: dict, cq: dict, on_like: OnLike) -> None:
    data = str(cq.get("data") or "")
    text = ""
    try:
        if data.startswith("like:") and cq.get("from", {}).get("id"):
            text = await on_like(data[5:], cq["from"])
    except Exception:
        log.exception("Telegram like failed")
        text = "Не получилось. Попробуйте ещё раз."
    try:  # stops the button's spinner; the text shows as a small toast
        await call(cfg["token"], "answerCallbackQuery", {"callback_query_id": cq["id"], "text": text[:190]})
    except TelegramError as exc:
        log.info("Telegram: could not answer a button press: %s", exc)


# ====================================================================== per-show message


EDIT_GAP = 1.5  # seconds between two calls for the same show; keeps bursts (skips) well inside the limits
LIVE = {"intro", "song", "next"}
OVER = {"ended", "cancelled"}


class Notifier:
    """Keeps each show's message up to date. Updates run in the background, in order;
    if several pile up while Telegram is slow, only the newest is sent."""

    def __init__(self) -> None:
        self._pending: dict[str, tuple[dict, frozenset[str] | None, bool]] = {}
        self._song_views: dict[str, dict] = {}  # show id -> the song view its message shows (for like counts)
        self._workers: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()
        self._posted: set[str] = set()

    def update(self, sid: str, view: dict, only_if: set[str] | None = None) -> None:
        """Show ``view`` in the show's message (posting it if there is none yet).

        With ``only_if``, only an existing message whose state is in that set is changed.
        """
        self._pending[sid] = (view, frozenset(only_if) if only_if is not None else None, False)
        if only_if is None:
            self._posted.add(sid)
        if view.get("like"):
            self._song_views[sid] = view
        else:
            self._song_views.pop(sid, None)
        self._start(sid)

    def refresh_likes(self, sid: str, video_id: str) -> None:
        """The song's like count changed: update the button, if the message shows that song."""
        view = self._song_views.get(sid)
        if not view or view["like"]["video_id"] != video_id or sid in self._pending:
            return  # a pending update reads the count when it is sent
        self._pending[sid] = (view, frozenset({"song", "next"}), True)
        self._start(sid)

    def _start(self, sid: str) -> None:
        worker = self._workers.get(sid)
        if worker is None or worker.done():
            self._workers[sid] = asyncio.create_task(self._run(sid), name=f"telegram-{sid}")

    async def has_post(self, sid: str) -> bool:
        return sid in self._posted or sid in (await db.kv_get("telegram_posts", {}) or {})

    async def _run(self, sid: str) -> None:
        while sid in self._pending:
            view, only_if, buttons_only = self._pending.pop(sid)
            try:
                await self._apply(sid, view, only_if, buttons_only)
            except TelegramError as exc:
                log.warning("Telegram (%s, %s): %s", sid, view["state"], exc)
            except Exception:
                log.exception("Telegram update failed")
            await asyncio.sleep(EDIT_GAP)
        self._workers.pop(sid, None)

    async def _apply(self, sid: str, view: dict, only_if: frozenset[str] | None, buttons_only: bool = False) -> None:
        async with self._lock:
            cfg = await get_config()
            if not ready(cfg):
                return
            view = await with_like_count(view)
            chat = str(cfg["chat_id"]).strip()
            posts: dict = await db.kv_get("telegram_posts", {}) or {}
            post = posts.get(sid)
            if post and post.get("chat_id") != chat:
                post = None  # the chat was changed since
            if only_if is not None and (not post or post.get("state") not in only_if):
                return
            if buttons_only:
                try:
                    await edit_buttons(cfg, int(post["message_id"]), view)
                except TelegramError as exc:
                    if not any(m in str(exc).lower() for m in _GONE):
                        raise
                return
            if post:
                try:
                    await edit(cfg, int(post["message_id"]), view)
                except TelegramError as exc:
                    if not any(m in str(exc).lower() for m in _GONE):
                        raise
                    log.info("Telegram message for %s is gone (%s)", sid, exc)
                    post = None
                    if only_if is not None:
                        posts.pop(sid, None)
                        await db.kv_set("telegram_posts", posts)
                        return
            if not post:
                post = {"chat_id": chat, "message_id": await send(cfg, view)}
                log.info("Telegram: posted the %s message for %s", view["state"], sid)
            await self._pin(cfg, sid, post, view["state"])
            post.update(state=view["state"], t=time.time())
            posts[sid] = post
            newest = sorted(posts.items(), key=lambda kv: kv[1].get("t", 0))[-KEEP_POSTS:]
            await db.kv_set("telegram_posts", dict(newest))

    @staticmethod
    async def _pin(cfg: dict, sid: str, post: dict, state: str) -> None:
        """Pinned while on air, unpinned when it's over. A missing right is logged once, not fatal."""
        want = bool(cfg.get("pin_live", True)) and state in LIVE
        if want == bool(post.get("pinned")) or (want and post.get("pin_failed")) or (not want and state not in OVER):
            return
        try:
            await pin(cfg, int(post["message_id"]), want)
            post["pinned"] = want
        except TelegramError as exc:
            if want:
                post["pin_failed"] = True
                log.warning("Telegram: can't pin the %s message (%s). Give the bot the 'Pin messages' right.", sid, exc)
            else:
                post["pinned"] = False
