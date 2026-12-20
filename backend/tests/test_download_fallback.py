"""Alternate-video fallback: unavailable (geo-blocked / taken down) tracks play from another upload."""

import asyncio
from datetime import datetime

import pytest

from app import config, db, media, showbuilder, youtube

UNAVAILABLE = "download failed: [youtube] abc: Video unavailable. This video is not available"
BOT_BLOCK = "download failed: Sign in to confirm you're not a bot. Use --cookies-from-browser or --cookies"

SHOW_START = "2026-12-20T20:00:00+02:00"
START_TS = datetime.fromisoformat(SHOW_START).timestamp()
DAY = 86400.0


# ---------------------------------------------------------------- media.is_unavailable_error


@pytest.mark.parametrize("msg", [
    UNAVAILABLE,
    "ERROR: [youtube] x: Video unavailable",
    "Private video. Sign in if you've been granted access to this video",
    "The uploader has not made this video available in your country. It is not available",
    "This video contains content from Sony, who has blocked it in your country on copyright grounds",
    "This video has been removed by the uploader",
    "This video has been removed for violating YouTube's policy",
    "This video is no longer available because the YouTube account has been terminated",
    "This video is available to this channel's members-only. Join this channel to get access",
    "Join this channel to get access to members-only content",
])
def test_is_unavailable_error_true_for_video_specific_problems(msg):
    assert media.is_unavailable_error(msg)
    assert media.is_unavailable_error(media.MediaError(msg))


@pytest.mark.parametrize("msg", [
    BOT_BLOCK,
    "Sign in to confirm you’re not a bot",
    "download failed: <urlopen error [Errno -3] Temporary failure in name resolution>",
    "download failed: HTTP Error 503: Service Unavailable",
    "yt-dlp timed out",
    "ffmpeg failed: Output file is empty, nothing was encoded (check -ss / -t / -frames parameters)",
    "ffmpeg failed: Error: this filter is not available",
    "ffprobe could not read abc.v2.opus",
    "",
])
def test_is_unavailable_error_false_for_other_errors(msg):
    assert not media.is_unavailable_error(msg)
    assert not media.is_unavailable_error(media.MediaError(msg))


# ---------------------------------------------------------------- youtube.find_alternates


def _video(vid, title, channel, duration, privacy="public", blocked=None, live="none"):
    content = {"duration": duration}
    if blocked is not None:
        content["regionRestriction"] = {"blocked": blocked}
    return {"id": vid, "snippet": {"title": title, "channelTitle": channel, "liveBroadcastContent": live},
            "contentDetails": content, "status": {"privacyStatus": privacy}}


def test_find_alternates_filters_scores_and_orders(monkeypatch):
    calls = []
    videos = [
        _video("orig0000001", "Underneath the Tree", "Kelly Clarkson - Topic", "PT3M48S"),
        _video("vevo0000001", "Kelly Clarkson - Underneath the Tree (Official Video)", "KellyClarksonVEVO", "PT3M50S"),
        _video("blocked0001", "Underneath the Tree", "Kelly Clarkson - Topic", "PT3M48S",
               blocked=[f"C{i}" for i in range(249)]),
        _video("unlisted001", "Underneath the Tree", "Kelly Clarkson - Topic", "PT3M48S", privacy="unlisted"),
        _video("live0000001", "Underneath the Tree", "Kelly Clarkson - Topic", "PT3M48S", live="live"),
        _video("lowscore001", "Some other song", "Random Channel", "PT3M48S"),
        _video("cover000001", "Kelly Clarkson - Underneath the Tree cover", "Fan", "PT6M10S"),
        _video("topic000001", "Underneath the Tree", "Kelly Clarkson - Topic", "PT3M49S",
               blocked=["CN", "KP"]),  # blocked in a couple of countries only: still fine
    ]

    async def fake_api(path, **params):
        calls.append((path, params))
        if path == "search":
            ids = [v["id"] for v in videos]
            return {"items": [{"id": {"videoId": i}} for i in ids + ids[:2]]}
        return {"items": videos}

    monkeypatch.setattr(youtube, "_use_api", lambda: True)
    monkeypatch.setattr(youtube, "_api", fake_api)

    out = asyncio.run(youtube.find_alternates("Kelly Clarkson", "Underneath the Tree",
                                              exclude_id="orig0000001", duration_hint=228.0))

    assert [t["video_id"] for t in out] == ["topic000001", "vevo0000001"]
    assert all(t["artist"] == "Kelly Clarkson" and t["title"] == "Underneath the Tree" for t in out)
    assert out[0]["duration"] == 229.0 and out[0]["thumbnail"] == youtube.thumb("topic000001")
    search = next(p for path, p in calls if path == "search")
    assert search["q"] == "Kelly Clarkson - Underneath the Tree"
    assert next(p for path, p in calls if path == "videos")["part"] == "snippet,contentDetails,status"

    limited = asyncio.run(youtube.find_alternates("Kelly Clarkson", "Underneath the Tree", limit=1))
    assert [t["video_id"] for t in limited] == ["orig0000001"]  # no exclude_id: the best one comes first


