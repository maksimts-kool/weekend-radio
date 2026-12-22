"""The station: APScheduler jobs that prepare shows ahead of time and put them on air."""

from __future__ import annotations

import asyncio
import html
import json
import logging
import time
from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger

from . import auth, config, db, media, rotation, telegram, youtube
from .broadcast import Broadcaster, Hub
from .liquidsoap import LiquidsoapError, liquidsoap
from .schedule import DAY_NAMES, Occurrence, current_or_next, next_after, occurrences, show_id as make_show_id
from .showbuilder import BuildError, build_show

log = logging.getLogger("radio.station")

LATE_START_LIMIT = 15 * 60  # starting later than this joins the show in progress instead
REJOIN_PATIENCE = 5 * 60  # after a restart, keep trying to get a live show back on air this long
REQUEST_WINDOW_HOURS = 6  # a listener's requests of the last N hours count against their limit
TG_REQUEST_BURST = 6  # Telegram messages per listener per minute that are looked up as requests


def public_request(r: dict) -> dict:
    """A song request as listeners may see it (no listener id)."""
    keys = ("id", "video_id", "title", "artist", "thumbnail", "duration", "requester_name", "source", "status",
            "created_at")
    return {k: r.get(k) for k in keys}


def personal_request(r: dict) -> dict:
    """A request as its own requester sees it: the public fields plus the admin's note and when it played."""
    return {**public_request(r), "note": r.get("note") or "", "played_at": r.get("played_at")}


def resume_point(show: dict) -> float | None:
    """Seconds into a stopped show where it was stopped, or None if it can't be continued."""
    total = show.get("total") or (show.get("timeline") or {}).get("total")
    if show.get("status") != "stopped" or not total or not show.get("started_at") or not show.get("ended_at"):
        return None
    pos = (datetime.fromisoformat(show["ended_at"]) - datetime.fromisoformat(show["started_at"])).total_seconds()
    return pos if 0 <= pos < float(total) - 30 else None


AIRABLE = ("ready", "done", "stopped", "missed")  # statuses of shows that can be put on air by hand
DELETED = "deleted"  # hidden, and kept only until its time slot is over so the schedule won't rebuild it


class ShowError(RuntimeError):
    """A show action that can't be done, with a message for the admin and an HTTP status."""

    def __init__(self, message: str, status: int = 409) -> None:
        super().__init__(message)
        self.status = status


def show_actions(show: dict, busy: bool) -> list[str]:
    """What an admin can do with a show right now. ``busy``: a show is on air or coming back on air."""
    total = show.get("total") or (show.get("timeline") or {}).get("total")
    can_continue = resume_point(show) is not None
    actions = []
    if not busy and can_continue:
        actions.append("resume")
    if not busy and total and show.get("status") in AIRABLE:
        actions.append("air")
    if show.get("status") == "live" or can_continue:
        actions.append("end")
    return [*actions, "delete"]


