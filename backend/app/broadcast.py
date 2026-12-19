"""Broadcast state: what's on air right now, driven by Liquidsoap's track-change callbacks."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Awaitable, Callable

from fastapi import WebSocket

from . import config
from .liquidsoap import Liquidsoap, LiquidsoapError
from .net import client

log = logging.getLogger("radio.broadcast")


class Hub:
    """Connected WebSocket clients (public page and control panel)."""

    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()
        self.users: dict[WebSocket, int] = {}

    def add(self, ws: WebSocket, tg_id: int | None = None) -> None:
        self.clients.add(ws)
        if tg_id is not None:
            self.users[ws] = tg_id

    def discard(self, ws: WebSocket) -> None:
        self.clients.discard(ws)
        self.users.pop(ws, None)

    async def send_all(self, payload: dict) -> None:
        dead = []
        for ws in list(self.clients):
            try:
                await asyncio.wait_for(ws.send_json(payload), 5)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.discard(ws)

    async def send_to_user(self, tg_id: int, payload: dict) -> None:
        """Push a personal update (e.g. a like toggled in Telegram) to this user's open tabs."""
        dead = []
        for ws, uid in list(self.users.items()):
            if uid != tg_id:
                continue
            try:
                await asyncio.wait_for(ws.send_json(payload), 5)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.discard(ws)


