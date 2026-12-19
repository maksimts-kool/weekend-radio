"""Listener song requests: link parsing, live queue, validation rules, API, Telegram bot and off-air builds."""

import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

from app import auth, config, db, showbuilder, telegram, youtube
from app.broadcast import Broadcaster
from app.liquidsoap import Liquidsoap
from app.station import Station, public_request

# ====================================================================== helpers


def track(i, **kw):
    return {"type": "track", "section": 0, "source": "playlist", "video_id": f"vid_{i:02d}aaaa"[:11],
            "title": f"Song {i}", "artist": f"Artist {i}", "duration": 200.0, "thumbnail": f"https://img/{i}.jpg",
            "file": f"cache/audio/{i}.v2.opus", **kw}


def timeline(n=3):
    items = [{**track(i), "start": i * 200.0} for i in range(n)]
    return {"items": items, "total": 200.0 * n, "day": "friday", "playlist": {"name": "PL"}, "sections": [],
            "mode": "playlist_only"}


def request_item(rid=7, **kw):
    return {"type": "track", "source": "request", "section": None, "video_id": "reqvideo001", "title": "Instant Crush",
            "artist": "Daft Punk", "duration": 337.0, "thumbnail": "https://img/r.jpg",
            "file": "cache/audio/reqvideo001.v2.opus", "requester": "Maksim", "request_id": rid, **kw}


class FakeLS:
    """Records what the broadcaster asks Liquidsoap to do."""

    request_uri = staticmethod(Liquidsoap.request_uri)

    def __init__(self):
        self.show_uris, self.request_uris, self.calls = [], [], []

    async def flush_and_skip(self):
        self.calls.append("flush")

    async def push_many(self, uris):
        self.show_uris += uris

    async def push_request(self, uri):
        self.request_uris.append(uri)
        return "7"

    async def skip(self):
        self.calls.append("skip")

    async def skip_request(self):
        self.calls.append("skip_request")


# ====================================================================== 1. link parsing


@pytest.mark.parametrize("value", [
    "https://music.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://music.youtube.com/watch?v=dQw4w9WgXcQ&list=RDAMVMdQw4w9WgXcQ&si=abc",
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=42s",
    "http://youtube.com/watch?feature=share&v=dQw4w9WgXcQ",
    "https://m.youtube.com/watch?v=dQw4w9WgXcQ",
    "youtube.com/watch?v=dQw4w9WgXcQ",
    "https://youtu.be/dQw4w9WgXcQ?si=xyz",
    "https://www.youtube.com/shorts/dQw4w9WgXcQ",
    "https://www.youtube.com/embed/dQw4w9WgXcQ",
    "  https://youtu.be/dQw4w9WgXcQ  ",
])
def test_parse_video_id_accepts_youtube_links(value):
    assert youtube.parse_video_id(value) == "dQw4w9WgXcQ"


@pytest.mark.parametrize("value", [
    "", "Daft Punk - Instant Crush", "dQw4w9WgXcQ", "https://example.com/watch?v=dQw4w9WgXcQ",
    "https://www.youtube.com/playlist?list=PLQ7MgQYf2vq0", "https://www.youtube.com/watch?v=short",
    "https://youtu.be/", "https://notyoutube.com/watch?v=dQw4w9WgXcQ", "ftp://youtu.be/dQw4w9WgXcQ",
    "watch youtu.be/dQw4w9WgXcQ",
])
def test_parse_video_id_rejects_everything_else(value):
    assert youtube.parse_video_id(value) is None


def test_search_songs_drops_livestreams_and_limits(monkeypatch):
    monkeypatch.setattr(youtube.config, "YOUTUBE_API_KEY", "")
    seen = []

    def fake_flat(url):
        seen.append(url)
        return {"entries": [
            {"id": "live0000001", "title": "Radio 24/7", "duration": None, "is_live": True},
            {"id": "zero0000001", "title": "No length", "duration": 0},
            {"id": "ok000000001", "title": "Daft Punk - Instant Crush", "channel": "Daft Punk", "duration": 337},
            {"id": "ok000000002", "title": "Other Song", "channel": "Someone", "duration": 200},
            {"id": "ok000000003", "title": "Third Song", "channel": "Someone", "duration": 180},
        ]}

    monkeypatch.setattr(youtube, "_ytdlp_flat", fake_flat)
    found = asyncio.run(youtube.search_songs("daft punk", limit=2))
    assert seen == ["ytsearch2:daft punk"]
    assert [t["video_id"] for t in found] == ["ok000000001", "ok000000002"]
    assert found[0]["source"] == "request" and found[0]["duration"] == 337.0
    assert set(found[0]) == {"video_id", "title", "artist", "duration", "thumbnail", "source"}


def test_fetch_video_uses_ytdlp_without_api_key(monkeypatch):
    monkeypatch.setattr(youtube.config, "YOUTUBE_API_KEY", "")
    monkeypatch.setattr(youtube, "_ytdlp_flat", lambda url: {
        "id": "dQw4w9WgXcQ", "title": "Rick Astley - Never Gonna Give You Up", "channel": "Rick Astley", "duration": 213})
    t = asyncio.run(youtube.fetch_video("dQw4w9WgXcQ"))
    assert t["video_id"] == "dQw4w9WgXcQ" and t["source"] == "request" and t["duration"] == 213.0
    assert asyncio.run(youtube.fetch_video("not an id")) is None


# ====================================================================== 2. live request flow


