import asyncio
from datetime import datetime
from pathlib import Path

import pytest

from app import config, db, showbuilder, youtube


async def fake_queued_requests(limit=20):
    return []


def _make_playlist(pid: str, name: str, n: int, dur: float = 200.0, prefix: str = "m"):
    tracks = [
        {
            "video_id": f"{prefix}_{i:02d}",
            "title": f"Song {prefix} {i}",
            "artist": f"Artist {prefix} {i}",
            "duration": dur,
            "thumbnail": f"https://img/{prefix}_{i}.jpg",
            "source": "playlist",
        }
        for i in range(n)
    ]
    return {
        "id": pid,
        "name": name,
        "author": "Tester",
        "thumbnail": f"https://img/{pid}.jpg",
        "tracks": tracks,
        "skipped": 0,
        "duration": sum(t["duration"] for t in tracks),
    }


def test_parse_youtube_music_playlist_with_si_and_drli():
    url = "https://music.youtube.com/playlist?list=PLQ7MgQYf2vq0&si=w4-KXAIbcoXEEAfg&drli=1"
    assert youtube.parse_playlist_id(url) == "PLQ7MgQYf2vq0"


def test_build_show_mixes_additional_playlists_evenly(monkeypatch):
    main_pl = _make_playlist("PLmain0000001", "Main Nov-Dec", 40, dur=200.0, prefix="main")
    extra_pl = _make_playlist("PLQ7MgQYf2vq0", "Bonus Vibes", 20, dur=200.0, prefix="extra")
    # Overlap one song between main and extra to verify deduplication.
    extra_pl["tracks"][0]["video_id"] = main_pl["tracks"][0]["video_id"]
    extra_pl["tracks"][0]["title"] = main_pl["tracks"][0]["title"]
    extra_pl["tracks"][0]["artist"] = main_pl["tracks"][0]["artist"]

    async def fake_fetch(url_or_id: str):
        pid = youtube.parse_playlist_id(url_or_id)
        if pid == main_pl["id"]:
            return main_pl
        if pid == extra_pl["id"]:
            return extra_pl
        raise youtube.PlaylistError(f"Unknown {pid}")

    async def fake_update_show(show_id, **fields):
        return None

    async def fake_last_played(video_ids):
        return {}

    async def fake_recently_played_ids(days, before=None):
        return set()

    async def fake_ensure_track(video_id):
        return config.AUDIO_DIR / f"{video_id}.opus", 200.0

    async def fake_render_announcement(text, settings):
        return config.TTS_DIR / "ann.opus", 10.0

    async def fake_render_jingle(text, settings, seed=1, music=None):
        return config.TTS_DIR / "jingle.opus", 5.0

    refreshed_fixed: list[tuple[str, str, str]] = []
    refreshed_extras: list[dict] = []

    async def fake_refresh_fixed(day: str, playlist_id: str, name: str):
        refreshed_fixed.append((day, playlist_id, name))

    async def fake_refresh_extra(pl: dict):
        refreshed_extras.append(pl)

    monkeypatch.setattr(showbuilder.youtube, "fetch_playlist", fake_fetch)
    monkeypatch.setattr(showbuilder.db, "update_show", fake_update_show)
    monkeypatch.setattr(showbuilder.db, "refresh_fixed_playlist_name", fake_refresh_fixed)
    monkeypatch.setattr(showbuilder.db, "refresh_extra_playlist_metadata", fake_refresh_extra)
    monkeypatch.setattr(showbuilder.db, "last_played", fake_last_played)
    monkeypatch.setattr(showbuilder.db, "recently_played_ids", fake_recently_played_ids)
    monkeypatch.setattr(showbuilder.db, "queued_requests", fake_queued_requests)
    monkeypatch.setattr(showbuilder, "ensure_track", fake_ensure_track)
    monkeypatch.setattr(showbuilder.tts, "render_announcement", fake_render_announcement)
    monkeypatch.setattr(showbuilder.tts, "render_jingle", fake_render_jingle)
    monkeypatch.setattr(showbuilder.tts, "custom_jingles", lambda: [])

    show = {
        "id": "2026-12-11-friday",
        "day": "friday",
        "scheduled_start": "2026-12-11T20:00:00+02:00",
        "duration_min": 120,
    }
    day_cfg = {
        **db.DEFAULT_DAY,
        "source": "fixed",
        "playlist_url": f"https://music.youtube.com/playlist?list={main_pl['id']}",
        "sections": 3,
        "favorites_min": 0,
        "extra_playlists": [
            {
                "url": "https://music.youtube.com/playlist?list=PLQ7MgQYf2vq0&si=w4-KXAIbcoXEEAfg&drli=1",
                "playlist_id": "PLQ7MgQYf2vq0",
                "name": "Bonus Vibes",
                "share_pct": 25,
            }
        ],
    }
    settings = {
        **db.DEFAULT_SETTINGS,
        "jingle_every": 0,
        "related_listenbrainz": False,
        "related_deezer": False,
        "related_youtube_mix": "off",
    }
    days_cfg = {**db.DEFAULT_DAYS, "friday": day_cfg}

    tl = asyncio.run(showbuilder.build_show(show, day_cfg, settings, days_cfg, [], lambda *a: None))

    # 3 main sections alternating with 3 extra sections.
    assert [s["kind"] for s in tl["sections"]] == ["playlist", "extra", "playlist", "extra", "playlist", "extra"]
    assert len(tl["extra_playlists"]) == 1
    assert tl["extra_playlists"][0]["name"] == "Bonus Vibes"
    assert tl["extra_playlists"][0]["share_pct"] == 25

    # Extra playlist took ~25% of 120 min (1800s +/- one track).
    extra_dur = tl["extra_playlists"][0]["duration"]
    assert 1500 <= extra_dur <= 2100

    # Total show duration is close to 120 min (7200s).
    assert 6800 <= tl["total"] <= 7600

    # No duplicate video_ids anywhere in the show.
    track_items = [it for it in tl["items"] if it["type"] == "track"]
    vids = [it["video_id"] for it in track_items]
    assert len(vids) == len(set(vids))

    # Extra tracks carry source='extra' and playlist_name, and announcements mention Bonus Vibes.
    extra_tracks = [it for it in track_items if it["source"] == "extra"]
    assert extra_tracks and all(it["playlist_name"] == "Bonus Vibes" for it in extra_tracks)
    ann_texts = [it["text"] for it in tl["items"] if it["type"] == "announcement"]
    assert any("Bonus Vibes" in t for t in ann_texts)
    assert refreshed_fixed == [("friday", main_pl["id"], "Main Nov-Dec")]
    assert [p["id"] for p in refreshed_extras] == [extra_pl["id"]]


