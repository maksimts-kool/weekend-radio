from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from app import favorites, telegram

TZ = ZoneInfo("Europe/Tallinn")
NOW = datetime(2026, 12, 4, 17, 0, tzinfo=TZ)
SETTINGS = {"favorites_min_likes": 2, "favorites_rest_days": 6}


def song(i, likes, dur=200.0, artist=None, aired_days_ago=None, hidden=False):
    return {
        "video_id": f"vid{i:05d}", "title": f"Song {i}", "artist": artist or f"Artist {i}", "thumbnail": "",
        "duration": dur, "likes": likes, "hidden": hidden,
        "last_aired": (NOW - timedelta(days=aired_days_ago)).isoformat() if aired_days_ago is not None else None,
    }


def test_annotate_statuses():
    ranked = favorites.annotate([
        song(1, 9), song(2, 8, hidden=True), song(3, 1), song(4, 7, aired_days_ago=2), song(5, 6, aired_days_ago=10),
    ], SETTINGS, NOW)
    assert [r["status"] for r in ranked] == ["ready", "excluded", "few_likes", "resting", "ready"]
    assert ranked[3]["rest_until"] == (NOW + timedelta(days=4)).isoformat()
    assert ranked[0]["rest_until"] is None


def test_no_rest_days_means_always_ready():
    ranked = favorites.annotate([song(1, 5, aired_days_ago=0)], {**SETTINGS, "favorites_rest_days": 0}, NOW)
    assert ranked[0]["status"] == "ready"


def test_pick_countdown_plays_most_liked_last():
    ranked = favorites.annotate([song(i, 20 - i) for i in range(1, 10)], SETTINGS, NOW)
    picks = favorites.pick(ranked, 800, order="countdown")
    assert [p["rank"] for p in picks] == [4, 3, 2, 1]
    assert picks[-1]["video_id"] == "vid00001"  # the most liked song closes the show
    assert all(p["source"] == "favorites" for p in picks)
    top = favorites.pick(ranked, 800, order="top")
    assert [p["video_id"] for p in top] == [p["video_id"] for p in reversed(picks)]


def test_pick_skips_songs_that_are_not_ready_and_limits_artists():
    ranked = favorites.annotate([
        song(1, 9, artist="Same"), song(2, 8, artist="Same"), song(3, 7, artist="Same"),
        song(4, 6, aired_days_ago=1), song(5, 1), song(6, 5),
    ], SETTINGS, NOW)
    picks = favorites.pick(ranked, 2000, max_per_artist=2)
    assert sorted(p["video_id"] for p in picks) == ["vid00001", "vid00002", "vid00006"]


def test_pick_nothing_ready():
    ranked = favorites.annotate([song(1, 1), song(2, 1)], SETTINGS, NOW)
    assert favorites.pick(ranked, 900) == []


def test_telegram_marks_favorites():
    item = {"type": "track", "title": "Hit", "artist": "Band", "duration": 200, "source": "favorites", "rank": 1,
            "video_id": "vid00001"}
    view = telegram.view_song("Radio", NOW.date(), {"name": "PL"}, item, None)
    assert "Любимое слушателей" in view["caption"] and "№1" in view["caption"]
    intro = telegram.view_intro("Radio", NOW.date(), {"name": "PL"}, [item], False, favorites=True)
    assert "самые любимые" in intro["caption"] and "❤️" in intro["caption"]
