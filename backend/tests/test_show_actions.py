"""The control panel's show actions: air, continue, end and delete."""

import asyncio
from datetime import datetime, timedelta

import pytest

from app import config, db, station as station_module
from app.liquidsoap import LiquidsoapError
from app.station import DELETED, ShowError, Station, show_actions

TOTAL = 600.0


class FakeLS:
    def __init__(self):
        self.down, self.pushed, self.flushes = False, 0, 0

    @staticmethod
    def request_uri(path, meta):
        return path

    async def flush_and_skip(self):
        if self.down:
            raise LiquidsoapError("connection refused")
        self.flushes += 1

    async def push_many(self, uris):
        self.pushed += len(uris)


def make_show(status, **kw):
    """A three-song show; a stopped one was stopped 250 s in."""
    now = datetime.now(config.TZ)
    items = [{"type": "track", "video_id": f"video{i:06d}", "title": f"Song {i}", "artist": "A", "duration": 200.0,
              "start": i * 200.0, "file": f"{i}.opus"} for i in range(3)]
    show = {"id": "s1", "day": "friday", "scheduled_start": now.isoformat(), "duration_min": 10, "manual": True,
            "status": status, "error": None, "started_at": None, "ended_at": None,
            "timeline": {"items": items, "total": TOTAL, "sections": []}}
    if status in ("stopped", "done", "live"):
        show["started_at"] = (now - timedelta(seconds=1250)).isoformat()
    if status in ("stopped", "done"):
        show["ended_at"] = (now - timedelta(seconds=1000)).isoformat()
    return {**show, **kw}


@pytest.fixture
def radio(monkeypatch, tmp_path):
    """A station with one show row, a fake Liquidsoap and no database."""
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    for i in range(3):
        (tmp_path / f"{i}.opus").touch()
    st = Station()
    st.ls = st.broadcast.ls = FakeLS()
    st.rows = {}
    st.slots = []

    def iso(v):
        if v == "now":
            v = datetime.now(config.TZ)
        return v.isoformat() if isinstance(v, datetime) else v

    async def get_show(sid, with_timeline=True):
        await asyncio.sleep(0)  # let another task in, as a real query would
        row = st.rows.get(sid)
        return dict(row) if row else None

    async def update_show(sid, **fields):
        if sid in st.rows:
            st.rows[sid].update({k: iso(v) for k, v in fields.items()})

    async def delete_show(sid):
        st.rows.pop(sid, None)

    async def nothing(*args, **kwargs):
        return None

    async def get_days():
        return {}

    for name, fn in (("get_show", get_show), ("update_show", update_show), ("delete_show", delete_show),
                     ("get_days", get_days), ("get_settings", get_days)):
        monkeypatch.setattr(db, name, fn)
    monkeypatch.setattr(station_module, "occurrences", lambda days, now: st.slots)
    for name in ("_deliver_waiting_requests", "_tg_ended", "_tg_cancelled", "_tg_announce"):
        monkeypatch.setattr(st, name, nothing)
    return st


def slot(start_min, end_min):
    now = datetime.now(config.TZ)

    class Slot:
        show_id, day, duration_min = "s1", "friday", 60
        start, end = now + timedelta(minutes=start_min), now + timedelta(minutes=end_min)
    return Slot


# ====================================================================== which actions are offered


@pytest.mark.parametrize("status, busy, expected", [
    ("planned", False, ["delete"]),
    ("preparing", False, ["delete"]),
    ("failed", False, ["delete"]),
    ("ready", False, ["air", "delete"]),
    ("missed", False, ["air", "delete"]),
    ("done", False, ["air", "delete"]),
    ("stopped", False, ["resume", "air", "end", "delete"]),
    ("ready", True, ["delete"]),
    ("stopped", True, ["end", "delete"]),
    ("live", True, ["end", "delete"]),
])
def test_actions_follow_status(status, busy, expected):
    assert show_actions(make_show(status), busy) == expected


def test_stopped_show_past_its_end_cannot_be_continued_or_ended():
    show = make_show("stopped")
    show["ended_at"] = (datetime.fromisoformat(show["started_at"]) + timedelta(seconds=TOTAL - 5)).isoformat()
    assert show_actions(show, False) == ["air", "delete"]


# ====================================================================== air and continue


def test_continue_starts_where_the_show_stopped(radio):
    radio.rows["s1"] = make_show("stopped")
    asyncio.run(radio.resume("s1"))
    assert radio.broadcast.on_air and radio.broadcast.index == 1
    assert radio.ls.pushed == 2
    row = radio.rows["s1"]
    assert row["status"] == "live" and row["ended_at"] is None
    started = datetime.fromisoformat(row["started_at"])
    assert abs((datetime.now(config.TZ) - started).total_seconds() - 250) < 5


def test_air_again_plays_from_the_start(radio):
    radio.rows["s1"] = make_show("done")
    asyncio.run(radio.air_prepared("s1"))
    assert radio.broadcast.index == 0 and radio.ls.pushed == 3
    assert radio.rows["s1"]["status"] == "live" and radio.rows["s1"]["ended_at"] is None