def test_live_request_flow_enqueue_start_skip_and_end(monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", config.DATA_DIR)

    async def run():
        ls = FakeLS()
        b = Broadcaster(ls)
        started, ended, items, notified = [], [], [], []

        async def on_started(rid, sid):
            started.append((rid, sid))

        async def on_ended(rid):
            ended.append(rid)

        async def on_item(sid, item):
            items.append(item)

        async def notify():
            notified.append(1)

        b.on_request_started, b.on_request_ended, b.on_item, b.notify = on_started, on_ended, on_item, notify

        # Requests need a show on air.
        with pytest.raises(RuntimeError):
            await b.enqueue_request(request_item())

        tl = timeline()
        await b.start("show-1", tl)
        await b.track_started("show-1", 0, 0.0)
        assert b.index == 0 and b.current_item() is tl["items"][0]

        # 1. Pushed into Liquidsoap's "requests" queue, not the show queue.
        item = request_item()
        await b.enqueue_request(item)
        assert b.queued_requests == [item] and len(ls.request_uris) == 1 and len(ls.show_uris) == 3
        uri = ls.request_uris[0]
        assert 'wr_show="show-1"' in uri and 'wr_request="7"' in uri and 'artist="Daft Punk"' in uri
        assert uri.endswith(str(config.DATA_DIR / item["file"]))
        assert "wr_index" not in uri

        # 2. Liquidsoap starts it: it becomes the current item and pushes the show clock back.
        show_started = b.show_started
        await b.track_started("show-1", -1, 0.0, request_id="7")
        assert b.active_request is item and b.current_item() is item and b.queued_requests == []
        assert b.show_started == pytest.approx(show_started + 337.0)
        assert b.played_requests == [item] and b.index == 0  # the show position is untouched
        assert started == [(7, "show-1")] and items[-1] is item
        assert b.stream_title == "Daft Punk - Instant Crush"

        # 3. Skipping while a request is on air skips the request, not the show.
        await b.skip()
        assert ls.calls[-1] == "skip_request"

        # 4. The next show item ends the request and goes on as before.
        await b.track_started("show-1", 1, 0.0)
        assert ended == [7] and b.active_request is None and b.index == 1
        assert b.current_item() is tl["items"][1] and b.played_requests == [item]
        await b.skip()
        assert ls.calls[-1] == "skip"
        assert notified

        # An unknown request id (not queued here) is ignored and ends nothing.
        await b.track_started("show-1", -1, 0.0, request_id="999")
        assert b.active_request is None and b.index == 1

        # 5. Requests reset when the show goes off air; an active one counts as played.
        await b.enqueue_request(request_item(8))
        await b.track_started("show-1", -1, 0.0, request_id="8")
        await b.stop()
        assert ended == [7, 8] and b.queued_requests == [] and b.active_request is None and b.played_requests == []
        assert ls.calls.count("flush") == 2  # start() and stop()

    asyncio.run(run())


def test_show_waits_briefly_for_a_request_queued_behind_the_last_item():
    async def run():
        b = Broadcaster(FakeLS())
        tl = timeline(2)
        await b.start("s", tl)
        await b.track_started("s", 1, 0.0)
        await b.enqueue_request(request_item())
        b.item_started -= 205  # the last item ended 5 s ago
        await b.watchdog()
        assert b.on_air  # the request is about to start
        b.item_started -= 30
        await b.watchdog()
        assert not b.on_air  # it never did: the show ends

    asyncio.run(run())


# ====================================================================== 3. Station.submit_request


class RequestDB:
    """In-memory stand-in for the song_requests table."""

    def __init__(self):
        self.rows, self.settings = [], dict(db.DEFAULT_SETTINGS)
        self.stats = {"count": 0, "last_at": None}
        self.active_videos = set()

    def install(self, monkeypatch):
        async def get_settings():
            return self.settings

        async def stats(requester_id, window_hours=6):
            return self.stats

        async def active(video_id):
            return video_id in self.active_videos

        async def create(track, requester_id, requester_name, source, status, show_id="", note=""):
            row = {"id": len(self.rows) + 1, "video_id": track["video_id"], "title": track["title"],
                   "artist": track["artist"], "thumbnail": track.get("thumbnail", ""),
                   "duration": track["duration"], "requester_id": requester_id, "requester_name": requester_name,
                   "source": source, "status": status, "show_id": show_id, "note": note,
                   "created_at": "2026-12-19T20:00:00+02:00", "played_at": None}
            self.rows.append(row)
            return row

        async def get(req_id):
            return next((dict(r) for r in self.rows if r["id"] == req_id), None)

        async def update(req_id, **fields):
            row = next((r for r in self.rows if r["id"] == req_id), None)
            if row:
                row.update(fields)
            return dict(row) if row else None

        async def listing(statuses=None, limit=100):
            return [r for r in self.rows if not statuses or r["status"] in statuses][:limit]

        async def queued(limit=20):
            return [r for r in self.rows if r["status"] == "queued"][:limit]

        for name, fn in (("get_settings", get_settings), ("user_recent_request_stats", stats),
                         ("has_active_request_video", active), ("create_request", create), ("get_request", get),
                         ("update_request", update), ("list_requests", listing), ("queued_requests", queued)):
            monkeypatch.setattr(db, name, fn)


def make_track(vid="abcdefghij1", duration=215.0, **kw):
    return {"video_id": vid, "title": "Instant Crush", "artist": "Daft Punk", "duration": duration,
            "thumbnail": "https://img/t.jpg", "source": "request", **kw}


@pytest.fixture
def rdb(monkeypatch):
    fake = RequestDB()
    fake.install(monkeypatch)
    calls = {"fetch": [], "search": []}

    async def fetch_video(vid):
        calls["fetch"].append(vid)
        return make_track(vid)

    async def search_songs(query, limit=5):
        calls["search"].append((query, limit))
        return [make_track("searched0001")]

    monkeypatch.setattr(youtube, "fetch_video", fetch_video)
    monkeypatch.setattr(youtube, "search_songs", search_songs)
    fake.calls = calls
    return fake


USER = {"id": 4242, "name": "Maksim", "username": "maksim"}


def submit(station, **kw):
    async def run():
        kw.setdefault("user", USER)
        try:
            return await station.submit_request(**kw)
        finally:
            await asyncio.sleep(0)
            for t in list(station._request_tasks):
                await t

    return asyncio.run(run())


def test_submit_resolves_search_link_and_video_id(rdb):
    st = Station()
    r = submit(st, query="daft punk instant crush")
    assert rdb.calls["search"] == [("daft punk instant crush", 1)] and r["video_id"] == "searched0001"
    assert r["status"] == "queued" and r["source"] == "site" and r["requester_id"] == "tg:4242"
    assert r["requester_name"] == "Maksim"
    submit(st, query="https://youtu.be/dQw4w9WgXcQ?si=x")
    submit(st, video_id="abcdefghij1", source="telegram")
    assert rdb.calls["fetch"] == ["dQw4w9WgXcQ", "abcdefghij1"]
    assert [x["source"] for x in rdb.rows] == ["site", "site", "telegram"]
    with pytest.raises(ValueError):
        submit(st)  # nothing to look for


def test_submit_rejections_in_russian_and_english(rdb, monkeypatch):
    st = Station()
    rdb.settings["requests_enabled"] = False
    with pytest.raises(ValueError, match="закрыт"):
        submit(st, query="x")
    assert submit(st, query="x", is_admin=True, user=None)["status"] == "queued"  # admin ignores the switch
    rdb.settings["requests_enabled"] = True

    async def long_track(vid):
        return make_track(vid, duration=900)

    monkeypatch.setattr(youtube, "fetch_video", long_track)
    with pytest.raises(ValueError, match="слишком длинный"):
        submit(st, video_id="abcdefghij1")
    assert submit(st, video_id="abcdefghij1", is_admin=True)["duration"] == 900  # admin bypasses the length limit

    async def live(vid):
        return make_track(vid, duration=0)

    monkeypatch.setattr(youtube, "fetch_video", live)
    with pytest.raises(ValueError):
        submit(st, video_id="abcdefghij2")
    with pytest.raises(ValueError, match="no duration"):
        submit(st, video_id="abcdefghij2", is_admin=True)

    async def nothing(vid):
        return None

    monkeypatch.setattr(youtube, "fetch_video", nothing)
    with pytest.raises(ValueError, match="Не удалось найти"):
        submit(st, video_id="abcdefghij3")
    with pytest.raises(ValueError, match="No such video"):
        submit(st, video_id="abcdefghij3", is_admin=True)


def test_submit_duplicates_and_limits(rdb):
    st = Station()
    rdb.active_videos.add("searched0001")
    with pytest.raises(ValueError, match="уже заказан"):
        submit(st, query="x")
    with pytest.raises(ValueError, match="already requested"):
        submit(st, query="x", is_admin=True)
    rdb.active_videos.clear()

    # Playing on air right now counts as a duplicate too.
    st.broadcast.on_air, st.broadcast.show_id, st.broadcast.timeline = True, "s", timeline()
    st.broadcast.index = 0
    st.broadcast.timeline["items"][0]["video_id"] = "searched0001"
    with pytest.raises(ValueError, match="уже"):
        submit(st, query="x")
    st.broadcast.on_air = False

    # Per-listener cap (default 2).
    rdb.stats = {"count": 2, "last_at": None}
    with pytest.raises(ValueError, match="Лимит заявок"):
        submit(st, query="x")
    assert submit(st, query="x", is_admin=True)["status"] == "queued"
    rdb.stats = {"count": 1, "last_at": None}
    assert submit(st, query="x")["status"] == "queued"

    # Cooldown (default 10 min), also with a timezone-naive timestamp.
    rdb.stats = {"count": 1, "last_at": datetime.now(timezone.utc) - timedelta(minutes=3)}
    with pytest.raises(ValueError, match=r"через [78] мин"):
        submit(st, query="x")
    rdb.stats = {"count": 1, "last_at": datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=3)}
    with pytest.raises(ValueError, match="Следующую заявку"):
        submit(st, query="x")
    assert submit(st, query="x", is_admin=True)["status"] == "queued"
    rdb.stats = {"count": 1, "last_at": datetime.now(timezone.utc) - timedelta(minutes=11)}
    assert submit(st, query="x")["status"] == "queued"
    rdb.settings["requests_cooldown_minutes"] = 0
    rdb.stats = {"count": 1, "last_at": datetime.now(timezone.utc)}
    assert submit(st, query="x")["status"] == "queued"