def test_find_alternates_falls_back_to_ytdlp_and_dedupes(monkeypatch):
    queries = []

    async def quota(path, **params):
        raise youtube.QuotaExceeded()

    def flat(url):
        queries.append(url)
        good = {"id": "good0000001", "title": "Alan Walker - Eroina", "channel": "Alan Walker", "duration": 200}
        return {"entries": [
            {"id": "orig0000001", "title": "Eroina", "channel": "Alan Walker - Topic", "duration": 200},
            good, dict(good),
            {"id": "live0000001", "title": "Alan Walker - Eroina", "channel": "Alan Walker", "is_live": True},
            {"id": "junk0000001", "title": "Something else", "channel": "Nobody", "duration": 200},
            None,
        ]}

    monkeypatch.setattr(youtube, "_use_api", lambda: True)
    monkeypatch.setattr(youtube, "_api", quota)
    monkeypatch.setattr(youtube, "_ytdlp_flat", flat)

    out = asyncio.run(youtube.find_alternates("Alan Walker", "Eroina", exclude_id="orig0000001"))

    assert queries == ["ytsearch8:Alan Walker - Eroina"]
    assert [t["video_id"] for t in out] == ["good0000001"]


def test_find_alternates_returns_empty_when_search_fails(monkeypatch):
    def flat(url):
        raise RuntimeError("boom")

    monkeypatch.setattr(youtube, "_use_api", lambda: False)
    monkeypatch.setattr(youtube, "_ytdlp_flat", flat)

    assert asyncio.run(youtube.find_alternates("A", "B")) == []


# ---------------------------------------------------------------- showbuilder._download_all


def _track(vid="orig_01", artist="Artist", title="Song"):
    return {"video_id": vid, "title": title, "artist": artist, "duration": 200.0, "thumbnail": "", "source": "playlist"}


def _install_media(monkeypatch, failing: dict[str, str], alternates: dict[str, list[str]] | None = None):
    """ensure_track fails with the given message for ids in ``failing``; find_alternates is recorded."""
    ensure_calls: list[str] = []
    alt_calls: list[dict] = []

    async def fake_ensure(video_id):
        ensure_calls.append(video_id)
        if video_id in failing:
            raise media.MediaError(failing[video_id])
        return config.AUDIO_DIR / f"{video_id}.opus", 200.0

    async def fake_alternates(artist, title, exclude_id="", duration_hint=0.0, limit=4):
        alt_calls.append({"artist": artist, "title": title, "exclude_id": exclude_id, "duration_hint": duration_hint})
        return [{**_track(v, artist, title), "source": "related"} for v in (alternates or {}).get(exclude_id, [])]

    monkeypatch.setattr(showbuilder, "ensure_track", fake_ensure)
    monkeypatch.setattr(showbuilder.youtube, "find_alternates", fake_alternates)
    return ensure_calls, alt_calls


def _download(tracks, **kw):
    return asyncio.run(showbuilder._download_all(tracks, lambda *a: None, "x", 0, len(tracks), **kw))