class Station:
    def __init__(self) -> None:
        self.hub = Hub()
        self.broadcast = Broadcaster(liquidsoap)
        self.broadcast.on_item = self._on_item
        self.broadcast.on_end = self._on_show_end
        self.broadcast.notify = self.publish
        self.broadcast.on_request_started = self._on_request_started
        self.broadcast.on_request_ended = self._on_request_ended
        self.scheduler = AsyncIOScheduler(
            timezone=config.TZ,
            job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 600},
        )
        self.prep_tasks: dict[str, asyncio.Task] = {}
        self.progress: dict[str, dict] = {}
        self.go_live_after_prep: set[str] = set()
        self._stored_start: dict[str, float] = {}  # show id -> show start last written to the DB
        self.telegram = telegram.Notifier()
        self._tg_timer: asyncio.Task | None = None  # adds the queue as the current song nears its end
        self.resuming: str | None = None  # a show that was live before a restart and is coming back
        self._rejoin_task: asyncio.Task | None = None
        self._tg_poller: asyncio.Task | None = None  # receives presses of the Telegram like button
        self._request_tasks: set[asyncio.Task] = set()  # downloads of requests on their way to the air
        self._show_control = asyncio.Lock()  # one air/continue/end/delete at a time (double clicks, two admins)
        self._baked_playing: int | None = None  # a request that is part of the show's timeline and on air
        self._tg_request_times: dict[int, deque] = defaultdict(deque)

    def now(self) -> datetime:
        return datetime.now(config.TZ)

    # ---------------------------------------------------------------- lifecycle

    async def start(self) -> None:
        if await self._seed_library():
            log.info("Imported playlists from %s", config.PLAYLIST_SEED)
        # After a restart (redeploy, crash, reboot): unfinished preparations start over, and a
        # "Go live now" that was still preparing goes live once it is ready.
        now = self.now()
        for show in await db.shows_with_status("preparing", "planned"):
            if not show["manual"]:
                await db.update_show(show["id"], status="planned")  # sync() prepares it again
                continue
            end = datetime.fromisoformat(show["scheduled_start"]) + timedelta(minutes=show["duration_min"])
            if show["status"] == "preparing" and now < end:
                await db.update_show(show["id"], status="planned")
                self.go_live_after_prep.add(show["id"])
                self.prepare(show["id"])
            elif show["status"] == "preparing":  # "planned" ones were cancelled: leave them
                await db.update_show(show["id"], status="stopped", error="Interrupted by a server restart")
        # A show that was live comes back on air at the point it would have reached by now.
        live = sorted(await db.shows_with_status("live"), key=lambda s: s.get("started_at") or "", reverse=True)
        for show in live[1:]:  # only one show can be on air
            await db.update_show(show["id"], status="stopped", ended_at="now")
        if live:
            self.resuming = live[0]["id"]
            self._rejoin_task = asyncio.create_task(self._rejoin_after_restart(live[0]["id"]), name="rejoin")
        else:
            try:
                await liquidsoap.flush_and_skip()  # start from a clean queue
            except LiquidsoapError as exc:
                log.warning("%s (will retry when a show starts)", exc)

        # Requests left "playing" by a crash or restart are over.
        for r in await db.list_requests(statuses=("playing",), limit=100):
            await db.update_request(r["id"], status="played", played_at="now")
        self._tg_poller = asyncio.create_task(
            telegram.poll_updates(self.tg_like, self.tg_start, self.tg_request), name="telegram-poll")
        s = self.scheduler
        s.add_job(self.sync, IntervalTrigger(seconds=30), id="sync", next_run_time=self.now())
        s.add_job(self.broadcast.watchdog, IntervalTrigger(seconds=3), id="watchdog")
        s.add_job(self.broadcast.poll_listeners, IntervalTrigger(seconds=10), id="listeners")
        s.add_job(self.cleanup, CronTrigger(hour=5, minute=10), id="cleanup")
        s.start()

    async def shutdown(self) -> None:
        self.scheduler.shutdown(wait=False)
        if self._rejoin_task:
            self._rejoin_task.cancel()
        if self._tg_poller:
            self._tg_poller.cancel()
        for t in self.prep_tasks.values():
            t.cancel()
        for t in list(self._request_tasks):
            t.cancel()

    async def _rejoin_after_restart(self, sid: str) -> None:
        """Bring back the show that was live before the restart. Liquidsoap may still be playing
        it (only the API restarted): then just pick it up, without a gap. Otherwise queue it again
        from where it should be by now. Liquidsoap may still be starting, so keep trying a while."""
        deadline = time.monotonic() + REJOIN_PATIENCE
        last_error = ""
        try:
            while True:
                show = await db.get_show(sid)
                if not show or show["status"] != "live" or self.broadcast.on_air:
                    return
                try:
                    if await self._rejoin(show):
                        return
                except LiquidsoapError as exc:
                    if str(exc) != last_error:
                        log.warning("Waiting for Liquidsoap to bring %s back on air: %s", sid, exc)
                    last_error = str(exc)
                if time.monotonic() > deadline:
                    log.error("Could not bring %s back on air after the restart: %s", sid, last_error)
                    # A scheduled show stays "ready", so sync() keeps trying while its slot lasts;
                    # a manual one can be continued from the control panel.
                    await db.update_show(sid, status="stopped" if show["manual"] else "ready",
                                         error=f"Could not get back on air after a restart: {last_error}")
                    return
                await asyncio.sleep(5)
        finally:
            self.resuming = None
            await self.publish()

    async def _rejoin(self, show: dict) -> bool:
        """One attempt to put a show that was live back on air. Raises LiquidsoapError."""
        sid, timeline = show["id"], show["timeline"]
        if not timeline or not show.get("started_at"):
            await db.update_show(sid, status="stopped", ended_at="now", error="Interrupted by a server restart")
            return True
        started = datetime.fromisoformat(show["started_at"]).timestamp()
        offset = time.time() - started
        if offset >= float(timeline["total"]) - 30:  # it would have finished by now
            await self._on_show_end(sid, True)
            return True
        playing = [m for m in await liquidsoap.playing() if m.get("wr_show") == sid]
        if playing:
            index = max(int(m.get("wr_index") or 0) for m in playing)
            await self.broadcast.adopt(sid, timeline, started, index)
        else:
            await self.broadcast.start(sid, timeline, offset)
            log.info("Back on air after a restart: %s, %.0fs in", sid, offset)
            await self._deliver_waiting_requests(timeline)
        self._stored_start[sid] = self.broadcast.show_started
        await db.update_show(sid, error=None)
        return True

    async def _seed_library(self) -> int:
        if await db.get_library() or not config.PLAYLIST_SEED.exists():
            return 0
        from . import youtube

        data = json.loads(config.PLAYLIST_SEED.read_text())
        count = 0
        for period, url in (data.items() if isinstance(data, dict) else ((e["period"], e["url"]) for e in data)):
            try:
                rotation.parse(period)
                pid = youtube.parse_playlist_id(url)
            except (ValueError, youtube.PlaylistError) as exc:
                log.warning("Skipping seed playlist %s: %s", period, exc)
                continue
            entry = {"period": period, "url": f"https://music.youtube.com/playlist?list={pid}", "playlist_id": pid}
            try:
                pl = await youtube.fetch_playlist(pid)
                entry.update(name=pl["name"], thumbnail=pl["thumbnail"], track_count=len(pl["tracks"]),
                             duration=round(pl["duration"]))
            except youtube.PlaylistError as exc:
                log.warning("Could not read seed playlist %s yet: %s", period, exc)
            await db.save_library_entry(entry)
            count += 1
        return count

    # ---------------------------------------------------------------- scheduling

    async def sync(self) -> None:
        """Make sure every upcoming show has its prepare/air jobs, and catch up on missed ones."""
        settings = await db.get_settings()
        days = await db.get_days()
        now = self.now()
        lead = timedelta(minutes=int(settings.get("prep_lead_minutes") or 180))
        wanted_jobs: set[str] = set()

        for occ in occurrences(days, now):
            sid = occ.show_id
            show = await db.get_show(sid, with_timeline=False)
            if now >= occ.end:
                if show and show["status"] in ("planned", "ready"):
                    await db.update_show(sid, status="missed")
                    await self._tg_cancelled(occ)
                elif show and show["status"] == DELETED:
                    await db.delete_show(sid)
                continue
            await self._tg_announce(occ, show, now)
            prep_at = occ.start - lead
            if now < prep_at:
                self._date_job(f"prep:{sid}", prep_at, self._job_prepare, occ)
                wanted_jobs.add(f"prep:{sid}")
            else:
                if show is None:
                    show = await db.create_show(sid, occ.day, occ.start, occ.duration_min)
                    log.info("Scheduled %s (%s %s)", sid, occ.day, occ.start.strftime("%H:%M"))
                if show["status"] == "planned":
                    self.prepare(sid)
            if now < occ.start:
                self._date_job(f"air:{sid}", occ.start, self._job_air, occ)
                wanted_jobs.add(f"air:{sid}")
            elif show and show["status"] == "ready" and not self.broadcast.on_air:
                await self._air_scheduled(sid, occ)

        # Drop jobs for slots that no longer exist (day disabled or time changed).
        for job in self.scheduler.get_jobs():
            if job.id.startswith(("prep:", "air:")) and job.id not in wanted_jobs:
                job.remove()

    def _date_job(self, job_id: str, when: datetime, func, occ: Occurrence) -> None:
        existing = self.scheduler.get_job(job_id)
        if existing and existing.next_run_time and abs((existing.next_run_time - when).total_seconds()) < 1:
            return
        self.scheduler.add_job(func, DateTrigger(run_date=when), args=[occ], id=job_id, replace_existing=True)

    async def _job_prepare(self, occ: Occurrence) -> None:
        show = await db.get_show(occ.show_id, with_timeline=False)
        if show is None:
            show = await db.create_show(occ.show_id, occ.day, occ.start, occ.duration_min)
        if show["status"] == "planned":
            self.prepare(occ.show_id)

    async def _job_air(self, occ: Occurrence) -> None:
        show = await db.get_show(occ.show_id, with_timeline=False)
        if show is None:
            return
        if show["status"] in ("planned", "preparing"):
            log.warning("Show %s is not ready at its start time; it will air as soon as it is", occ.show_id)
            self.go_live_after_prep.add(occ.show_id)
            if show["status"] == "planned":
                self.prepare(occ.show_id)
        elif show["status"] == "ready":
            await self._air_scheduled(occ.show_id, occ)

    async def _air_scheduled(self, sid: str, occ: Occurrence) -> None:
        if self.broadcast.on_air:
            log.warning("Show %s is due but %s is still on air", sid, self.broadcast.show_id)
            return
        show = await db.get_show(sid)
        if not show or not show["timeline"]:
            return
        now = self.now()
        if show.get("started_at"):  # it was on air before a restart: rejoin where it should be
            offset = (now - datetime.fromisoformat(show["started_at"])).total_seconds()
        else:
            late = (now - occ.start).total_seconds()
            offset = 0.0 if late < LATE_START_LIMIT else late
        if offset >= show["timeline"]["total"] - 30:
            await db.update_show(sid, status="missed")
            return
        await self._air(show, offset)

    async def _air(self, show: dict, offset: float = 0.0) -> bool:
        """Put a show on air. False (with the reason stored on the show) if Liquidsoap didn't take it."""
        try:
            await self.broadcast.start(show["id"], show["timeline"], offset)
        except LiquidsoapError as exc:
            log.error("Could not go on air: %s", exc)
            await db.update_show(show["id"], error=f"Liquidsoap: {exc}")
            return False
        fields: dict = {"status": "live", "error": None, "ended_at": None}
        if not show.get("started_at"):  # keep the original start when rejoining after a restart
            fields["started_at"] = self.now() - timedelta(seconds=offset)
        await db.update_show(show["id"], **fields)
        await self._deliver_waiting_requests(show["timeline"])
        return True

    async def _on_item(self, sid: str, item: dict) -> None:
        if item.get("type") == "track" and item.get("video_id"):
            await db.record_play(item["video_id"], sid)
        await self._track_baked_request(sid, item)
        await self._tg_on_item(sid, item)
        # Keep the stored start in step with skips, so a restart rejoins at the right item.
        started = self.broadcast.show_started
        if abs(started - self._stored_start.get(sid, started)) > 2:
            await db.update_show(sid, started_at=datetime.fromtimestamp(started, config.TZ))
        self._stored_start[sid] = started

    async def _on_show_end(self, sid: str, completed: bool) -> None:
        await db.update_show(sid, status="done" if completed else "stopped", ended_at="now")
        if self._baked_playing is not None:
            await db.update_request(self._baked_playing, status="played", played_at="now")
            self._baked_playing = None
        await self._tg_ended(sid)

    # ---------------------------------------------------------------- song requests

    @staticmethod
    def _requester_tg_id(req: dict) -> int | None:
        rid = str(req.get("requester_id") or "")
        if rid.startswith("tg:") and rid[3:].isdigit():
            return int(rid[3:])
        return None

    async def _notify_requester(self, req: dict, event: str) -> None:
        """Tell the listener who asked (open site tabs, and for approvals/rejections a Telegram DM)."""
        tg_id = self._requester_tg_id(req)
        if tg_id is None:
            return
        try:
            await self.hub.send_to_user(
                tg_id, {"type": "request_update", "event": event, "request": personal_request(req)})
        except Exception:
            log.info("Could not push the request update to user %s", tg_id, exc_info=True)
        if event not in ("approved", "rejected"):
            return  # "playing" is already visible in the chat's now-playing message
        try:
            token = str((await telegram.get_config()).get("token") or "").strip()
            if not token:
                return
            song = f"🎵 <b>{telegram.esc(req.get('artist'))}</b> — «{telegram.esc(req.get('title'))}»"
            if event == "approved":
                where = ("Прозвучит в эфире после текущего трека." if self.broadcast.on_air
                         else "Прозвучит в ближайшем эфире.")
                text = f"✅ Ваша заявка одобрена!\n\n{song}\n{where}"
            else:
                text = f"❌ Ваша заявка отклонена.\n\n{song}"
                if req.get("note"):
                    text += f"\n💬 {telegram.esc(req['note'])}"
            await telegram.call(token, "sendMessage", {
                "chat_id": tg_id, "text": text, "parse_mode": "HTML", "disable_web_page_preview": True})
        except Exception as exc:  # a blocked bot or a network error must never fail the admin action
            log.info("Could not send the request %s DM to %s: %s", event, tg_id, exc)

    async def _on_request_started(self, req_id: int, sid: str) -> None:
        req = await db.update_request(req_id, status="playing", show_id=sid)
        if req:
            await self._notify_requester(req, "playing")

    async def _on_request_ended(self, req_id: int) -> None:
        await db.update_request(req_id, status="played", played_at="now")

    async def _track_baked_request(self, sid: str, item: dict) -> None:
        """Requests made off-air are part of the show's timeline: follow them on and off the air."""
        rid = int(item["request_id"]) if item.get("source") == "request" and item.get("request_id") else None
        live = item is self.broadcast.active_request  # live requests have their own callbacks
        if self._baked_playing is not None and self._baked_playing != rid:
            await db.update_request(self._baked_playing, status="played", played_at="now")
            self._baked_playing = None
        if rid is not None and not live:
            req = await db.update_request(rid, status="playing", show_id=sid)
            self._baked_playing = rid
            if req:
                await self._notify_requester(req, "playing")

    @staticmethod
    def _request_item(req: dict, path, duration: float) -> dict:
        return {
            "type": "track", "source": "request", "section": None, "video_id": req["video_id"],
            "title": req["title"], "artist": req["artist"], "duration": round(float(duration), 2),
            "thumbnail": req.get("thumbnail") or "", "file": media.rel(path),
            "requester": req.get("requester_name") or "", "request_id": req["id"],
        }

    def _spawn_request_delivery(self, req: dict) -> None:
        task = asyncio.create_task(self._deliver_live_request(req), name=f"request-{req['id']}")
        self._request_tasks.add(task)
        task.add_done_callback(self._request_tasks.discard)

    async def _deliver_live_request(self, req: dict) -> None:
        """Download a request and put it in Liquidsoap's request queue (it plays after the current item)."""
        try:
            path, duration = await media.ensure_track(req["video_id"])
        except media.MediaError as exc:
            log.warning("Request %s (%s) could not be downloaded: %s", req["id"], req["video_id"], exc)
            rejected = await db.update_request(
                req["id"], status="rejected", note=f"Не удалось скачать трек: {exc}"[:300])
            await self._notify_requester(rejected or {**req, "status": "rejected"}, "rejected")
            await self.publish()
            return
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Request %s failed", req["id"])
            return
        try:
            current = await db.get_request(req["id"])
            if not current or current["status"] != "queued":  # rejected or removed while downloading
                return
            await db.update_request(req["id"], duration=round(float(duration), 2))
            await self.broadcast.enqueue_request(self._request_item(req, path, duration))
        except (LiquidsoapError, RuntimeError) as exc:
            # Stays "queued": it is put on air with the next show.
            log.warning("Request %s could not be put on air now: %s", req["id"], exc)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("Request %s failed", req["id"])

    async def _deliver_waiting_requests(self, timeline: dict | None) -> None:
        """Requests made since the show was built (so not in its timeline) go on air live."""
        if not self.broadcast.on_air:
            return
        baked = {str(it["request_id"]) for it in (timeline or {}).get("items", []) if it.get("request_id")}
        for req in await db.queued_requests(limit=20):
            if str(req["id"]) not in baked:
                self._spawn_request_delivery(req)

    async def submit_request(self, *, query: str = "", video_id: str = "", user: dict | None = None,
                             source: str = "site", is_admin: bool = False) -> dict:
        """Take a song request. Raises ValueError with a message fit to show to the listener."""
        def fail(ru: str, en: str) -> ValueError:
            return ValueError(en if is_admin else ru)

        settings = await db.get_settings()
        if not is_admin and not settings.get("requests_enabled", True):
            raise fail("Приём заявок сейчас закрыт.", "Requests are turned off in Settings.")
        user = user or {"id": "admin", "name": "Студия"}
        requester_id = f"tg:{user['id']}" if str(user["id"]).isdigit() else str(user["id"])

        if not is_admin:
            stats = await db.user_recent_request_stats(requester_id, REQUEST_WINDOW_HOURS)
            max_per_user = int(settings.get("requests_max_per_user") or 0)
            if max_per_user and stats["count"] >= max_per_user:
                raise fail(f"Лимит заявок: не больше {max_per_user} за {REQUEST_WINDOW_HOURS} ч. Попробуйте позже.", "")
            cooldown = int(settings.get("requests_cooldown_minutes") or 0)
            last_at = stats.get("last_at")
            if cooldown and last_at:
                if last_at.tzinfo is None:
                    last_at = last_at.replace(tzinfo=timezone.utc)
                wait = cooldown * 60 - (datetime.now(timezone.utc) - last_at).total_seconds()
                if wait > 0:
                    minutes = int(wait // 60) + 1
                    raise fail(f"Следующую заявку можно отправить через {minutes} мин.", "")

        query, video_id = (query or "").strip(), (video_id or "").strip()
        vid = video_id or youtube.parse_video_id(query)
        if vid:
            track = await youtube.fetch_video(vid)
        elif query:
            found = await youtube.search_songs(query, limit=1)
            track = found[0] if found else None
        else:
            raise fail("Напишите название трека или вставьте ссылку на YouTube.",
                       "Enter a song name or a YouTube link.")
        if not track:
            raise fail("Не удалось найти такой трек. Попробуйте другое название или ссылку.",
                       "No such video was found.")
        duration = float(track.get("duration") or 0)
        max_seconds = int(settings.get("requests_max_seconds") or 420)
        if duration <= 0:
            raise fail("Этот трек нельзя поставить в эфир (прямая трансляция?).", "The video has no duration.")
        if not is_admin and duration > max_seconds:
            raise fail(f"Трек слишком длинный: можно заказать не больше {max_seconds // 60} мин.", "")
        vid = track["video_id"]
        on_air = self.broadcast.current_item() if self.broadcast.on_air else None
        if await db.has_active_request_video(vid) or (on_air and on_air.get("video_id") == vid):
            raise fail("Этот трек уже заказан или звучит в эфире.", "That song is already requested or on air.")

        status = "queued" if is_admin or settings.get("requests_auto_approve", True) else "pending"
        req = await db.create_request(
            track, requester_id, str(user.get("name") or ""), source, status)
        if status == "queued" and self.broadcast.on_air:
            self._spawn_request_delivery(req)
        await self.publish()
        return req

    async def approve_request(self, req_id: int) -> dict:
        req = await db.get_request(req_id)
        if not req:
            raise LookupError("No such request")
        if req["status"] != "pending":
            raise ValueError(f"Only a pending request can be approved (this one is {req['status']}).")
        req = await db.update_request(req_id, status="queued") or req
        if self.broadcast.on_air:
            self._spawn_request_delivery(req)
        await self.publish()
        await self._notify_requester(req, "approved")
        return req

    async def reject_request(self, req_id: int, note: str = "") -> dict:
        req = await db.get_request(req_id)
        if not req:
            raise LookupError("No such request")
        if req["status"] not in ("pending", "queued"):
            raise ValueError(f"A {req['status']} request can't be rejected.")
        b = self.broadcast
        if any(str(r["request_id"]) == str(req_id) for r in b.queued_requests):
            raise ValueError("It is already in the on-air queue: skip it when it starts instead.")
        req = await db.update_request(req_id, status="rejected", note=note[:300]) or req
        await self.publish()
        await self._notify_requester(req, "rejected")
        return req

    async def tg_request(self, query: str, user: dict) -> str:
        """A song request sent to the bot (/request, or a plain message in a private chat)."""
        if not query.strip():
            return "Напишите название трека или ссылку YouTube, например:\n<code>/request Daft Punk - Instant Crush</code>"
        uid = int(user["id"])
        now = time.monotonic()
        times = self._tg_request_times[uid]
        while times and times[0] < now - 60:
            times.popleft()
        if len(times) >= TG_REQUEST_BURST:
            return "Слишком много сообщений. Попробуйте через минуту."
        times.append(now)
        try:
            req = await self.submit_request(query=query, user=auth.tg_user_from(user), source="telegram")
        except ValueError as exc:
            return f"⚠️ {telegram.esc(exc)}"
        if req["status"] == "pending":
            where = "Заявка ждёт одобрения администратора."
        elif self.broadcast.on_air:
            where = "Трек прозвучит в эфире сразу после текущего трека (если заявок несколько — по очереди)."
        else:
            where = "Эфир сейчас не идёт: трек прозвучит в ближайшем эфире."
        return (f"✅ Заявка принята!\n\n🎤 <b>{telegram.esc(req['artist'])}</b> — «{telegram.esc(req['title'])}»"
                f" · {telegram.mmss(req['duration'])}\n{where}")

    # ---------------------------------------------------------------- Telegram

    async def _station_name(self) -> str:
        return (await db.get_settings())["station_name"]

    async def _tg_playlist(self, day: str, when: datetime) -> dict | None:
        """Name, period and cover of the playlist a day plays, before the show is built."""
        library = await db.get_library()
        res = rotation.resolve((await db.get_days())[day], library, when.date())
        if not res:
            return None
        entry = next((e for e in library if e["period"] == res["period"] or e["url"] == res["url"]), None)
        return {"name": res["name"] or (entry or {}).get("name", ""), "period": res["period"],
                "thumbnail": (entry or {}).get("thumbnail", "")}

    async def _tg_next_start(self) -> datetime | None:
        nxt = await self.next_show_info()
        return datetime.fromisoformat(nxt["starts_at"]) if nxt else None

    async def _tg_announce(self, occ: Occurrence, show: dict | None, now: datetime) -> None:
        """Post the "coming up" message once the show is close enough."""
        cfg = await telegram.get_config()
        if not telegram.ready(cfg) or now >= occ.start:
            return
        if now < occ.start - timedelta(minutes=int(cfg.get("announce_minutes") or 60)):
            return
        if show and show["status"] not in ("planned", "preparing", "ready"):
            return
        if await self.telegram.has_post(occ.show_id):
            return
        days = await db.get_days()
        view = telegram.view_announce(await self._station_name(), occ.start, occ.duration_min,
                                      await self._tg_playlist(occ.day, occ.start),
                                      days[occ.day].get("extra_playlists") or None)
        self.telegram.update(occ.show_id, view)

    async def _tg_cancelled(self, occ: Occurrence) -> None:
        view = telegram.view_cancelled(await self._station_name(), occ.start, await self._tg_next_start())
        self.telegram.update(occ.show_id, view, only_if={"announce"})

    @staticmethod
    def _show_date(sid: str) -> date:
        try:
            return date.fromisoformat(sid[:10])
        except ValueError:
            return datetime.now(config.TZ).date()

    def tg_live_view(self, sid: str, timeline: dict, index: int, station: str, queue_size: int,
                     with_queue: bool = False) -> dict | None:
        """The on-air message for item ``index``: the song, or the intro while the show opens.

        ``with_queue``: the song plus the songs coming up (sent as the song nears its end).
        """
        items = timeline["items"]
        if not 0 <= index < len(items):
            return None
        item = items[index]
        day = self._show_date(sid)
        playlist = timeline.get("playlist")
        if item["type"] == "track":
            section = next((s for s in timeline.get("sections", []) if s["index"] == item.get("section")), None)
            up_next = [it for it in items[index + 1:] if it["type"] == "track"][:queue_size] if with_queue else None
            return telegram.view_song(station, day, playlist, item, section, up_next)
        if any(it["type"] == "track" for it in items[:index]):
            return None  # an announcement between songs: the last song's message stays
        up_next = [it for it in items[index + 1:] if it["type"] == "track"][:queue_size]
        return telegram.view_intro(station, day, playlist, up_next, timeline.get("mode") == "mixed",
                                   bool(timeline.get("favorites")), timeline.get("extra_playlists") or None)

    async def _tg_on_item(self, sid: str, item: dict) -> None:
        cfg = await telegram.get_config()
        tl = self.broadcast.timeline
        if not telegram.ready(cfg) or not tl:
            return
        index, station, size = self.broadcast.index, await self._station_name(), int(cfg.get("queue_size") or 5)
        if self._tg_timer:
            self._tg_timer.cancel()
            self._tg_timer = None
        if item is self.broadcast.active_request:  # a live listener request: not part of the timeline
            self.telegram.update(sid, telegram.view_song(station, self._show_date(sid), tl.get("playlist"), item, None))
            return
        view = self.tg_live_view(sid, tl, index, station, size)
        if view:
            self.telegram.update(sid, view)
        lead = int(cfg.get("queue_before_end") or 0)
        if lead and item.get("type") == "track":
            # Shortly before the song ends, add the songs coming up (half the song at most for short ones).
            ends = self.broadcast.item_started + float(item["duration"])
            delay = ends - min(float(lead), float(item["duration"]) / 2) - time.time()
            self._tg_timer = asyncio.create_task(self._tg_queue_later(sid, index, max(delay, 0.0), station, size))

    async def _tg_queue_later(self, sid: str, index: int, delay: float, station: str, size: int) -> None:
        await asyncio.sleep(delay)
        b = self.broadcast
        if not b.on_air or b.show_id != sid or b.index != index or not b.timeline:
            return  # skipped, stopped or already moved on
        view = self.tg_live_view(sid, b.timeline, index, station, size, with_queue=True)
        if view and view["state"] == "next":  # nothing after the last song: leave it as it is
            self.telegram.update(sid, view)

    async def _tg_ended(self, sid: str) -> None:
        row = await db.fetchone("SELECT count(*) AS n FROM plays WHERE show_id = %s", sid)
        view = telegram.view_ended(await self._station_name(), self._show_date(sid), int((row or {}).get("n") or 0),
                                   await self._tg_next_start())
        self.telegram.update(sid, view, only_if={"announce", "intro", "song", "next"})

    async def telegram_samples(self) -> list[dict]:
        """Every message state, filled with the next show and the newest built timeline."""
        cfg = await telegram.get_config()
        station = await self._station_name()
        days = await db.get_days()
        now = self.now()
        occ = next((o for o in occurrences(days, now) if o.start > now), None)
        start = occ.start if occ else now.replace(hour=20, minute=0, second=0, microsecond=0)
        duration = occ.duration_min if occ else 120
        playlist = await self._tg_playlist(occ.day, occ.start) if occ else None

        built = await db.fetchone(
            "SELECT id, timeline FROM shows WHERE timeline IS NOT NULL ORDER BY scheduled_start DESC LIMIT 1")
        if built:
            sid, tl = built["id"], built["timeline"]
        else:
            sid = f"{start:%Y-%m-%d}-sample"
            tl = {"playlist": playlist or {"name": "Лучшее за ноябрь–декабрь", "period": rotation.key_for(start.date())},
                  "mode": "mixed", "sections": [
                      {"index": 0, "kind": "playlist", "seeds": []},
                      {"index": 1, "kind": "related", "seeds": ["Artist One", "Artist Two"]}],
                  "items": [{"type": "announcement", "kind": "intro", "section": 0}] + [
                      {"type": "track", "section": 0, "source": "playlist", "title": f"Song {i}",
                       "artist": f"Artist {i}", "duration": 200 + i * 7, "thumbnail": ""} for i in range(1, 7)] + [
                      {"type": "track", "section": 1, "source": "related", "title": "Related song",
                       "artist": "Similar Artist", "duration": 231, "thumbnail": ""}]}
        items = tl["items"]
        q = int(cfg.get("queue_size") or 5)
        intro_i = next((i for i, it in enumerate(items) if it.get("kind") == "intro"), 0)
        tracks = [i for i, it in enumerate(items) if it["type"] == "track"]
        related = next((i for i in tracks if items[i].get("source") == "related"), None)
        occ_extras = (days[occ.day].get("extra_playlists") or []) if occ else []
        views = [telegram.view_announce(station, start, duration, playlist or tl.get("playlist"),
                                        occ_extras or tl.get("extra_playlists") or None)]
        for i in [intro_i] + tracks[:1] + ([related] if related is not None else []):
            v = self.tg_live_view(sid, tl, i, station, q)
            if v:
                views.append(v)
            if tracks and i == tracks[0] and cfg.get("queue_before_end"):
                ending = self.tg_live_view(sid, tl, i, station, q, with_queue=True)
                if ending and ending["state"] == "next":
                    views.append(ending)
        after = next_after(days, start + timedelta(minutes=duration))
        views.append(telegram.view_ended(station, self._show_date(sid), len(tracks), after.start if after else None))
        views.append(telegram.view_cancelled(station, start, after.start if after else None))
        return views

    async def cleanup(self) -> None:
        settings = await db.get_settings()
        keep: set[str] = set()
        for show in await db.shows_with_status("planned", "preparing", "ready", "live"):
            for it in (show.get("timeline") or {}).get("items", []):
                keep.add(it["file"])
        removed = await asyncio.to_thread(media.cleanup_cache, int(settings.get("cache_days") or 21), keep)
        if removed:
            log.info("Cache cleanup removed %d old files", removed)

    # ---------------------------------------------------------------- preparation

    def prepare(self, sid: str) -> None:
        if sid in self.prep_tasks and not self.prep_tasks[sid].done():
            return
        self.prep_tasks[sid] = asyncio.create_task(self._prepare(sid), name=f"prep-{sid}")

    def _progress_cb(self, sid: str):
        def cb(stage: str, done: int, total: int) -> None:
            self.progress[sid] = {"stage": stage, "done": done, "total": max(total, done, 1), "t": time.time()}
        return cb

    async def _prepare(self, sid: str) -> None:
        show = await db.get_show(sid)
        if not show:
            return
        await db.update_show(sid, status="preparing", error=None)
        self.progress[sid] = {"stage": "Starting", "done": 0, "total": 1, "t": time.time()}
        log.info("Preparing show %s", sid)
        try:
            days = await db.get_days()
            timeline = await build_show(show, days[show["day"]], await db.get_settings(), days,
                                        await db.get_library(), self._progress_cb(sid))
            await db.update_show(sid, status="ready", timeline=timeline)
            await self.publish()
        except asyncio.CancelledError:
            await db.update_show(sid, status="planned")
            raise
        except BuildError as exc:
            log.error("Show %s failed: %s", sid, exc)
            await db.update_show(sid, status="failed", error=str(exc))
            return
        except Exception as exc:
            log.exception("Show %s failed unexpectedly", sid)
            await db.update_show(sid, status="failed", error=f"{type(exc).__name__}: {exc}")
            return
        finally:
            self.progress.pop(sid, None)
            self.prep_tasks.pop(sid, None)

        if sid in self.go_live_after_prep:
            self.go_live_after_prep.discard(sid)
            if self.broadcast.on_air:
                log.warning("Show %s is ready but another show is on air", sid)
            else:
                await self._air((await db.get_show(sid)))  # type: ignore[arg-type]
        else:
            asyncio.create_task(self.sync())  # airs right away if its time has come

    # ---------------------------------------------------------------- manual controls

    async def prepare_next(self, day: str) -> str:
        days = await db.get_days()
        now = self.now()
        forced = {**days, day: {**days[day], "enabled": True}}
        occ = next(o for o in occurrences(forced, now) if o.day == day and o.end > now)
        show = await db.get_show(occ.show_id, with_timeline=False)
        if not show:
            await db.create_show(occ.show_id, occ.day, occ.start, occ.duration_min)
        elif show["status"] in ("live", "preparing"):
            return occ.show_id
        await db.update_show(occ.show_id, status="planned", duration_min=occ.duration_min, error=None)
        self.prepare(occ.show_id)
        return occ.show_id

    async def rebuild(self, sid: str) -> None:
        show = await db.get_show(sid, with_timeline=False)
        if not show or show["status"] in ("live", "preparing", DELETED):
            return
        await db.update_show(sid, status="planned", error=None)
        self.prepare(sid)

    async def go_live_now(self, day: str, duration_min: int) -> str:
        if self.broadcast.on_air:
            raise RuntimeError("A show is already on air. Stop it first.")
        now = self.now()
        sid = f"{make_show_id(day, now)}-live-{now:%H%M%S}"
        await db.create_show(sid, day, now, duration_min, manual=True)
        self.go_live_after_prep.add(sid)
        self.prepare(sid)
        return sid

    @property
    def busy(self) -> bool:
        """A show is on air, or the one from before a restart is on its way back."""
        return self.broadcast.on_air or self.resuming is not None

    async def _existing_show(self, sid: str, with_timeline: bool = True) -> dict:
        show = await db.get_show(sid, with_timeline)
        if not show or show["status"] == DELETED:
            raise ShowError("That show no longer exists.", 404)
        return show

    async def _air_by_hand(self, show: dict, offset: float) -> None:
        """Air a show on an admin's request. If it fails, the show stays as it was and can be tried again."""
        if self.broadcast.on_air:
            raise ShowError("A show is already on air. Stop it first.")
        if self.resuming:
            raise ShowError("The show from before the restart is coming back on air. Try again in a minute.")
        t = 0.0
        for it in show["timeline"]["items"]:
            t += float(it["duration"])
            if t > offset and not (config.DATA_DIR / it["file"]).exists():
                raise ShowError("Some of this show's audio has been cleaned up, so it can't go on air again.")
        if not await self._air({**show, "started_at": None}, offset):
            raise ShowError("The stream player isn't answering, so the show is not on air. Try again in a minute.", 503)

    async def air_prepared(self, sid: str) -> None:
        """Put a prepared or past show on air from its start."""
        async with self._show_control:
            show = await self._existing_show(sid)
            if not show["timeline"] or show["status"] not in AIRABLE:
                raise ShowError("That show can't go on air: it is not prepared or is already live.")
            await self._air_by_hand(show, 0.0)

    async def resume(self, sid: str) -> None:
        """Put a stopped show back on air from where it was stopped."""
        async with self._show_control:
            show = await self._existing_show(sid)
            offset = resume_point(show)
            if offset is None:
                raise ShowError("That show can't be continued.")
            await self._air_by_hand(show, offset)

    async def end(self, sid: str) -> None:
        """Finish a live or stopped show for good: it can no longer be continued."""
        async with self._show_control:
            show = await self._existing_show(sid, with_timeline=False)
            if show["status"] not in ("live", "stopped"):
                raise ShowError("Only a live or stopped show can be ended.")
            if self.broadcast.on_air and self.broadcast.show_id == sid:
                await self.broadcast.stop()
            await db.update_show(sid, status="done")

    async def delete(self, sid: str) -> None:
        """Remove a show, stopping its preparation or broadcast first. Deleting a missing show is fine."""
        async with self._show_control:
            self.go_live_after_prep.discard(sid)
            task = self.prep_tasks.get(sid)
            if task:
                task.cancel()
                # Wait for it: a cancelled preparation still writes its status on the way out.
                await asyncio.gather(task, return_exceptions=True)
            if self.broadcast.on_air and self.broadcast.show_id == sid:
                await self.broadcast.stop()
            now = self.now()
            if any(o.show_id == sid and o.start <= now < o.end for o in occurrences(await db.get_days(), now)):
                # Its slot is running: without a row, sync() would build the show again and air it.
                await db.update_show(sid, status=DELETED)
            else:
                await db.delete_show(sid)

    # ---------------------------------------------------------------- likes

    def likeable(self, video_id: str) -> dict | None:
        """The on-air show's song ``video_id`` if it is playing or already played; listeners like what they heard."""
        b = self.broadcast
        if not b.on_air or not b.timeline:
            return None
        for it in (b.active_request, *b.played_requests):  # listener requests aired in this show
            if it and it.get("video_id") == video_id:
                return it
        return next((it for it in b.timeline["items"][:b.index + 1]
                     if it["type"] == "track" and it.get("video_id") == video_id), None)

    async def liked(self, video_id: str, actor_tg_id: int | None = None, is_liked: bool | None = None) -> None:
        """A song's likes changed: new counts on the radio page and on the Telegram button."""
        await self.publish()
        if actor_tg_id is not None and is_liked is not None:
            await self.hub.send_to_user(actor_tg_id, {"type": "my_like", "video_id": video_id, "liked": is_liked})
        if self.broadcast.on_air and self.broadcast.show_id:
            self.telegram.refresh_likes(self.broadcast.show_id, video_id)

    async def tg_like(self, video_id: str, user: dict) -> str:
        """The like button under a Telegram song message: likes, or takes the like back on a second press."""
        uid = int(user["id"])
        listener = f"tg:{uid}"
        if await db.fetchone("SELECT 1 FROM likes WHERE video_id = %s AND listener = %s", video_id, listener):
            await db.unlike(video_id, listener)
            is_liked = False
            text = "Отметка «нравится» убрана"
        else:
            item = self.likeable(video_id)
            if not item:
                return "Этот трек уже не в эфире"
            await db.like(item, listener, "", self.broadcast.show_id or "", 0)
            is_liked = True
            text = f"❤️ Вам нравится «{item['title'][:80]}». Самые любимые треки звучат в конце эфира"
        await self.liked(video_id, actor_tg_id=uid, is_liked=is_liked)
        return text

    async def tg_start(self, payload: str, user: dict) -> str:
        """Private /start command in Telegram: confirms website sign-in or greets the listener."""
        name = telegram.esc(await self._station_name())
        if payload.startswith("login_"):
            nonce = payload[6:]
            if auth.confirm_tg_challenge(nonce, user):
                return f"✅ Вы вошли на <b>{name}</b>!\n\nВернитесь на страницу радио — можно ставить лайки."
            return "⏳ Ссылка для входа устарела или уже использована. Попробуйте войти снова на сайте."
        cfg = await telegram.get_config()
        url = str(cfg.get("site_url") or "").strip()
        link = f'\n\n🎧 <a href="{html.escape(url, quote=True)}">Открыть радио</a>' if url else ""
        return (f"👋 Привет! Это бот <b>{name}</b>.\n\n"
                f"Чтобы отмечать любимые треки, войдите через Telegram на сайте или нажимайте ❤️ в чате эфира.\n\n"
                f"🎤 Хотите услышать свою песню в эфире? Напишите <code>/request название или ссылка</code> "
                f"— или просто отправьте название трека сообщением.{link}")

    # ---------------------------------------------------------------- public info

    async def resolve_playlist(self, day: str, when: datetime | None = None) -> dict | None:
        return rotation.resolve((await db.get_days())[day], await db.get_library(), (when or self.now()).date())

    async def schedule_list(self) -> list[dict]:
        days = await db.get_days()
        library = await db.get_library()
        now = self.now()
        upcoming = {o.day: o for o in reversed(occurrences(days, now)) if o.end > now}
        out = []
        for name in DAY_NAMES:
            cfg = days[name]
            occ = upcoming.get(name)
            res = rotation.resolve(cfg, library, (occ.start if occ else now).date())
            out.append({
                "day": name,
                "enabled": cfg["enabled"],
                "start_time": cfg["start_time"],
                "duration_min": cfg["duration_min"],
                "playlist_name": res["name"] if res else "",
                "period": res["period"] if res else None,
                "period_label": res["period_label"] if res else "",
                "note": res["note"] if res else None,
                "next_start": occ.start.isoformat() if (occ and cfg["enabled"]) else None,
                "extra_playlists": [
                    {"name": ep.get("name") or "Плейлист", "share_pct": int(ep.get("share_pct") or 0)}
                    for ep in (cfg.get("extra_playlists") or [])
                ],
            })
        return out

    async def next_show_info(self) -> dict | None:
        days = await db.get_days()
        now = self.now()
        occ = current_or_next(days, now)
        if self.broadcast.on_air or (occ and occ.start <= now):
            occ = next((o for o in occurrences(days, now) if o.start > now), None)
        if not occ:
            return None
        res = await self.resolve_playlist(occ.day, occ.start)
        return {
            "day": occ.day,
            "starts_at": occ.start.isoformat(),
            "duration_min": occ.duration_min,
            "playlist_name": res["name"] if res else None,
            "period": res["period"] if res else None,
            "period_label": res["period_label"] if res else None,
            "extra_playlists": [
                {"name": ep.get("name") or "Плейлист", "share_pct": int(ep.get("share_pct") or 0)}
                for ep in (days[occ.day].get("extra_playlists") or [])
            ],
        }

    async def now_payload(self) -> dict:
        settings = await db.get_settings()
        b = self.broadcast
        payload: dict = {
            "type": "now",
            "station": {"name": settings["station_name"], "tagline": settings["tagline"]},
            "server_time": time.time(),
            "on_air": b.on_air,
            "resuming": bool(self.resuming) and not b.on_air,
            "listeners": b.listeners,
            "next_show": await self.next_show_info(),
            "schedule": await self.schedule_list(),
            "timezone": config.TZ_NAME,
            "requests_enabled": bool(settings.get("requests_enabled", True)),
            "requests": [public_request(r) for r in
                         await db.list_requests(statuses=("pending", "queued", "playing"), limit=20)],
        }
        if b.on_air and b.timeline:
            tl = b.timeline
            items = tl["items"]
            idx = b.index

            def public(it: dict) -> dict:
                keys = ("type", "kind", "title", "artist", "duration", "thumbnail", "source", "section", "start", "text",
                        "video_id", "rank", "playlist_name", "requester", "request_id")
                return {k: it.get(k) for k in keys}

            payload["show"] = {
                "id": b.show_id, "day": tl["day"], "playlist": tl["playlist"],
                "extra_playlists": tl.get("extra_playlists") or [], "mode": tl["mode"],
                "started_at": b.show_started, "total": tl["total"], "sections": tl["sections"],
            }
            current = b.current_item() or items[idx]
            payload["now"] = {**public(current), "index": idx, "started_at": b.item_started}
            payload["up_next"] = ([public(r) for r in b.queued_requests]
                                  + [public(it) for it in items[idx + 1:] if it["type"] == "track"])[:6]
            # Songs that aired before: show tracks and requests in the order they played. A request
            # remembers the show item it followed; the show item on air before it counts as played.
            played_to = idx + 1 if b.active_request is not None else max(idx, 0)
            aired = [((i, 0), public(it)) for i, it in enumerate(items[:played_to]) if it["type"] == "track"]
            aired += [((int(r.get("after_index", idx)), 1), public(r))
                      for r in b.played_requests if r is not b.active_request]
            aired.sort(key=lambda p: p[0], reverse=True)
            payload["recent"] = [it for _, it in aired][:5]
            shown = [it["video_id"] for it in [payload["now"], *payload["up_next"], *payload["recent"]] if it.get("video_id")]
            payload["likes"] = await db.like_counts(shown)
        return payload

    async def publish(self) -> None:
        if self.hub.clients:
            await self.hub.send_all(await self.now_payload())