def test_auto_approve_pending_and_delivery_to_the_air(rdb, monkeypatch):
    st = Station()
    delivered = []

    async def fake_deliver(req):
        delivered.append(req["id"])

    monkeypatch.setattr(st, "_deliver_live_request", fake_deliver)

    # Off air: queued, nothing to deliver now (it plays in the next show).
    assert submit(st, query="a")["status"] == "queued" and delivered == []

    st.broadcast.on_air, st.broadcast.show_id = True, "s"
    assert submit(st, query="b")["id"] in delivered

    # Needs approval: waits as "pending" and is not delivered.
    rdb.settings["requests_auto_approve"] = False
    pending = submit(st, query="c")
    assert pending["status"] == "pending" and pending["id"] not in delivered
    assert submit(st, query="d", is_admin=True)["status"] == "queued"  # admin requests skip the approval

    async def approve():
        out = await st.approve_request(pending["id"])
        await asyncio.sleep(0)
        for t in list(st._request_tasks):
            await t
        return out

    assert asyncio.run(approve())["status"] == "queued" and pending["id"] in delivered
    with pytest.raises(ValueError):
        asyncio.run(st.approve_request(pending["id"]))  # no longer pending
    with pytest.raises(LookupError):
        asyncio.run(st.approve_request(999))

    other = submit(st, query="e")
    assert other["status"] == "pending"
    assert asyncio.run(st.reject_request(other["id"], "no thanks"))["status"] == "rejected"
    assert rdb.rows[-1]["note"] == "no thanks"
    with pytest.raises(ValueError):
        asyncio.run(st.reject_request(other["id"]))


def test_deliver_live_request_downloads_then_queues_or_rejects(rdb, monkeypatch, tmp_path):
    from app import media

    st = Station()
    st.broadcast.ls = FakeLS()
    st.broadcast.on_air, st.broadcast.show_id = True, "s"
    row = asyncio.run(db.create_request(make_track("dlvideo0001"), "tg:1", "Ann", "site", "queued"))

    async def ok(vid):
        return config.AUDIO_DIR / f"{vid}.v2.opus", 211.3

    monkeypatch.setattr(media, "ensure_track", ok)
    asyncio.run(st._deliver_live_request(row))
    (queued,) = st.broadcast.queued_requests
    assert queued["request_id"] == row["id"] and queued["requester"] == "Ann" and queued["duration"] == 211.3
    assert queued["file"].endswith("dlvideo0001.v2.opus") and queued["source"] == "request"
    assert rdb.rows[0]["duration"] == 211.3

    # Rejected by an admin while it downloaded: not queued.
    st.broadcast.queued_requests.clear()
    rdb.rows[0]["status"] = "rejected"
    asyncio.run(st._deliver_live_request(row))
    assert st.broadcast.queued_requests == []

    # Download fails: the request is rejected with a note.
    rdb.rows[0]["status"] = "queued"

    async def broken(vid):
        raise media.MediaError("boom")

    monkeypatch.setattr(media, "ensure_track", broken)
    asyncio.run(st._deliver_live_request(row))
    assert rdb.rows[0]["status"] == "rejected" and "boom" in rdb.rows[0]["note"]


def test_station_hooks_and_baked_requests_follow_the_database(rdb):
    st = Station()
    asyncio.run(db.create_request(make_track("v1000000001"), "tg:1", "Ann", "site", "queued"))
    asyncio.run(db.create_request(make_track("v1000000002"), "tg:2", "Bob", "site", "queued"))

    async def run():
        await st.broadcast.on_request_started(1, "show-1")
        assert (rdb.rows[0]["status"], rdb.rows[0]["show_id"]) == ("playing", "show-1")
        await st.broadcast.on_request_ended(1)
        assert rdb.rows[0]["status"] == "played" and rdb.rows[0]["played_at"] == "now"

        # A request built into the show: playing while its item is on air, played once the next starts.
        baked = {"type": "track", "source": "request", "request_id": 2, "video_id": "v1000000002"}
        await st._track_baked_request("show-1", baked)
        assert rdb.rows[1]["status"] == "playing" and st._baked_playing == 2
        await st._track_baked_request("show-1", {"type": "track", "video_id": "other"})
        assert rdb.rows[1]["status"] == "played" and st._baked_playing is None

    asyncio.run(run())