@pytest.mark.parametrize("action", ["resume", "air_prepared"])
def test_failure_is_reported_and_keeps_the_stopping_point(radio, action):
    radio.rows["s1"] = make_show("stopped")
    before = dict(radio.rows["s1"])
    radio.ls.down = True
    with pytest.raises(ShowError) as err:
        asyncio.run(getattr(radio, action)("s1"))
    assert err.value.status == 503
    after = radio.rows["s1"]
    assert not radio.broadcast.on_air
    assert {k: after[k] for k in ("status", "started_at", "ended_at")} == \
           {k: before[k] for k in ("status", "started_at", "ended_at")}
    assert "resume" in show_actions(after, False)


def test_missing_audio_is_refused_before_going_on_air(radio, tmp_path):
    (tmp_path / "0.opus").unlink()
    radio.rows["s1"] = make_show("stopped")
    with pytest.raises(ShowError, match="cleaned up"):
        asyncio.run(radio.air_prepared("s1"))
    assert radio.ls.flushes == 0
    asyncio.run(radio.resume("s1"))  # the missing song was already played
    assert radio.broadcast.on_air


def test_double_click_airs_once(radio):
    radio.rows["s1"] = make_show("ready")

    async def go():
        return await asyncio.gather(radio.air_prepared("s1"), radio.air_prepared("s1"), return_exceptions=True)

    results = asyncio.run(go())
    assert [type(r) for r in results] == [type(None), ShowError]
    assert radio.ls.pushed == 3


def test_nothing_airs_while_a_show_is_coming_back(radio):
    radio.rows["s1"] = make_show("ready")
    radio.resuming = "other"
    with pytest.raises(ShowError, match="coming back"):
        asyncio.run(radio.air_prepared("s1"))


# ====================================================================== end and delete


def test_end_takes_a_live_show_off_air_for_good(radio):
    radio.rows["s1"] = make_show("ready")

    async def go():
        await radio.air_prepared("s1")
        await radio.end("s1")

    asyncio.run(go())
    assert not radio.broadcast.on_air
    assert radio.rows["s1"]["status"] == "done"
    assert "resume" not in show_actions(radio.rows["s1"], False)


def test_deleting_a_live_show_during_its_slot_does_not_bring_it_back(radio):
    radio.rows["s1"] = make_show("ready", manual=False)
    radio.slots = [slot(-10, 50)]
    prepared = []
    radio.prepare = prepared.append

    async def go():
        await radio.air_prepared("s1")
        await radio.delete("s1")
        await radio.sync()

    asyncio.run(go())
    assert not radio.broadcast.on_air and prepared == []
    assert radio.rows["s1"]["status"] == DELETED
    with pytest.raises(ShowError) as err:
        asyncio.run(radio.resume("s1"))
    assert err.value.status == 404
    radio.slots = [slot(-90, -30)]  # slot over: the hidden row goes too
    asyncio.run(radio.sync())
    assert radio.rows == {}


def test_deleting_outside_the_slot_removes_the_row(radio):
    radio.rows["s1"] = make_show("ready", manual=False)
    radio.slots = [slot(60, 120)]
    asyncio.run(radio.delete("s1"))
    assert radio.rows == {}
    asyncio.run(radio.delete("s1"))  # again: nothing to do, no error


def test_delete_waits_for_a_running_preparation(radio, monkeypatch):
    radio.rows["s1"] = make_show("planned", manual=False)
    radio.slots = [slot(-10, 50)]

    async def slow_build(*args):
        await asyncio.sleep(60)

    async def library():
        return []

    monkeypatch.setattr(station_module, "build_show", slow_build)
    monkeypatch.setattr(db, "get_library", library)

    async def days():
        return {"friday": {}}

    monkeypatch.setattr(db, "get_days", days)

    async def go():
        radio.prepare("s1")
        await asyncio.sleep(0.01)
        assert radio.rows["s1"]["status"] == "preparing"
        await radio.delete("s1")

    asyncio.run(go())
    assert radio.rows["s1"]["status"] == DELETED  # not put back to "planned" by the cancelled task


# ====================================================================== HTTP


def test_api_reports_errors_in_the_usual_shape(monkeypatch):
    from fastapi.testclient import TestClient
    from app import main

    async def refuse(sid):
        raise ShowError("Not now.", 503)

    client = TestClient(main.app)
    assert client.post("/api/admin/shows/s1/air").status_code == 401
    monkeypatch.setattr(main.auth, "is_admin", lambda s, h: True)
    for action, method in (("air", "air_prepared"), ("resume", "resume"), ("end", "end")):
        monkeypatch.setattr(main.station, method, refuse)
        r = client.post(f"/api/admin/shows/s1/{action}", json={})
        assert (r.status_code, r.json()) == (503, {"error": "Not now."})