class Broadcaster:
    def __init__(self, ls: Liquidsoap) -> None:
        self.ls = ls
        self.on_air = False
        self.show_id: str | None = None
        self.timeline: dict | None = None
        self.index = -1
        self.item_started = 0.0  # wall clock, seconds
        self.show_started = 0.0
        self.listeners = 0
        self.peak_listeners = 0
        self._ended_at_index: int | None = None
        self._lost_checks = 0  # watchdog: consecutive checks that found Liquidsoap's queue empty
        self._last_queue_check = 0.0
        # set by Station
        self.on_item: Callable[[str, dict], Awaitable[None]] | None = None
        self.on_end: Callable[[str, bool], Awaitable[None]] | None = None
        self.notify: Callable[[], Awaitable[None]] | None = None
        # Listener song requests: downloaded items pushed to Liquidsoap's "requests" queue play
        # before the next show item. They are not part of the show's timeline.
        self.queued_requests: list[dict] = []  # waiting in Liquidsoap's queue, in order
        self.active_request: dict | None = None  # on air right now
        self.played_requests: list[dict] = []  # played during this show (oldest first)
        self.on_request_started: Callable[[int, str], Awaitable[None]] | None = None
        self.on_request_ended: Callable[[int], Awaitable[None]] | None = None

    def _reset_requests(self) -> None:
        self.queued_requests = []
        self.active_request = None
        self.played_requests = []

    # ---------------------------------------------------------------- queries

    def current_item(self) -> dict | None:
        if not self.on_air:
            return None
        if self.active_request is not None:
            return self.active_request
        if not self.timeline:
            return None
        items = self.timeline["items"]
        return items[self.index] if 0 <= self.index < len(items) else None

    @property
    def stream_title(self) -> str:
        item = self.current_item()
        if not item:
            return ""
        return f"{item['artist']} - {item['title']}" if item["type"] == "track" else item["title"]

    # ---------------------------------------------------------------- control

    async def start(self, show_id: str, timeline: dict, offset: float = 0.0) -> None:
        items = timeline["items"]
        start_i, seek, t = len(items), 0.0, 0.0
        for i, it in enumerate(items):
            if offset < t + float(it["duration"]):
                start_i, seek = i, max(0.0, offset - t)
                break
            t += float(it["duration"])
        if start_i >= len(items):
            raise LiquidsoapError("That offset is past the end of the show")

        uris = []
        for i in range(start_i, len(items)):
            it = items[i]
            nxt = items[i + 1] if i + 1 < len(items) else None
            is_ann = it["type"] == "announcement"
            is_jingle = it.get("kind") == "jingle"
            # Announcements and jingles already have shaped fade-ins/outs; tailor crossfade overlap
            # so songs never bleed over the host's first or last words.
            cross_dur = None
            if is_jingle:
                cross_dur = "1.1"
            elif is_ann:
                cross_dur = "1.8"
            elif nxt and nxt["type"] == "announcement":
                cross_dur = "0.9" if nxt.get("kind") == "jingle" else "1.8"
            uris.append(self.ls.request_uri(
                str(config.DATA_DIR / it["file"]),
                {
                    "wr_show": show_id,
                    "wr_index": i,
                    "title": it["title"],
                    "artist": it["artist"],
                    "liq_cue_in": f"{seek:.2f}" if (i == start_i and seek > 1) else None,
                    "liq_fade_in": "0.0" if is_ann else None,
                    "liq_fade_out": "0.0" if is_ann else None,
                    "liq_cross_duration": cross_dur,
                },
            ))
        await self.ls.flush_and_skip()
        await self.ls.push_many(uris)
        now = time.time()
        self.show_id, self.timeline, self.on_air = show_id, timeline, True
        self.index, self.item_started = start_i, now - seek
        self.show_started = now - offset
        self.peak_listeners = self.listeners
        self._ended_at_index = None
        self._lost_checks = 0
        self._reset_requests()
        log.info("ON AIR: %s (%d items queued, starting at item %d, %.0fs in)", show_id, len(uris), start_i + 1, offset)
        await self._notify()

    async def adopt(self, show_id: str, timeline: dict, show_started: float, index: int) -> None:
        """Take over a show Liquidsoap is still playing (the API restarted, Liquidsoap didn't)."""
        items = timeline["items"]
        self.show_id, self.timeline, self.on_air = show_id, timeline, True
        self.index = max(0, min(index, len(items) - 1))
        self.show_started = show_started
        self.item_started = show_started + float(items[self.index].get("start") or 0.0)
        self.peak_listeners = self.listeners
        self._ended_at_index = None
        self._lost_checks = 0
        log.info("ON AIR (picked up after a restart): %s, item %d", show_id, self.index + 1)
        await self._notify()

    async def enqueue_request(self, item: dict) -> None:
        """Queue a downloaded listener request: it plays right after the item on air."""
        if not (self.on_air and self.show_id):
            raise RuntimeError("No show is on air")
        uri = self.ls.request_uri(
            str(config.DATA_DIR / item["file"]),
            {"wr_show": self.show_id, "wr_request": str(item["request_id"]),
             "title": item["title"], "artist": item["artist"]},
        )
        await self.ls.push_request(uri)
        self.queued_requests.append(item)
        log.info("Request queued: %s - %s", item["artist"], item["title"])
        await self._notify()

    async def skip(self) -> None:
        if self.active_request is not None:
            await self.ls.skip_request()
        else:
            await self.ls.skip()

    async def stop(self) -> None:
        if not self.on_air:
            return
        try:
            await self.ls.flush_and_skip()
        except LiquidsoapError as exc:
            log.warning("Stop: %s", exc)
        await self._finish(completed=False)

    async def _finish(self, completed: bool) -> None:
        if not self.on_air:
            return
        sid = self.show_id
        ended = self.active_request
        self.on_air = False
        self.index = -1
        self._reset_requests()
        if ended is not None and self.on_request_ended:
            try:
                await self.on_request_ended(int(ended["request_id"]))
            except Exception:
                log.exception("on_request_ended failed")
        log.info("OFF AIR: %s (%s)", sid, "finished" if completed else "stopped")
        if self.on_end and sid:
            await self.on_end(sid, completed)
        await self._notify()

    async def _notify(self) -> None:
        if self.notify:
            try:
                await self.notify()
            except Exception:
                log.exception("notify failed")

    # ---------------------------------------------------------------- callbacks & watchdog

    async def track_started(self, show_id: str, index: int, cue_in: float, request_id: str = "") -> None:
        """Called (via HTTP) by Liquidsoap when it starts playing one of our items or a listener request."""
        if not self.on_air or not self.timeline or not (request_id or show_id == self.show_id):
            return
        # Whatever starts now ends the request that was on air (unless it is that very request).
        prev = self.active_request
        if prev is not None and str(prev["request_id"]) != str(request_id):
            self.active_request = None
            if self.on_request_ended:
                await self.on_request_ended(int(prev["request_id"]))
        if request_id:
            item = next((r for r in self.queued_requests if str(r["request_id"]) == str(request_id)), None)
            if item is None:
                log.warning("Unknown request %s started on air; ignoring it", request_id)
                return
            self.queued_requests.remove(item)
            self.active_request = item
            item["after_index"] = self.index  # the show item it followed (for the "recent" list)
            self.item_started = time.time() - cue_in
            # The request pushes the rest of the show back by its length.
            self.show_started += float(item.get("duration") or 0)
            self.played_requests.append(item)
            log.info("Now playing request %s: %s - %s", request_id, item["artist"], item["title"])
            if self.on_request_started and self.show_id:
                await self.on_request_started(int(request_id), self.show_id)
            if self.on_item and self.show_id:
                await self.on_item(self.show_id, item)
            await self._notify()
            return
        items = self.timeline["items"]
        if not 0 <= index < len(items):
            return
        self.index = index
        self.item_started = time.time() - cue_in
        item = items[index]
        # Re-anchor the show clock on the item that really started, so a skip (or any drift)
        # moves the show's end time and section times instead of leaving them stale.
        anchored = self.item_started - float(item.get("start") or 0.0)
        if abs(anchored - self.show_started) > 2:
            log.info("Show clock moved by %+.0f s (skip or drift)", self.show_started - anchored)
        self.show_started = anchored
        log.info("Now playing %d/%d: %s", index + 1, len(items), self.stream_title)
        if self.on_item:
            await self.on_item(show_id, item)
        await self._notify()

    async def watchdog(self) -> None:
        """Ends the show when the last item has finished (Liquidsoap then stops the stream)."""
        if not self.on_air or not self.timeline:
            return
        items = self.timeline["items"]
        item = self.current_item()
        if item is None:
            return
        now = time.time()
        item_end = self.item_started + float(item["duration"])
        if self.index == len(items) - 1 and now > item_end + 2:
            # A request queued behind the last item starts right after it: give it a moment.
            if self.queued_requests and now < item_end + 20:
                return
            await self._finish(completed=True)
            return
        expected_end = self.show_started + float(self.timeline["total"])
        if self.index < len(items) - 1 and now < expected_end - 20 and now - self._last_queue_check > 15:
            self._last_queue_check = now
            await self._recover_if_lost(now)
            return
        # Safety net: queue empty long after the expected end (e.g. missed callbacks).
        if now > expected_end + 120:
            try:
                if not await self.ls.queue():
                    await self._finish(completed=True)
            except LiquidsoapError:
                pass

    async def _recover_if_lost(self, now: float) -> None:
        """Liquidsoap restarted mid-show (its queue is gone): put the show back where it should be."""
        try:
            lost = not await self.ls.queue() and not await self.ls.playing()
        except LiquidsoapError:
            return  # unreachable, probably restarting: check again shortly
        self._lost_checks = self._lost_checks + 1 if lost else 0
        if self._lost_checks < 2 or not self.on_air or not self.timeline or not self.show_id:
            return
        offset = now - self.show_started
        log.warning("Liquidsoap lost the show (restarted?); putting it back on air %.0fs in", offset)
        try:
            await self.start(self.show_id, self.timeline, offset)
        except LiquidsoapError as exc:
            log.warning("Could not put the show back yet: %s", exc)

    async def poll_listeners(self) -> None:
        count = 0
        try:
            r = await client().get(f"{config.ICECAST_URL}/status-json.xsl", timeout=5)
            sources = r.json().get("icestats", {}).get("source") or []
            if isinstance(sources, dict):
                sources = [sources]
            for src in sources:
                if str(src.get("listenurl", "")).endswith("/" + config.ICECAST_MOUNT):
                    count = int(src.get("listeners") or 0)
        except Exception:
            return
        if count != self.listeners:
            self.listeners = count
            self.peak_listeners = max(self.peak_listeners, count)
            await self._notify()