def test_waiting_requests_not_in_the_timeline_go_on_air(rdb, monkeypatch):
    st = Station()
    delivered = []

    async def fake_deliver(req):
        delivered.append(req["id"])

    monkeypatch.setattr(st, "_deliver_live_request", fake_deliver)
    for vid in ("w1000000001", "w1000000002"):
        asyncio.run(db.create_request(make_track(vid), "tg:1", "Ann", "site", "queued"))
    tl = {"items": [{"type": "track", "request_id": 1}]}  # request 1 is already part of the show

    async def run():
        await st._deliver_waiting_requests(tl)  # not on air: nothing happens
        st.broadcast.on_air, st.broadcast.show_id = True, "s"
        await st._deliver_waiting_requests(tl)
        await asyncio.sleep(0)
        for t in list(st._request_tasks):
            await t

    asyncio.run(run())
    assert delivered == [2]


def test_likeable_includes_requests_and_now_payload_lists_them(rdb, monkeypatch):
    st = Station()
    b = st.broadcast
    tl = timeline(5)
    b.on_air, b.show_id, b.timeline, b.index = True, "show-1", tl, 2
    played, active, queued = request_item(1, video_id="played00001", after_index=1), request_item(2, video_id="active00001"), \
        request_item(3, video_id="queued00001", title="Queued Song")
    b.played_requests, b.active_request, b.queued_requests = [played, active], active, [queued]
    b.item_started = 1000.0
    assert st.likeable("active00001") is active and st.likeable("played00001") is played
    assert st.likeable(tl["items"][2]["video_id"]) is tl["items"][2] and st.likeable("nope") is None

    async def fake_none():
        return None

    async def fake_schedule():
        return []

    async def fake_likes(vids):
        return {}

    monkeypatch.setattr(st, "next_show_info", fake_none)
    monkeypatch.setattr(st, "schedule_list", fake_schedule)
    monkeypatch.setattr(db, "like_counts", fake_likes)
    rdb.rows.append({"id": 3, "video_id": "queued00001", "title": "Queued Song", "artist": "A", "thumbnail": "",
                     "duration": 100, "requester_id": "tg:99", "requester_name": "Bob", "source": "site",
                     "status": "queued", "show_id": "", "note": "", "created_at": "x", "played_at": None})
    payload = asyncio.run(st.now_payload())

    assert payload["requests_enabled"] is True
    assert [r["id"] for r in payload["requests"]] == [3]
    assert "requester_id" not in payload["requests"][0] and set(payload["requests"][0]) == set(public_request({}))
    assert payload["now"]["video_id"] == "active00001" and payload["now"]["requester"] == "Maksim"
    assert payload["now"]["index"] == 2
    # The queued request comes before the rest of the show.
    assert [t["video_id"] for t in payload["up_next"]][:3] == ["queued00001", tl["items"][3]["video_id"],
                                                                tl["items"][4]["video_id"]]
    # Recent: the show item the active request followed, then the earlier request and show items, newest first.
    recent = [t["video_id"] for t in payload["recent"]]
    assert recent == [tl["items"][2]["video_id"], "played00001", tl["items"][1]["video_id"], tl["items"][0]["video_id"]]
    assert "active00001" not in recent


# ====================================================================== 4. HTTP API