def test_download_all_uses_alternate_and_keeps_original_id(monkeypatch):
    ensure_calls, alt_calls = _install_media(
        monkeypatch, {"orig_01": UNAVAILABLE, "alt_bad": UNAVAILABLE}, {"orig_01": ["alt_bad", "alt_ok"]}
    )

    out = _download([_track("orig_01", "Kelly Clarkson", "Underneath the Tree")], fallback_search=True)

    assert len(out) == 1
    assert out[0]["video_id"] == "orig_01" and out[0]["audio_video_id"] == "alt_ok"
    assert out[0]["file"].endswith("alt_ok.opus") and out[0]["duration"] == 200.0
    assert ensure_calls == ["orig_01", "alt_bad", "alt_ok"]
    assert alt_calls == [{"artist": "Kelly Clarkson", "title": "Underneath the Tree",
                          "exclude_id": "orig_01", "duration_hint": 200.0}]


def test_download_all_without_fallback_skips_unavailable(monkeypatch):
    _, alt_calls = _install_media(monkeypatch, {"orig_01": UNAVAILABLE}, {"orig_01": ["alt_ok"]})

    assert _download([_track("orig_01")]) == []
    assert alt_calls == []


def test_download_all_returns_none_when_no_alternate_works(monkeypatch):
    ensure_calls, alt_calls = _install_media(
        monkeypatch, {"orig_01": UNAVAILABLE, "alt_1": UNAVAILABLE}, {"orig_01": ["alt_1"]}
    )

    out = _download([_track("orig_01"), _track("orig_02")], fallback_search=True)

    assert [t["video_id"] for t in out] == ["orig_02"] and "audio_video_id" not in out[0]
    assert len(alt_calls) == 1
    assert sorted(ensure_calls) == ["alt_1", "orig_01", "orig_02"]


@pytest.mark.parametrize("msg", [BOT_BLOCK, "download failed: HTTP Error 503", "ffmpeg failed: oops"])
def test_bot_block_and_other_errors_do_not_search_for_alternates(monkeypatch, msg):
    _, alt_calls = _install_media(monkeypatch, {"orig_01": msg}, {"orig_01": ["alt_ok"]})

    assert _download([_track("orig_01")], fallback_search=True) == []
    assert alt_calls == []


def test_download_all_alternate_cache(monkeypatch):
    store: dict = {}
    get_calls: list[tuple] = []

    async def fake_get(kind, key, max_age_days=60):
        get_calls.append((kind, key, max_age_days))
        return store.get((kind, key))

    async def fake_set(kind, key, value):
        store[(kind, key)] = value

    monkeypatch.setattr(db, "pool", object())
    monkeypatch.setattr(db, "cache_get", fake_get)
    monkeypatch.setattr(db, "cache_set", fake_set)
    ensure_calls, alt_calls = _install_media(monkeypatch, {"orig_01": UNAVAILABLE}, {"orig_01": ["alt_ok", "alt_2"]})

    first = _download([_track("orig_01")], fallback_search=True)
    assert first[0]["audio_video_id"] == "alt_ok" and first[0]["video_id"] == "orig_01"
    assert store == {("ytalt", "orig_01"): {"video_id": "alt_ok"}}
    assert get_calls == [("ytalt", "orig_01", 120)]

    ensure_calls.clear()
    second = _download([_track("orig_01")], fallback_search=True)  # served from the cache: no new search
    assert second[0]["audio_video_id"] == "alt_ok"
    assert ensure_calls == ["alt_ok"]
    assert len(alt_calls) == 1

    # A cached alternate that stopped working is skipped; a fresh one is found and stored.
    store[("ytalt", "orig_01")] = {"video_id": "alt_dead"}
    monkeypatch.setattr(showbuilder, "ensure_track", _failing_wrapper(showbuilder.ensure_track, {"alt_dead"}))
    ensure_calls.clear()
    third = _download([_track("orig_01")], fallback_search=True)
    assert third[0]["audio_video_id"] == "alt_ok"
    assert store[("ytalt", "orig_01")] == {"video_id": "alt_ok"}
    assert ensure_calls == ["orig_01", "alt_ok"]  # alt_dead failed first (inside the wrapper)
    assert len(alt_calls) == 2


def _failing_wrapper(inner, dead: set[str]):
    async def wrapped(video_id):
        if video_id in dead:
            raise media.MediaError(UNAVAILABLE)
        return await inner(video_id)

    return wrapped