def test_admin_api_inspect_and_save_extra_playlists(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main as web

    fetches: list[str] = []
    stored_days = {k: dict(v) for k, v in db.DEFAULT_DAYS.items()}

    async def fake_fetch(url_or_id: str):
        fetches.append(url_or_id)
        pid = youtube.parse_playlist_id(url_or_id)
        if pid == "PLQ7MgQYf2vq0":
            return _make_playlist(pid, "Bonus Vibes", 12, dur=180.0, prefix="b")
        if pid == "PLsecond00000":
            return _make_playlist(pid, "Second Mix", 8, dur=200.0, prefix="s")
        raise youtube.PlaylistError("Not found")

    async def fake_get_days():
        return {k: dict(v) for k, v in stored_days.items()}

    async def fake_save_day(name: str, patch: dict):
        stored_days[name].update({k: v for k, v in patch.items() if k in db.DEFAULT_DAY})
        return dict(stored_days[name])

    async def noop():
        return None

    monkeypatch.setattr(web.youtube, "fetch_playlist", fake_fetch)
    monkeypatch.setattr(web.db, "get_days", fake_get_days)
    monkeypatch.setattr(web.db, "save_day", fake_save_day)
    monkeypatch.setattr(web.station, "sync", noop)
    monkeypatch.setattr(web.station, "publish", noop)
    monkeypatch.setattr(web.auth, "is_admin", lambda s, h: True)

    client = TestClient(web.app)
    url = "https://music.youtube.com/playlist?list=PLQ7MgQYf2vq0&si=w4-KXAIbcoXEEAfg&drli=1"

    # 1. Inspect endpoint resolves the YouTube Music playlist link cleanly.
    r = client.post("/api/admin/playlists/inspect", json={"url": url})
    assert r.status_code == 200
    info = r.json()
    assert info["playlist_id"] == "PLQ7MgQYf2vq0"
    assert info["name"] == "Bonus Vibes"
    assert info["track_count"] == 12
    assert info["url"] == "https://music.youtube.com/playlist?list=PLQ7MgQYf2vq0"

    # 2. Save an additional playlist on Friday.
    r = client.put("/api/admin/days/friday", json={
        "extra_playlists": [{"url": url, "share_pct": 25}],
    })
    assert r.status_code == 200
    saved = r.json()
    assert len(saved["extra_playlists"]) == 1
    assert saved["extra_playlists"][0]["playlist_id"] == "PLQ7MgQYf2vq0"
    assert saved["extra_playlists"][0]["share_pct"] == 25

    # 3. Updating only share_pct reuses cached playlist metadata without re-fetching YouTube.
    fetches_before = len(fetches)
    r = client.put("/api/admin/days/friday", json={
        "extra_playlists": [{"url": url, "share_pct": 35}],
    })
    assert r.status_code == 200
    assert r.json()["extra_playlists"][0]["share_pct"] == 35
    assert len(fetches) == fetches_before

    # 4. Rejects duplicate playlists and total > 90%.
    r = client.put("/api/admin/days/friday", json={
        "extra_playlists": [{"url": url, "share_pct": 20}, {"url": "PLQ7MgQYf2vq0", "share_pct": 20}],
    })
    assert r.status_code == 400
    r = client.put("/api/admin/days/friday", json={
        "extra_playlists": [{"url": url, "share_pct": 50}, {"url": "PLsecond00000", "share_pct": 45}],
    })
    assert r.status_code == 400


def test_playlist_centric_extra_endpoints_and_day_projection(monkeypatch):
    from fastapi.testclient import TestClient

    from app import main as web

    kv_store: dict = {"days": {k: dict(v) for k, v in db.DEFAULT_DAYS.items()}}

    async def fake_kv_get(key: str, default=None):
        return kv_store.get(key, default)

    async def fake_kv_set(key: str, value):
        kv_store[key] = value

    async def fake_fetch(url_or_id: str):
        pid = youtube.parse_playlist_id(url_or_id)
        if pid == "PLQ7MgQYf2vq0":
            return _make_playlist(pid, "Bonus Vibes", 14, dur=180.0, prefix="b")
        if pid == "PLsecond00000":
            return _make_playlist(pid, "Second Mix", 8, dur=200.0, prefix="s")
        raise youtube.PlaylistError("Not found")

    async def noop():
        return None

    monkeypatch.setattr(db, "kv_get", fake_kv_get)
    monkeypatch.setattr(db, "kv_set", fake_kv_set)
    monkeypatch.setattr(web.youtube, "fetch_playlist", fake_fetch)
    monkeypatch.setattr(web.station, "publish", noop)
    monkeypatch.setattr(web.auth, "is_admin", lambda s, h: True)

    client = TestClient(web.app)
    url = "https://music.youtube.com/playlist?list=PLQ7MgQYf2vq0&si=w4-KXAIbcoXEEAfg&drli=1"

    # Add playlist assigned to Friday + Sunday at 25%.
    r = client.post("/api/admin/extra-playlists", json={"url": url, "share_pct": 25, "days": ["friday", "sunday"]})
    assert r.status_code == 200
    body = r.json()
    assert len(body["extra_playlists"]) == 1
    assert body["entry"]["playlist_id"] == "PLQ7MgQYf2vq0"
    assert body["entry"]["days"]["friday"] == {"enabled": True, "share_pct": 25}
    assert body["entry"]["days"]["saturday"]["enabled"] is False
    assert body["entry"]["days"]["sunday"] == {"enabled": True, "share_pct": 25}
    # Projected into days schedule automatically.
    assert len(kv_store["days"]["friday"]["extra_playlists"]) == 1
    assert len(kv_store["days"]["saturday"]["extra_playlists"]) == 0
    assert len(kv_store["days"]["sunday"]["extra_playlists"]) == 1

    # Duplicate playlist rejected.
    r = client.post("/api/admin/extra-playlists", json={"url": url, "share_pct": 20, "days": ["saturday"]})
    assert r.status_code == 400

    # Turn off all days: playlist stays saved in extra_playlists, removed from days projection.
    r = client.put("/api/admin/extra-playlists/PLQ7MgQYf2vq0", json={
        "days": {
            "friday": {"enabled": False, "share_pct": 25},
            "saturday": {"enabled": False, "share_pct": 20},
            "sunday": {"enabled": False, "share_pct": 15},
        }
    })
    assert r.status_code == 200
    assert len(r.json()["extra_playlists"]) == 1
    assert all(len(kv_store["days"][d]["extra_playlists"]) == 0 for d in ("friday", "saturday", "sunday"))

    # Re-enable on Friday at 60%, then verify adding another playlist at 40% on Friday is rejected (> 90%).
    r = client.put("/api/admin/extra-playlists/PLQ7MgQYf2vq0", json={
        "days": {"friday": {"enabled": True, "share_pct": 60}},
    })
    assert r.status_code == 200
    r = client.post("/api/admin/extra-playlists", json={"url": "PLsecond00000", "share_pct": 40, "days": ["friday"]})
    assert r.status_code == 400

    # Refresh and delete.
    r = client.post("/api/admin/extra-playlists/PLQ7MgQYf2vq0/refresh")
    assert r.status_code == 200 and r.json()["entry"]["track_count"] == 14
    r = client.delete("/api/admin/extra-playlists/PLQ7MgQYf2vq0")
    assert r.status_code == 200 and r.json()["extra_playlists"] == []
    assert kv_store["days"]["friday"]["extra_playlists"] == []


def test_build_show_refreshes_library_and_extra_metadata(monkeypatch):
    main_pl = _make_playlist("PLrot00000001", "Nov–Dec Updated", 35, dur=210.0, prefix="rot")
    extra_pl = _make_playlist("PLext00000001", "Extra Renamed", 15, dur=180.0, prefix="ext")

    kv_store: dict = {
        "days": {
            **{k: dict(v) for k, v in db.DEFAULT_DAYS.items()},
            "friday": {
                **db.DEFAULT_DAY,
                "source": "rotation",
                "rotation_offset": 0,
                "favorites_min": 0,
                "extra_playlists": [
                    {
                        "url": f"https://music.youtube.com/playlist?list={extra_pl['id']}",
                        "playlist_id": extra_pl["id"],
                        "name": "Extra Old Name",
                        "thumbnail": "",
                        "track_count": 5,
                        "duration": 900,
                        "share_pct": 20,
                    }
                ],
            },
        },
        "extra_playlists": [
            {
                "playlist_id": extra_pl["id"],
                "url": f"https://music.youtube.com/playlist?list={extra_pl['id']}",
                "name": "Extra Old Name",
                "thumbnail": "",
                "track_count": 5,
                "duration": 900,
                "days": {
                    "friday": {"enabled": True, "share_pct": 20},
                    "saturday": {"enabled": False, "share_pct": 20},
                    "sunday": {"enabled": True, "share_pct": 15},
                },
            }
        ],
    }
    sql_calls: list[tuple[str, tuple]] = []

    async def fake_execute(sql: str, *args):
        sql_calls.append((sql, args))

    async def fake_kv_get(key: str, default=None):
        return kv_store.get(key, default)

    async def fake_kv_set(key: str, value):
        kv_store[key] = value

    async def fake_fetch(url_or_id: str):
        pid = youtube.parse_playlist_id(url_or_id)
        if pid == main_pl["id"]:
            return main_pl
        if pid == extra_pl["id"]:
            return extra_pl
        raise youtube.PlaylistError(f"Unknown {pid}")

    async def fake_update_show(show_id, **fields):
        return None

    async def fake_last_played(video_ids):
        return {}

    async def fake_recently_played_ids(days, before=None):
        return set()

    async def fake_ensure_track(video_id):
        return config.AUDIO_DIR / f"{video_id}.opus", 200.0

    async def fake_render_announcement(text, settings):
        return config.TTS_DIR / "ann.opus", 10.0

    monkeypatch.setattr(db, "execute", fake_execute)
    monkeypatch.setattr(db, "kv_get", fake_kv_get)
    monkeypatch.setattr(db, "kv_set", fake_kv_set)
    monkeypatch.setattr(showbuilder.youtube, "fetch_playlist", fake_fetch)
    monkeypatch.setattr(showbuilder.db, "update_show", fake_update_show)
    monkeypatch.setattr(showbuilder.db, "last_played", fake_last_played)
    monkeypatch.setattr(showbuilder.db, "recently_played_ids", fake_recently_played_ids)
    monkeypatch.setattr(showbuilder.db, "queued_requests", fake_queued_requests)
    monkeypatch.setattr(showbuilder, "ensure_track", fake_ensure_track)
    monkeypatch.setattr(showbuilder.tts, "render_announcement", fake_render_announcement)
    monkeypatch.setattr(showbuilder.tts, "custom_jingles", lambda: [])

    library = [
        {
            "period": "2026-11",
            "url": f"https://music.youtube.com/playlist?list={main_pl['id']}",
            "playlist_id": main_pl["id"],
            "name": "Nov–Dec Old",
            "thumbnail": "",
            "track_count": 10,
            "duration": 2000,
        }
    ]
    show = {
        "id": "2026-12-11-friday",
        "day": "friday",
        "scheduled_start": "2026-12-11T20:00:00+02:00",
        "duration_min": 120,
    }
    settings = {
        **db.DEFAULT_SETTINGS,
        "jingle_every": 0,
        "related_listenbrainz": False,
        "related_deezer": False,
        "related_youtube_mix": "off",
    }

    asyncio.run(
        showbuilder.build_show(show, kv_store["days"]["friday"], settings, kv_store["days"], library, lambda *a: None)
    )

    # Library playlist metadata updated in PostgreSQL.
    assert len(sql_calls) == 1
    sql, args = sql_calls[0]
    assert "UPDATE playlists" in sql
    assert args == ("Nov–Dec Updated", main_pl["thumbnail"], 35, 7350, "2026-11", main_pl["id"])

    # Additional playlist metadata updated in both extra_playlists and projected day configs.
    saved_extra = kv_store["extra_playlists"][0]
    assert saved_extra["name"] == "Extra Renamed"
    assert saved_extra["thumbnail"] == extra_pl["thumbnail"]
    assert saved_extra["track_count"] == 15
    assert saved_extra["duration"] == 2700
    assert kv_store["days"]["friday"]["extra_playlists"][0]["name"] == "Extra Renamed"
    assert kv_store["days"]["friday"]["extra_playlists"][0]["track_count"] == 15
    assert kv_store["days"]["sunday"]["extra_playlists"][0]["name"] == "Extra Renamed"
    assert kv_store["days"]["sunday"]["extra_playlists"][0]["share_pct"] == 15


def test_refresh_fixed_playlist_name_only_updates_matching_url(monkeypatch):
    kv_store = {
        "days": {
            **{k: dict(v) for k, v in db.DEFAULT_DAYS.items()},
            "friday": {
                **db.DEFAULT_DAY,
                "source": "fixed",
                "playlist_url": "https://music.youtube.com/playlist?list=PLfixed000001",
                "playlist_name": "Old Fixed",
            },
        }
    }

    async def fake_kv_get(key: str, default=None):
        return kv_store.get(key, default)

    async def fake_kv_set(key: str, value):
        kv_store[key] = value

    monkeypatch.setattr(db, "kv_get", fake_kv_get)
    monkeypatch.setattr(db, "kv_set", fake_kv_set)

    # Mismatched playlist_id does not overwrite.
    asyncio.run(db.refresh_fixed_playlist_name("friday", "PLother000009", "Wrong Name"))
    assert kv_store["days"]["friday"]["playlist_name"] == "Old Fixed"

    # Matching playlist_id updates stored name.
    asyncio.run(db.refresh_fixed_playlist_name("friday", "PLfixed000001", "New Fixed"))
    assert kv_store["days"]["friday"]["playlist_name"] == "New Fixed"




# ---------------------------------------------------------------- no-repeat rule (30 days)

SHOW_START = "2026-12-11T20:00:00+02:00"
START_TS = datetime.fromisoformat(SHOW_START).timestamp()
DAY = 86400.0


def _run_no_repeat_show(monkeypatch, *, played: dict[str, float], long_playlist: str = "rotate",
                        related: bool = True, find_song_works: bool = True, main_tracks: int = 40,
                        extra_pl: dict | None = None, no_repeat_days: int = 30, shuffle: bool = False,
                        show_id: str = "2026-12-11-friday"):
    """Build a 2 h show; ``played`` maps video_id -> epoch seconds of its last airing."""
    main_pl = _make_playlist("PLmain0000001", "Main Nov-Dec", main_tracks, dur=200.0, prefix="main")
    similar_seeds: list[str] = []
    recent_calls: list[tuple[int, object]] = []

    async def fake_fetch(url_or_id: str):
        pid = youtube.parse_playlist_id(url_or_id)
        if pid == main_pl["id"]:
            return main_pl
        if extra_pl and pid == extra_pl["id"]:
            return extra_pl
        raise youtube.PlaylistError(f"Unknown {pid}")

    async def noop(*a, **k):
        return None

    async def fake_last_played(video_ids):
        return {v: played[v] for v in video_ids if v in played}

    async def fake_recently_played_ids(days, before=None):
        recent_calls.append((days, before))
        if days <= 0:
            return set()
        floor = before.timestamp() - days * DAY
        return {v for v, ts in played.items() if ts > floor}

    async def fake_ensure_track(video_id):
        return config.AUDIO_DIR / f"{video_id}.opus", 200.0

    async def fake_render_announcement(text, settings):
        return config.TTS_DIR / "ann.opus", 10.0

    async def fake_similar(artist, title, use_lb=True, use_dz=True):
        similar_seeds.append(artist)
        return [{"artist": f"Rel Artist {k}", "title": f"Rel Song {k}", "duration": 200, "via": "listenbrainz"}
                for k in range(80)]

    async def fake_find_song(artist, title, duration=0):
        if not find_song_works:
            return None
        k = int(title.rsplit(" ", 1)[1])
        return {"video_id": f"rel_{k:02d}", "title": title, "artist": artist, "duration": 200.0,
                "thumbnail": "", "source": "related"}

    async def fake_mix(video_id):
        return []

    monkeypatch.setattr(showbuilder.youtube, "fetch_playlist", fake_fetch)
    monkeypatch.setattr(showbuilder.youtube, "find_song", fake_find_song)
    monkeypatch.setattr(showbuilder.youtube, "youtube_mix", fake_mix)
    monkeypatch.setattr(showbuilder.recommend, "similar", fake_similar)
    monkeypatch.setattr(showbuilder.db, "update_show", noop)
    monkeypatch.setattr(showbuilder.db, "refresh_fixed_playlist_name", noop)
    monkeypatch.setattr(showbuilder.db, "refresh_extra_playlist_metadata", noop)
    monkeypatch.setattr(showbuilder.db, "last_played", fake_last_played)
    monkeypatch.setattr(showbuilder.db, "recently_played_ids", fake_recently_played_ids)
    monkeypatch.setattr(showbuilder.db, "queued_requests", fake_queued_requests)
    monkeypatch.setattr(showbuilder, "ensure_track", fake_ensure_track)
    monkeypatch.setattr(showbuilder.tts, "render_announcement", fake_render_announcement)
    monkeypatch.setattr(showbuilder.tts, "custom_jingles", lambda: [])

    show = {"id": show_id, "day": "friday", "scheduled_start": SHOW_START, "duration_min": 120}
    extras = []
    if extra_pl:
        extras = [{"url": f"https://music.youtube.com/playlist?list={extra_pl['id']}",
                   "playlist_id": extra_pl["id"], "name": extra_pl["name"], "share_pct": 20}]
    day_cfg = {
        **db.DEFAULT_DAY, "source": "fixed", "long_playlist": long_playlist, "sections": 3, "favorites_min": 0,
        "shuffle": shuffle,
        "playlist_url": f"https://music.youtube.com/playlist?list={main_pl['id']}",
        "extra_playlists": extras,
    }
    settings = {
        **db.DEFAULT_SETTINGS, "jingle_every": 0, "no_repeat_days": no_repeat_days,
        "related_listenbrainz": related, "related_deezer": False, "related_youtube_mix": "off",
    }
    days_cfg = {**db.DEFAULT_DAYS, "friday": day_cfg}
    tl = asyncio.run(showbuilder.build_show(show, day_cfg, settings, days_cfg, [], lambda *a: None))
    return tl, main_pl, similar_seeds, recent_calls


def _track_ids(tl: dict) -> list[str]:
    return [it["video_id"] for it in tl["items"] if it["type"] == "track"]


@pytest.mark.parametrize("long_playlist", ["rotate", "all"])
def test_no_repeat_skips_recent_playlist_songs_and_fills_with_related(monkeypatch, long_playlist):
    played = {f"main_{i:02d}": START_TS - 5 * DAY for i in range(25)}  # 25 of 40 aired 5 days ago
    played["main_25"] = START_TS - 45 * DAY  # older than the window: eligible again
    # Some related candidates aired recently too: they must not come back either.
    played |= {f"rel_{k:02d}": START_TS - 2 * DAY for k in range(5)}

    tl, main_pl, _, calls = _run_no_repeat_show(monkeypatch, played=played, long_playlist=long_playlist)

    ids = _track_ids(tl)
    assert len(ids) == len(set(ids))
    assert calls == [(30, datetime.fromisoformat(SHOW_START))]
    main_ids = [v for v in ids if v.startswith("main_")]
    related_ids = [v for v in ids if v.startswith("rel_")]
    assert main_ids == [f"main_{i:02d}" for i in range(25, 40)]  # 15 eligible, in playlist order
    assert len(related_ids) >= 15  # related songs fill the gap
    assert not {f"rel_{k:02d}" for k in range(5)} & set(related_ids)
    assert 6800 <= tl["total"] <= 7600
    assert tl["mode"] == "mixed"
    assert any("25 playlist song(s) already aired in the last 30 days" in w for w in tl["warnings"])
    assert tl["items"][0]["kind"] == "intro"


@pytest.mark.parametrize("long_playlist", ["rotate", "all"])
def test_no_repeat_whole_playlist_recent_builds_related_only_show(monkeypatch, long_playlist):
    played = {f"main_{i:02d}": START_TS - 3 * DAY for i in range(40)}

    tl, main_pl, seeds, _ = _run_no_repeat_show(monkeypatch, played=played, long_playlist=long_playlist)

    ids = _track_ids(tl)
    assert ids and all(v.startswith("rel_") for v in ids)
    assert len(ids) == len(set(ids))
    assert 6800 <= tl["total"] <= 7600
    assert tl["mode"] == "mixed"
    assert tl["items"][0]["type"] == "announcement" and tl["items"][0]["kind"] == "intro"
    assert [it["kind"] for it in tl["items"] if it["type"] == "announcement"][-1] == "outro"
    assert [s["kind"] for s in tl["sections"]] == ["related", "related", "related"]
    assert tl["playlist"]["track_count"] == 0 and tl["playlist"]["total_tracks"] == 40
    assert any("No playlist songs available" in w for w in tl["warnings"])
    # Each section is seeded from a different part of the whole playlist.
    assert seeds and all(a.startswith("Artist main") for a in seeds)
    assert len(set(seeds)) >= 6
    sections_seeds = [tuple(s["seeds"]) for s in tl["sections"]]
    assert len(set(sections_seeds)) == 3


def _related_section_seeds(tl: dict) -> list[tuple[str, ...]]:
    return [tuple(s["seeds"]) for s in tl["sections"] if s["kind"] == "related"]


@pytest.mark.parametrize("shuffle", [False, True])
def test_related_seeded_from_full_playlist_when_most_songs_aired_recently(monkeypatch, shuffle):
    # 47 of 50 aired 5 days ago: only main_47..main_49 play tonight.
    played = {f"main_{i:02d}": START_TS - 5 * DAY for i in range(47)}

    tl, main_pl, seeds, _ = _run_no_repeat_show(monkeypatch, played=played, main_tracks=50, shuffle=shuffle)

    assert {v for v in _track_ids(tl) if v.startswith("main_")} == {"main_47", "main_48", "main_49"}
    assert tl["mode"] == "mixed"
    # Related songs follow the whole playlist, not just the 3 songs playing tonight.
    playing_tonight = {"Artist main 47", "Artist main 48", "Artist main 49"}
    assert len(set(seeds)) > 3
    assert set(seeds) - playing_tonight  # artists of the 47 skipped songs
    assert all(a.startswith("Artist main") for a in seeds)
    sections_seeds = _related_section_seeds(tl)
    assert len(sections_seeds) == 3
    assert all(len(s) == 4 for s in sections_seeds)
    assert len(set(sections_seeds)) == 3
    assert len({a for s in sections_seeds for a in s}) == 12  # each section has its own seeds
    assert any(a not in playing_tonight for s in sections_seeds for a in s)


def test_related_seeds_shuffle_varies_per_show_but_is_deterministic(monkeypatch):
    played = {f"main_{i:02d}": START_TS - 5 * DAY for i in range(47)}

    def seeds_for(show_id: str, shuffle: bool = True):
        tl, *_ = _run_no_repeat_show(monkeypatch, played=played, main_tracks=50, shuffle=shuffle, show_id=show_id)
        return _related_section_seeds(tl)

    a1, a2 = seeds_for("2026-12-11-friday"), seeds_for("2026-12-11-friday")
    b = seeds_for("2026-12-18-friday")
    ordered = seeds_for("2026-12-11-friday", shuffle=False)

    assert a1 == a2  # deterministic for a given show
    assert a1 != b  # a fresh cross-section for another show
    assert a1 != ordered  # shuffled, unlike the playlist order
    for s in (a1, b):
        assert len(s) == 3 and all(len(x) == 4 for x in s) and len(set(s)) == 3


def test_no_repeat_related_only_with_extra_playlist(monkeypatch):
    played = {f"main_{i:02d}": START_TS - 3 * DAY for i in range(40)}
    extra = _make_playlist("PLext00000001", "Bonus Vibes", 20, dur=200.0, prefix="extra")

    tl, *_ = _run_no_repeat_show(monkeypatch, played=played, extra_pl=extra)

    kinds = [s["kind"] for s in tl["sections"]]
    assert set(kinds) == {"extra", "related"}
    assert tl["items"][0]["kind"] == "intro"
    ids = _track_ids(tl)
    assert any(v.startswith("extra_") for v in ids) and any(v.startswith("rel_") for v in ids)
    assert not any(v.startswith("main_") for v in ids)
    assert 6800 <= tl["total"] <= 7600


def test_no_repeat_extra_playlist_skips_recent_songs(monkeypatch):
    extra = _make_playlist("PLext00000001", "Bonus Vibes", 20, dur=200.0, prefix="extra")
    played = {f"extra_{i:02d}": START_TS - 10 * DAY for i in range(15)}

    tl, *_ = _run_no_repeat_show(monkeypatch, played=played, extra_pl=extra)

    extra_ids = [v for v in _track_ids(tl) if v.startswith("extra_")]
    assert extra_ids and set(extra_ids) <= {f"extra_{i:02d}" for i in range(15, 20)}

    # Everything in the additional playlist aired recently: clear warning, show still builds.
    played = {f"extra_{i:02d}": START_TS - 10 * DAY for i in range(20)}
    tl, *_ = _run_no_repeat_show(monkeypatch, played=played, extra_pl=extra)
    assert not any(v.startswith("extra_") for v in _track_ids(tl))
    assert any("All songs in additional playlist 'Bonus Vibes' aired in the last 30 days." in w
               for w in tl["warnings"])
    assert tl["extra_playlists"] == []


def test_no_repeat_all_recent_without_related_replays_least_recent_songs(monkeypatch):
    played = {f"main_{i:02d}": START_TS - (3 + i / 2) * DAY for i in range(40)}  # main_39 is the oldest

    tl, *_ = _run_no_repeat_show(monkeypatch, played=played, related=False)

    ids = _track_ids(tl)
    assert ids and all(v.startswith("main_") for v in ids)
    assert "main_39" in ids and "main_00" not in ids  # least recently aired come first
    assert tl["mode"] == "playlist_only"
    assert any("related songs are turned off" in w for w in tl["warnings"])
    assert tl["items"][0]["kind"] == "intro"


def test_no_repeat_all_recent_and_no_related_found_falls_back_to_playlist(monkeypatch):
    played = {f"main_{i:02d}": START_TS - (3 + i / 2) * DAY for i in range(40)}

    tl, *_ = _run_no_repeat_show(monkeypatch, played=played, find_song_works=False)

    ids = _track_ids(tl)
    assert ids and all(v.startswith("main_") for v in ids)
    assert tl["items"][0]["kind"] == "intro"
    assert any("No related songs could be found" in w for w in tl["warnings"])
    assert tl["mode"] == "playlist_only"


def test_no_repeat_disabled_keeps_recent_songs(monkeypatch):
    played = {f"main_{i:02d}": START_TS - 2 * DAY for i in range(40)}

    tl, _, _, calls = _run_no_repeat_show(monkeypatch, played=played, no_repeat_days=0)

    assert calls == []  # rule off: no history lookup
    assert any(v.startswith("main_") for v in _track_ids(tl))