def _client(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key")
    from fastapi.testclient import TestClient

    from app import main

    async def noop(*a, **k):
        return None

    monkeypatch.setattr(main.station, "publish", noop)
    return main, TestClient(main.app)


def _sign_in(client, monkeypatch, tg_id=4242):
    monkeypatch.setitem(telegram._poll, "ok", True)
    monkeypatch.setitem(telegram._poll, "bot_username", "sba_radio_bot")
    auth.reset_tg_challenges()
    nonce = client.post("/api/auth/telegram/start").json()["url"].split("start=login_", 1)[1]
    assert auth.confirm_tg_challenge(nonce, {"id": tg_id, "first_name": "Maksim"})
    assert client.get("/api/auth/telegram/status").json()["status"] == "ok"


def test_public_request_api_needs_telegram_login(monkeypatch, tmp_path):
    main, client = _client(monkeypatch, tmp_path)
    submitted, searches = [], []

    async def get_settings():
        return {**db.DEFAULT_SETTINGS, "requests_max_per_user": 3}

    async def list_requests(statuses=None, limit=100):
        return [{**make_track("pub00000001"), "id": 5, "requester_id": "tg:1", "requester_name": "Ann",
                 "source": "site", "status": "queued", "created_at": "x", "note": "secret"}]

    async def search_songs(q, limit=5):
        searches.append((q, limit))
        return [make_track("found000001")]

    async def fetch_video(vid):
        return make_track(vid) if vid == "dQw4w9WgXcQ" else None

    async def submit_request(**kw):
        if kw.get("query") == "too long":
            raise ValueError("Трек слишком длинный")
        submitted.append(kw)
        return {"id": 9, "status": "queued", **kw}

    monkeypatch.setattr(main.db, "get_settings", get_settings)
    monkeypatch.setattr(main.db, "list_requests", list_requests)
    monkeypatch.setattr(main.youtube, "search_songs", search_songs)
    monkeypatch.setattr(main.youtube, "fetch_video", fetch_video)
    monkeypatch.setattr(main.station, "submit_request", submit_request)
    main._request_searches.clear()
    main._request_posts.clear()

    # The public list works for everyone and leaks no listener ids.
    pub = client.get("/api/requests")
    assert pub.status_code == 200
    data = pub.json()
    assert data["enabled"] is True and data["auto_approve"] is True and data["max_per_user"] == 3
    assert data["max_seconds"] == 420 and data["requests"][0]["id"] == 5
    assert "requester_id" not in data["requests"][0] and "note" not in data["requests"][0]

    # Signed out: 401 on search and submit.
    assert client.get("/api/requests/search", params={"q": "daft"}).status_code == 401
    assert client.post("/api/requests", json={"query": "daft"}).status_code == 401

    _sign_in(client, monkeypatch)
    r = client.get("/api/requests/search", params={"q": "daft punk"})
    assert r.status_code == 200 and r.json()["results"][0]["video_id"] == "found000001"
    assert searches == [("daft punk", 5)]
    # A link is looked up directly; an unknown video gives no results; an empty query is fine.
    assert client.get("/api/requests/search", params={"q": "https://youtu.be/dQw4w9WgXcQ"}).json()["results"][0][
        "video_id"] == "dQw4w9WgXcQ"
    assert client.get("/api/requests/search", params={"q": "https://youtu.be/zzzzzzzzzzz"}).json() == {"results": []}
    assert client.get("/api/requests/search", params={"q": "  "}).json() == {"results": []}
    assert searches == [("daft punk", 5)]

    # Submitting: by chosen video or by text; the listener comes from the session.
    ok = client.post("/api/requests", json={"video_id": "found000001"})
    assert ok.status_code == 200 and ok.json()["request"]["id"] == 9
    assert submitted[-1]["video_id"] == "found000001" and submitted[-1]["source"] == "site"
    assert submitted[-1]["user"]["id"] == 4242
    assert client.post("/api/requests", json={"query": "daft punk"}).status_code == 200
    assert client.post("/api/requests", json={}).status_code == 400
    assert client.post("/api/requests", json={"video_id": "bad id!"}).status_code == 400
    lost = client.post("/api/requests", json={"query": "too long"})
    assert lost.status_code == 409 and lost.json() == {"error": "Трек слишком длинный"}

    # Rate limit: 10 submissions a minute per listener (4 counted above including the failed ones).
    codes = [client.post("/api/requests", json={"query": "again"}).status_code for _ in range(8)]
    assert codes[:5] == [200] * 5 and codes[-1] == 429
    for _ in range(20):
        r = client.get("/api/requests/search", params={"q": "spam"})
    assert r.status_code == 429

    assert client.post("/api/auth/logout").status_code == 200
    assert client.post("/api/requests", json={"query": "x"}).status_code == 401
    telegram._poll.update(ok=False, bot_username="", token="", error="")


def test_admin_request_endpoints(monkeypatch, tmp_path):
    main, client = _client(monkeypatch, tmp_path)
    log = []

    async def approve(req_id):
        if req_id == 404:
            raise LookupError("No such request")
        if req_id == 409:
            raise ValueError("Only a pending request can be approved")
        log.append(("approve", req_id))
        return {"id": req_id, "status": "queued"}

    async def reject(req_id, note=""):
        log.append(("reject", req_id, note))
        return {"id": req_id, "status": "rejected"}

    async def submit_request(**kw):
        if not (kw.get("query") or kw.get("video_id")):
            raise ValueError("Enter a song name or a YouTube link.")
        log.append(("add", kw))
        return {"id": 11, "status": "queued"}

    async def delete(req_id):
        log.append(("delete", req_id))

    monkeypatch.setattr(main.station, "approve_request", approve)
    monkeypatch.setattr(main.station, "reject_request", reject)
    monkeypatch.setattr(main.station, "submit_request", submit_request)
    monkeypatch.setattr(main.db, "delete_request", delete)

    # Everything under /api/admin/requests needs the admin login.
    monkeypatch.setattr(main.auth, "is_admin", lambda s, h: False)
    assert client.post("/api/admin/requests", json={"query": "x"}).status_code == 401
    assert client.post("/api/admin/requests/1/approve").status_code == 401
    assert client.post("/api/admin/requests/1/reject").status_code == 401
    assert client.delete("/api/admin/requests/1").status_code == 401
    assert log == []

    monkeypatch.setattr(main.auth, "is_admin", lambda s, h: True)
    assert client.post("/api/admin/requests", json={"query": "daft punk"}).json() == {
        "request": {"id": 11, "status": "queued"}}
    assert log[-1][1]["is_admin"] is True and log[-1][1]["query"] == "daft punk"
    assert client.post("/api/admin/requests", json={}).status_code == 400

    assert client.post("/api/admin/requests/3/approve").json()["request"]["status"] == "queued"
    assert client.post("/api/admin/requests/404/approve").status_code == 404
    assert client.post("/api/admin/requests/409/approve").status_code == 409
    assert client.post("/api/admin/requests/4/reject").json()["request"]["status"] == "rejected"
    assert client.post("/api/admin/requests/5/reject", json={"note": "off topic"}).status_code == 200
    assert client.delete("/api/admin/requests/6").json() == {"ok": True}
    assert [e for e in log if e[0] != "add"] == [("approve", 3), ("reject", 4, ""), ("reject", 5, "off topic"),
                                                 ("delete", 6)]


def test_request_settings_are_validated_and_saved(monkeypatch, tmp_path):
    main, client = _client(monkeypatch, tmp_path)
    saved = []

    async def save_settings(patch):
        saved.append(patch)
        return patch

    monkeypatch.setattr(main.db, "save_settings", save_settings)
    monkeypatch.setattr(main.auth, "is_admin", lambda s, h: True)
    ok = client.put("/api/admin/settings", json={
        "requests_enabled": False, "requests_auto_approve": False, "requests_max_per_user": 5,
        "requests_max_seconds": 600, "requests_cooldown_minutes": 0})
    assert ok.status_code == 200 and saved[-1] == {
        "requests_enabled": False, "requests_auto_approve": False, "requests_max_per_user": 5,
        "requests_max_seconds": 600, "requests_cooldown_minutes": 0}
    for bad in ({"requests_max_per_user": 0}, {"requests_max_per_user": 21}, {"requests_max_seconds": 59},
                {"requests_max_seconds": 1801}, {"requests_cooldown_minutes": 1441},
                {"requests_cooldown_minutes": -1}, {"requests_max_seconds": "abc"}):
        assert client.put("/api/admin/settings", json=bad).status_code == 400, bad
    assert db.DEFAULT_SETTINGS["requests_max_seconds"] == 420 and db.DEFAULT_SETTINGS["requests_cooldown_minutes"] == 10
    assert "{first_artist}" in db.DEFAULT_TEMPLATES["requests"]


def test_liquidsoap_callback_passes_request_id(monkeypatch, tmp_path):
    main, client = _client(monkeypatch, tmp_path)
    monkeypatch.setattr(main.config, "INTERNAL_TOKEN", "")
    calls = []

    async def track_started(show, index, cue, request_id=""):
        calls.append((show, index, cue, request_id))

    monkeypatch.setattr(main.station.broadcast, "track_started", track_started)
    assert client.post("/api/internal/track", json={"show": "s", "index": "3", "cue_in": "1.5",
                                                    "request_id": ""}).status_code == 200
    # Liquidsoap sends empty strings for the metadata a request doesn't have.
    assert client.post("/api/internal/track", json={"show": "s", "index": "", "cue_in": "",
                                                    "request_id": "7"}).status_code == 200
    assert client.post("/api/internal/track", json={"show": "s", "index": 0}).status_code == 200
    assert calls == [("s", 3, 1.5, ""), ("s", -1, 0.0, "7"), ("s", 0, 0.0, "")]


# ====================================================================== 5. Telegram bot


def test_song_view_credits_the_listener_who_asked():
    day = date(2026, 12, 4)
    v = telegram.view_song("SBA", day, None, request_item(requester="Max <b>"), None)
    assert "🎤 <i>По заявке слушателя · Max &lt;b&gt;</i>" in v["caption"]
    assert "По заявке слушателя</i>" in telegram.view_song("SBA", day, None, request_item(requester=""), None)["caption"]
    queue = telegram.view_song("SBA", day, None, track(1), None, up_next=[request_item()])
    assert "1. Daft Punk — Instant Crush 🎤" in queue["caption"]


def _poll(monkeypatch, updates, cfg_extra=None):
    cfg = {**telegram.DEFAULT_CONFIG, "enabled": True, "token": "1:" + "c" * 30, "chat_id": "-100500",
           **(cfg_extra or {})}
    calls, requests = [], []
    batches = [updates]

    async def fake_call(token, method, data=None, files=None):
        calls.append((method, data))
        if method == "getUpdates":
            if not batches:
                raise asyncio.CancelledError
            return batches.pop(0)
        if method == "getMe":
            return {"id": 1, "username": "sba_radio_bot"}
        return True

    async def fake_config():
        return cfg

    async def on_like(video_id, user):
        return ""

    async def on_request(query, user):
        requests.append((query, user["id"]))
        return f"✅ {query or 'help'}"

    monkeypatch.setattr(telegram, "call", fake_call)
    monkeypatch.setattr(telegram, "get_config", fake_config)
    telegram._poll.update(ok=False, bot_username="", token="", error="")
    try:
        asyncio.run(telegram.poll_updates(on_like, None, on_request))
    except asyncio.CancelledError:
        pass
    replies = [d for m, d in calls if m == "sendMessage"]
    return requests, replies, calls


def msg(uid, text, chat_id=-100500, chat_type="supergroup", mid=1, **kw):
    return {"update_id": mid, "message": {"message_id": mid, "chat": {"id": chat_id, "type": chat_type, "title": "Fans"},
                                          "from": {"id": uid, "first_name": "Ann"}, "text": text, **kw}}


def test_telegram_requests_in_group_and_private_chat(monkeypatch):
    updates = [
        msg(1, "/request Daft Punk - Instant Crush", mid=1),  # configured group
        msg(2, "/req@sba_radio_bot Muse", mid=2),  # explicit @bot
        msg(3, "/ЗАКАЗ Земфира", mid=3),  # Cyrillic, any case
        msg(4, "/request@sba_radio_bot", mid=4),  # bare command: usage help
        msg(5, "/request@another_bot Muse", mid=5),  # for a different bot
        msg(6, "/request ignored", chat_id=-777, mid=6),  # another group, not addressed to us
        msg(7, "/request@sba_radio_bot Elsewhere", chat_id=-777, mid=7),  # another group, addressed to us
        msg(8, "just chatting", mid=8),  # plain text in a group is never a request
        msg(9, "/requested", mid=9),  # not the command
        msg(10, "Placebo - Running Up That Hill", chat_id=10, chat_type="private", mid=10),  # DM plain text
        msg(11, "https://youtu.be/dQw4w9WgXcQ", chat_id=11, chat_type="private", mid=11),  # DM link
        msg(12, "/request", chat_id=12, chat_type="private", mid=12),  # DM bare command
        msg(13, "/help", chat_id=13, chat_type="private", mid=13),  # another command: ignored
        msg(14, "/request Topic song", mid=14, message_thread_id=55, is_topic_message=True),
        {"update_id": 15, "message": {"message_id": 15, "chat": {"id": -100500, "type": "supergroup"},
                                      "from": {"id": 99, "is_bot": True}, "text": "/request bot spam"}},
    ]
    requests, replies, calls = _poll(monkeypatch, updates)
    assert requests == [
        ("Daft Punk - Instant Crush", 1), ("Muse", 2), ("Земфира", 3), ("", 4), ("Elsewhere", 7),
        ("Placebo - Running Up That Hill", 10), ("https://youtu.be/dQw4w9WgXcQ", 11), ("", 12), ("Topic song", 14),
    ]
    assert len(replies) == len(requests)
    first = replies[0]
    assert first == {"chat_id": -100500, "text": "✅ Daft Punk - Instant Crush", "parse_mode": "HTML",
                     "disable_web_page_preview": True, "reply_to_message_id": 1}
    assert "message_thread_id" not in first
    assert replies[3]["text"] == "✅ help" and replies[3]["reply_to_message_id"] == 4
    assert replies[5]["chat_id"] == 10 and replies[5]["reply_to_message_id"] == 10  # private chat
    assert replies[-1]["message_thread_id"] == 55 and replies[-1]["reply_to_message_id"] == 14
    # Group messages still feed the chat picker.
    assert [c["id"] for c in asyncio.run(telegram.recent_chats("1:" + "c" * 30))] == ["-100500", "-777"]
    telegram._poll.update(ok=False, bot_username="", token="", error="")


def test_group_commands_need_a_configured_group_or_the_bot_name(monkeypatch):
    updates = [msg(1, "/request Muse", mid=1)]
    requests, replies, _ = _poll(monkeypatch, updates, {"chat_id": ""})
    assert requests == [] and replies == []  # no group configured: only @bot addressed commands work
    requests, _, _ = _poll(monkeypatch, [msg(1, "/request@Sba_Radio_Bot Muse", mid=1)], {"chat_id": ""})
    assert requests == [("Muse", 1)]
    telegram._poll.update(ok=False, bot_username="", token="", error="")


def test_tg_request_replies_with_html_confirmation_and_help(rdb, monkeypatch):
    st = Station()

    async def run(query, user=None):
        out = await st.tg_request(query, user or {"id": 4242, "first_name": "Maksim", "username": "maksim"})
        await asyncio.sleep(0)
        for t in list(st._request_tasks):
            await t
        return out

    assert asyncio.run(run("  ")) == (
        "Напишите название трека или ссылку YouTube, например:\n<code>/request Daft Punk - Instant Crush</code>")
    ok = asyncio.run(run("daft punk"))
    assert "✅" in ok and "<b>Daft Punk</b> — «Instant Crush» · 3:35" in ok and "ближайшем эфире" in ok
    assert rdb.rows[0]["source"] == "telegram" and rdb.rows[0]["requester_name"] == "Maksim"
    st.broadcast.on_air, st.broadcast.show_id = True, "s"

    async def noop(req):
        return None

    monkeypatch.setattr(st, "_deliver_live_request", noop)
    rdb.settings["requests_auto_approve"] = False
    assert "ждёт одобрения" in asyncio.run(run("again", {"id": 7, "first_name": "Bob"}))
    rdb.settings["requests_auto_approve"] = True
    assert "сразу после текущего" in asyncio.run(run("third", {"id": 8, "first_name": "Eve"}))
    rdb.stats = {"count": 2, "last_at": None}
    assert asyncio.run(run("fourth", {"id": 9, "first_name": "Zed"})).startswith("⚠️ Лимит заявок")
    # HTML in a validation message can't break the reply.
    rdb.settings["requests_enabled"] = False
    assert asyncio.run(run("x", {"id": 10, "first_name": "Y"})) == "⚠️ Приём заявок сейчас закрыт."
    # A flood of messages from one person is cut off before it reaches YouTube.
    rdb.settings["requests_enabled"] = True
    rdb.stats = {"count": 0, "last_at": None}
    replies = [asyncio.run(run("spam", {"id": 11, "first_name": "S"})) for _ in range(8)]
    assert replies[-1] == "Слишком много сообщений. Попробуйте через минуту."


# ====================================================================== 6. off-air requests in a built show


def _build(monkeypatch, queued, settings_patch=None):
    tracks = [{"video_id": f"main_{i:02d}", "title": f"Song {i}", "artist": f"Artist {i}", "duration": 200.0,
               "thumbnail": "", "source": "playlist"} for i in range(40)]
    pl = {"id": "PLmain0000001", "name": "Main", "author": "T", "thumbnail": "", "tracks": tracks, "skipped": 0,
          "duration": 200.0 * 40}

    async def fetch_playlist(url_or_id):
        return pl

    async def noop(*a, **k):
        return None

    async def last_played(ids):
        return {}

    async def recently(days, before=None):
        return set()

    async def queued_requests(limit=20):
        return queued

    async def ensure_track(video_id):
        if video_id == "broken00001":
            from app.media import MediaError

            raise MediaError("download failed")
        return config.AUDIO_DIR / f"{video_id}.v2.opus", 211.0

    async def render_announcement(text, settings):
        return config.TTS_DIR / "ann.opus", 10.0

    monkeypatch.setattr(showbuilder.youtube, "fetch_playlist", fetch_playlist)
    for name in ("update_show", "refresh_fixed_playlist_name", "refresh_extra_playlist_metadata"):
        monkeypatch.setattr(showbuilder.db, name, noop)
    monkeypatch.setattr(showbuilder.db, "last_played", last_played)
    monkeypatch.setattr(showbuilder.db, "recently_played_ids", recently)
    monkeypatch.setattr(showbuilder.db, "queued_requests", queued_requests)
    monkeypatch.setattr(showbuilder, "ensure_track", ensure_track)
    monkeypatch.setattr(showbuilder.tts, "render_announcement", render_announcement)
    monkeypatch.setattr(showbuilder.tts, "custom_jingles", lambda: [])
    show = {"id": "2026-12-11-friday", "day": "friday", "scheduled_start": "2026-12-11T20:00:00+02:00",
            "duration_min": 120}
    day_cfg = {**db.DEFAULT_DAY, "source": "fixed", "sections": 3, "favorites_min": 0,
               "playlist_url": f"https://music.youtube.com/playlist?list={pl['id']}"}
    settings = {**db.DEFAULT_SETTINGS, "jingle_every": 0, "related_listenbrainz": False, "related_deezer": False,
                "related_youtube_mix": "off", **(settings_patch or {})}
    return asyncio.run(showbuilder.build_show(show, day_cfg, settings, {**db.DEFAULT_DAYS, "friday": day_cfg}, [],
                                              lambda *a: None))


def req_row(i, video_id, **kw):
    return {"id": i, "video_id": video_id, "title": f"Req {i}", "artist": f"Req Artist {i}", "duration": 200.0,
            "thumbnail": "", "requester_id": f"tg:{i}", "requester_name": f"Listener {i}", "status": "queued", **kw}


def test_build_show_adds_queued_requests_as_a_section_before_the_outro(monkeypatch):
    queued = [req_row(1, "req00000001"), req_row(2, "main_03"),  # 2 is also in the playlist
              req_row(3, "broken00001"), req_row(4, "req00000001")]  # 3 can't be downloaded, 4 repeats 1
    tl = _build(monkeypatch, queued)

    kinds = [s["kind"] for s in tl["sections"]]
    assert kinds[-1] == "requests" and kinds.count("requests") == 1
    section = tl["sections"][-1]
    assert section["title"] == "Заявки слушателей" and section["tracks"] == 2

    items = tl["items"]
    reqs = [it for it in items if it["type"] == "track" and it["source"] == "request"]
    assert [(r["video_id"], r["request_id"], r["requester"]) for r in reqs] == [
        ("req00000001", 1, "Listener 1"), ("main_03", 2, "Listener 2")]
    # Right before the outro, introduced by the "requests" announcement.
    assert items[-1]["kind"] == "outro"
    first = items.index(reqs[0])
    assert items[first - 1]["kind"] == "requests" and items[first - 1]["title"] == "Заявки слушателей"
    assert "Req Artist 1" in items[first - 1]["text"] and "заявок" in items[first - 1]["text"].lower()
    assert items[first - 1]["section"] == section["index"]
    # A requested playlist song is not played twice, and the show still fits its length.
    ids = [it["video_id"] for it in items if it["type"] == "track"]
    assert len(ids) == len(set(ids)) and ids.count("main_03") == 1
    assert 6600 <= tl["total"] <= 7800


def test_build_show_requests_are_capped_and_can_be_turned_off(monkeypatch):
    many = [req_row(i, f"req{i:08d}", duration=600.0) for i in range(1, 15)]  # 14 x 10 min
    tl = _build(monkeypatch, many)
    got = [it for it in tl["items"] if it["type"] == "track" and it["source"] == "request"]
    assert 1 <= len(got) <= 3  # at most 30% of 120 min
    assert sum(float(it["duration"]) for it in got) <= 0.3 * 7200 + 211

    off = _build(monkeypatch, many, {"requests_enabled": False})
    assert all(it.get("source") != "request" for it in off["items"]) and "requests" not in [
        s["kind"] for s in off["sections"]]
    none = _build(monkeypatch, [])
    assert "requests" not in [s["kind"] for s in none["sections"]]


# ====================================================================== 7. feedback to the requester


def _feedback(monkeypatch, st, *, dm_fails=False, token="1:" + "d" * 30):
    """Capture WebSocket pushes and Telegram DMs sent by the station."""
    pushes, dms = [], []

    async def send_to_user(tg_id, payload):
        pushes.append((tg_id, payload))

    async def get_config():
        return {**telegram.DEFAULT_CONFIG, "token": token}

    async def call(tok, method, data=None, files=None):
        if dm_fails:
            raise telegram.TelegramError("Forbidden: bot was blocked by the user", 403)
        dms.append((method, data))
        return True

    monkeypatch.setattr(st.hub, "send_to_user", send_to_user)
    monkeypatch.setattr(telegram, "get_config", get_config)
    monkeypatch.setattr(telegram, "call", call)
    return pushes, dms


def _pending(rdb, st):
    rdb.settings["requests_auto_approve"] = False
    return submit(st, query="daft punk")


def test_approve_notifies_the_requester_on_the_site_and_in_telegram(rdb, monkeypatch):
    st = Station()
    pushes, dms = _feedback(monkeypatch, st)
    req = _pending(rdb, st)
    assert pushes == [] and dms == []  # nothing is sent when the request is only made

    async def approve():
        out = await st.approve_request(req["id"])
        await asyncio.sleep(0)
        for t in list(st._request_tasks):
            await t
        return out

    asyncio.run(approve())
    (tg_id, payload), = pushes
    assert tg_id == 4242 and payload["type"] == "request_update" and payload["event"] == "approved"
    assert payload["request"]["id"] == req["id"] and payload["request"]["status"] == "queued"
    assert set(payload["request"]) == set(public_request({})) | {"note", "played_at"}
    assert "requester_id" not in payload["request"]
    (method, data), = dms
    assert method == "sendMessage" and data["chat_id"] == 4242 and data["parse_mode"] == "HTML"
    assert data["text"] == ("✅ Ваша заявка одобрена!\n\n🎵 <b>Daft Punk</b> — «Instant Crush»\n"
                            "Прозвучит в ближайшем эфире.")

    # On air, the message says it plays after the current track.
    pushes.clear(), dms.clear()
    st.broadcast.on_air, st.broadcast.show_id = True, "s"

    async def noop(r):
        return None

    monkeypatch.setattr(st, "_deliver_live_request", noop)
    rdb.rows[0]["status"] = "pending"
    asyncio.run(st.approve_request(req["id"]))
    assert dms[0][1]["text"].endswith("Прозвучит в эфире после текущего трека.")


def test_reject_notifies_with_the_reason(rdb, monkeypatch):
    st = Station()
    pushes, dms = _feedback(monkeypatch, st)
    req = _pending(rdb, st)
    asyncio.run(st.reject_request(req["id"], note="Не подходит <по> формату"))
    (tg_id, payload), = pushes
    assert tg_id == 4242 and payload["event"] == "rejected" and payload["request"]["status"] == "rejected"
    assert payload["request"]["note"] == "Не подходит <по> формату"
    (method, data), = dms
    assert method == "sendMessage" and data["chat_id"] == 4242
    assert data["text"] == ("❌ Ваша заявка отклонена.\n\n🎵 <b>Daft Punk</b> — «Instant Crush»\n"
                            "💬 Не подходит &lt;по&gt; формату")

    # Without a reason there is no 💬 line.
    pushes.clear(), dms.clear()
    other = submit(st, query="again", user={**USER, "id": 4242})
    rdb.rows[-1]["status"] = "pending"
    asyncio.run(st.reject_request(other["id"]))
    assert dms[0][1]["text"] == "❌ Ваша заявка отклонена.\n\n🎵 <b>Daft Punk</b> — «Instant Crush»"


def test_failed_download_and_playback_notify_only_on_the_site(rdb, monkeypatch):
    from app import media

    st = Station()
    pushes, dms = _feedback(monkeypatch, st)
    row = submit(st, query="x")
    pushes.clear()

    async def broken(vid):
        raise media.MediaError("boom")

    monkeypatch.setattr(media, "ensure_track", broken)
    asyncio.run(st._deliver_live_request(row))
    assert [(p["event"], p["request"]["status"]) for _, p in pushes] == [("rejected", "rejected")]
    assert "boom" in pushes[0][1]["request"]["note"] and len(dms) == 1  # a failed download is told by DM too

    pushes.clear(), dms.clear()
    row2 = submit(st, query="y", user={"id": 4242, "name": "Maksim"})

    async def run():
        await st.broadcast.on_request_started(row2["id"], "show-1")
        await st._track_baked_request("show-1", {"type": "track", "source": "request", "request_id": row2["id"]})

    asyncio.run(run())
    assert [p["event"] for _, p in pushes] == ["playing", "playing"] and dms == []  # no DM spam
    assert pushes[0][1]["request"]["status"] == "playing"

    # Requests from the admin panel have no Telegram listener to notify.
    pushes.clear()
    admin_row = submit(st, query="z", is_admin=True, user=None)
    asyncio.run(st.broadcast.on_request_started(admin_row["id"], "show-1"))
    assert pushes == [] and Station._requester_tg_id(admin_row) is None
    assert Station._requester_tg_id({"requester_id": "tg:77"}) == 77


@pytest.mark.parametrize("failure", ["blocked", "no_token", "no_config"])
def test_a_failing_dm_never_breaks_approve_or_reject(rdb, monkeypatch, failure):
    st = Station()
    pushes, dms = _feedback(monkeypatch, st, dm_fails=failure == "blocked", token="" if failure == "no_token" else "1:" + "d" * 30)
    if failure == "no_config":
        async def boom():
            raise RuntimeError("database not open")

        monkeypatch.setattr(telegram, "get_config", boom)
    first, second = _pending(rdb, st), submit(st, query="other", user={"id": 4243, "name": "Eve"})
    assert first["status"] == second["status"] == "pending"

    async def noop(r):
        return None

    monkeypatch.setattr(st, "_deliver_live_request", noop)
    assert asyncio.run(st.approve_request(first["id"]))["status"] == "queued"
    assert asyncio.run(st.reject_request(second["id"], "no"))["status"] == "rejected"
    assert dms == [] and [p["event"] for _, p in pushes] == ["approved", "rejected"]  # the site still hears about it

    # A failing WebSocket push is no problem either.
    async def broken_push(tg_id, payload):
        raise RuntimeError("socket closed")

    monkeypatch.setattr(st.hub, "send_to_user", broken_push)
    third = submit(st, query="third", user={"id": 4244, "name": "Max"})
    assert asyncio.run(st.reject_request(third["id"]))["status"] == "rejected"


def test_my_requests_endpoint(monkeypatch, tmp_path):
    main, client = _client(monkeypatch, tmp_path)
    asked = []
    rows = [
        {**make_track("mine0000002"), "id": 2, "requester_id": "tg:4242", "requester_name": "Maksim",
         "source": "telegram", "status": "rejected", "note": "Не подходит", "created_at": "2026-12-19T21:00:00+02:00",
         "played_at": None, "show_id": ""},
        {**make_track("mine0000001"), "id": 1, "requester_id": "tg:4242", "requester_name": "Maksim",
         "source": "site", "status": "played", "note": "", "created_at": "2026-12-19T20:00:00+02:00",
         "played_at": "2026-12-19T20:30:00+02:00", "show_id": "s"},
    ]

    async def list_user_requests(requester_id, limit=25):
        asked.append((requester_id, limit))
        return rows

    monkeypatch.setattr(main.db, "list_user_requests", list_user_requests)

    # Signed out: an empty list, not an error.
    out = client.get("/api/requests/mine")
    assert out.status_code == 200 and out.json() == {"requests": []} and asked == []

    _sign_in(client, monkeypatch)
    mine = client.get("/api/requests/mine")
    assert mine.status_code == 200 and asked == [("tg:4242", 25)]
    got = mine.json()["requests"]
    assert [r["id"] for r in got] == [2, 1] and got[0]["status"] == "rejected" and got[0]["note"] == "Не подходит"
    assert got[1]["played_at"] == "2026-12-19T20:30:00+02:00" and got[1]["video_id"] == "mine0000001"
    assert all("requester_id" not in r for r in got)
    telegram._poll.update(ok=False, bot_username="", token="", error="")

    assert client.post("/api/auth/logout").status_code == 200
    assert client.get("/api/requests/mine").json() == {"requests": []}