# ---------------------------------------------------------------- build_show


def _playlist(pid, name, n, prefix):
    tracks = [{"video_id": f"{prefix}_{i:02d}", "title": f"Song {prefix} {i}", "artist": f"Artist {prefix} {i}",
               "duration": 200.0, "thumbnail": "", "source": "playlist"} for i in range(n)]
    return {"id": pid, "name": name, "author": "T", "thumbnail": "", "tracks": tracks, "skipped": 0,
            "duration": 200.0 * n}


def _build(monkeypatch, *, main, extra=None, played=None, failing=None, alternates=None, fail_msg=UNAVAILABLE):
    played = played or {}
    failing = failing or set()
    alt_calls: list[str] = []

    async def fake_fetch(url_or_id):
        pid = youtube.parse_playlist_id(url_or_id)
        for pl in (main, extra):
            if pl and pl["id"] == pid:
                return pl
        raise youtube.PlaylistError(f"Unknown {pid}")

    async def noop(*a, **k):
        return None

    async def fake_queued(limit=20):
        return []

    async def fake_last_played(video_ids):
        return {v: played[v] for v in video_ids if v in played}

    async def fake_recent(days, before=None):
        return {v for v, ts in played.items() if ts > before.timestamp() - days * DAY}

    async def fake_ensure(video_id):
        if video_id in failing:
            raise media.MediaError(fail_msg)
        return config.AUDIO_DIR / f"{video_id}.opus", 200.0

    async def fake_alternates(artist, title, exclude_id="", duration_hint=0.0, limit=4):
        alt_calls.append(exclude_id)
        return [{**_track(v, artist, title), "source": "related"} for v in (alternates or {}).get(exclude_id, [])]

    async def fake_announcement(text, settings):
        return config.TTS_DIR / "ann.opus", 10.0

    async def fake_similar(artist, title, use_lb=True, use_dz=True):
        return [{"artist": f"Rel Artist {k}", "title": f"Rel Song {k}", "duration": 200, "via": "listenbrainz"}
                for k in range(80)]

    async def fake_find_song(artist, title, duration=0):
        k = int(title.rsplit(" ", 1)[1])
        # The first candidates are exactly the alternate uploads used for the playlist songs.
        vid = {0: "alt_main_00", 1: "alt_main_01", 2: "alt_main_02", 3: "alt_extra_00"}.get(k, f"rel_{k:02d}")
        return {"video_id": vid, "title": title, "artist": artist, "duration": 200.0, "thumbnail": "",
                "source": "related"}

    async def fake_mix(video_id):
        return []

    m = showbuilder
    monkeypatch.setattr(m.youtube, "fetch_playlist", fake_fetch)
    monkeypatch.setattr(m.youtube, "find_alternates", fake_alternates)
    monkeypatch.setattr(m.youtube, "find_song", fake_find_song)
    monkeypatch.setattr(m.youtube, "youtube_mix", fake_mix)
    monkeypatch.setattr(m.recommend, "similar", fake_similar)
    for name in ("update_show", "refresh_fixed_playlist_name", "refresh_extra_playlist_metadata"):
        monkeypatch.setattr(m.db, name, noop)
    monkeypatch.setattr(m.db, "last_played", fake_last_played)
    monkeypatch.setattr(m.db, "recently_played_ids", fake_recent)
    monkeypatch.setattr(m.db, "queued_requests", fake_queued)
    monkeypatch.setattr(m, "ensure_track", fake_ensure)
    monkeypatch.setattr(m.tts, "render_announcement", fake_announcement)
    monkeypatch.setattr(m.tts, "custom_jingles", lambda: [])

    show = {"id": "2026-12-20-sunday", "day": "sunday", "scheduled_start": SHOW_START, "duration_min": 120}
    extras = []
    if extra:
        extras = [{"url": f"https://music.youtube.com/playlist?list={extra['id']}", "playlist_id": extra["id"],
                   "name": extra["name"], "share_pct": 20}]
    day_cfg = {**db.DEFAULT_DAY, "source": "fixed", "long_playlist": "rotate", "sections": 3, "favorites_min": 0,
               "playlist_url": f"https://music.youtube.com/playlist?list={main['id']}", "extra_playlists": extras}
    settings = {**db.DEFAULT_SETTINGS, "jingle_every": 0, "no_repeat_days": 30,
                "related_listenbrainz": True, "related_deezer": False, "related_youtube_mix": "off"}
    tl = asyncio.run(showbuilder.build_show(show, day_cfg, settings, {**db.DEFAULT_DAYS, "sunday": day_cfg}, [],
                                            lambda *a: None))
    return tl, alt_calls


def test_build_show_plays_alternates_for_unavailable_tracks(monkeypatch):
    main = _playlist("PLmain0000001", "Main", 50, "main")
    extra = _playlist("PLext00000001", "Bonus", 10, "extra")
    recent = START_TS - 5 * DAY
    # Only main_00..02 and extra_00 are eligible; all four are unavailable on this server.
    played = {f"main_{i:02d}": recent for i in range(3, 50)} | {f"extra_{i:02d}": recent for i in range(1, 10)}
    eligible = ["main_00", "main_01", "main_02", "extra_00"]
    alternates = {"main_00": ["alt_main_00"], "main_01": ["alt_main_01"], "main_02": ["alt_main_02"],
                  "extra_00": ["alt_extra_00"]}

    tl, alt_calls = _build(monkeypatch, main=main, extra=extra, played=played, failing=set(eligible),
                           alternates=alternates)

    assert sorted(alt_calls) == sorted(eligible)
    items = [it for it in tl["items"] if it["type"] == "track"]
    ids = [it["video_id"] for it in items]
    assert len(ids) == len(set(ids))
    # Original ids stay in the timeline (history, no-repeat and likes stay bound to them) ...
    main_ids = [it["video_id"] for it in items if it["source"] == "playlist"]
    assert main_ids == ["main_00", "main_01", "main_02"]
    assert [it["video_id"] for it in items if it["source"] == "extra"] == ["extra_00"]
    # ... while the audio comes from the alternate uploads.
    files = {it["video_id"]: it["file"] for it in items}
    assert files["main_00"].endswith("alt_main_00.opus") and files["extra_00"].endswith("alt_extra_00.opus")
    # The alternate uploads were offered as related songs and rejected as already used.
    assert not any(v.startswith("alt_") for v in ids)
    assert any(v.startswith("rel_") for v in ids)
    assert not any("could not be downloaded" in w or "No playlist songs available" in w for w in tl["warnings"])
    assert tl["playlist"]["track_count"] == 3
    assert tl["extra_playlists"][0]["track_count"] == 1


def test_build_show_all_downloads_fail_warns_once(monkeypatch):
    main = _playlist("PLmain0000001", "Main", 5, "main")
    failing = {t["video_id"] for t in main["tracks"]}

    tl, alt_calls = _build(monkeypatch, main=main, failing=failing)

    assert len(alt_calls) == 5  # tried, none found
    ids = [it["video_id"] for it in tl["items"] if it["type"] == "track"]
    assert ids and not any(v.startswith("main_") for v in ids)
    assert tl["warnings"].count("None of the playlist songs could be downloaded: the show is filled with related songs.") == 1
    assert not any("No playlist songs available" in w for w in tl["warnings"])


def test_build_show_all_recent_still_warns_no_playlist_songs(monkeypatch):
    main = _playlist("PLmain0000001", "Main", 5, "main")
    played = {t["video_id"]: START_TS - 2 * DAY for t in main["tracks"]}

    tl, alt_calls = _build(monkeypatch, main=main, played=played)

    assert alt_calls == []
    assert sum("No playlist songs available" in w for w in tl["warnings"]) == 1
    assert not any("None of the playlist songs could be downloaded" in w for w in tl["warnings"])


def test_build_show_bot_block_does_not_search_alternates(monkeypatch):
    main = _playlist("PLmain0000001", "Main", 5, "main")

    tl, alt_calls = _build(monkeypatch, main=main, failing={"main_00"}, alternates={"main_00": ["alt_main_00"]},
                           fail_msg=BOT_BLOCK)

    assert alt_calls == []
    assert "main_00" not in [it["video_id"] for it in tl["items"] if it["type"] == "track"]
    assert any("1 playlist song(s) could not be downloaded." in w for w in tl["warnings"])
