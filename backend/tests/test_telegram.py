from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import telegram

TZ = ZoneInfo("Europe/Tallinn")
FRI = datetime(2026, 12, 4, 20, 0, tzinfo=TZ)
PLAYLIST = {"name": "Best <of> 2026", "period": "2026-11", "thumbnail": "https://img/pl.jpg"}


def song(i, source="playlist", **kw):
    return {"type": "track", "section": 0, "source": source, "title": f"Song {i}", "artist": f"Artist {i}",
            "duration": 215, "thumbnail": f"https://img/{i}.jpg", **kw}


def test_day_and_period_words():
    assert telegram.day_line(date(2026, 12, 4)) == "Пятница, 4 декабря"
    assert telegram.mmss(215) == "3:35"


def test_announce_has_no_songs_and_escapes_html():
    v = telegram.view_announce("SBA", FRI, 120, PLAYLIST)
    assert v["state"] == "announce" and v["photo"] == "https://img/pl.jpg"
    assert "начало в 20:00" in v["caption"] and "Два часа" in v["caption"]
    assert "Best &lt;of&gt; 2026" in v["caption"]
    assert "Далее" not in v["caption"]


def test_intro_lists_queue_and_fits_caption_limit():
    queue = [song(i, title="T" * 200, artist="A" * 200) for i in range(10)]
    v = telegram.view_intro("SBA", date(2026, 12, 4), PLAYLIST, queue, mixed=True)
    assert v["state"] == "intro" and "<blockquote expandable>1. " in v["caption"]
    assert len(v["caption"]) <= telegram.CAPTION_LIMIT
    assert "\n\n\n" not in v["caption"]


def test_queue_collapses_when_long():
    short = telegram.view_intro("SBA", date(2026, 12, 4), PLAYLIST, [song(i) for i in range(3)], mixed=False)
    long = telegram.view_intro("SBA", date(2026, 12, 4), PLAYLIST, [song(i) for i in range(5)], mixed=False)
    assert "<blockquote>" in short["caption"] and "<blockquote expandable>" in long["caption"]


def test_song_links_to_youtube_music_and_gets_a_button():
    v = telegram.view_song("SBA", date(2026, 12, 4), PLAYLIST, song(1, video_id="abc_123", title='AC/DC "Live"'), None)
    assert '<a href="https://music.youtube.com/watch?v=abc_123"><b>AC/DC "Live"</b></a>' in v["caption"]
    cfg = {**telegram.DEFAULT_CONFIG, "site_url": "https://radio.example.com"}
    rows = telegram.markup(cfg, v, likes=False)["inline_keyboard"]
    assert rows[0][0]["url"] == "https://radio.example.com" and rows[1][0]["url"].endswith("abc_123")
    assert len(telegram.markup({**cfg, "song_button": False}, v, likes=False)["inline_keyboard"]) == 1
    assert telegram.markup({**telegram.DEFAULT_CONFIG}, {"state": "ended"}) is None


def test_song_says_where_it_comes_from_without_queue():
    v = telegram.view_song("SBA", date(2026, 12, 4), PLAYLIST, song(1), None)
    assert v["photo"] == "https://img/1.jpg" and "Из плейлиста «Best &lt;of&gt; 2026»" in v["caption"]
    assert "Далее" not in v["caption"]
    rel = telegram.view_song("SBA", date(2026, 12, 4), PLAYLIST, song(2, "related"), {"seeds": ["Muse", "Placebo"]})
    assert "Похожий трек · в духе: Muse и Placebo" in rel["caption"]
    extra = telegram.view_song(
        "SBA", date(2026, 12, 4), PLAYLIST, song(3, "extra", playlist_name="Synthwave Mix"), None
    )
    assert "Доп. плейлист «Synthwave Mix»" in extra["caption"]


def test_announce_and_intro_include_extra_playlists():
    extras = [{"name": "Night Drive", "share_pct": 25}]
    ann = telegram.view_announce("SBA", FRI, 120, PLAYLIST, extras)
    assert "Доп. плейлист: «Night Drive» (25%)" in ann["caption"]
    intro = telegram.view_intro("SBA", date(2026, 12, 4), PLAYLIST, [song(1, "extra")], mixed=False, extra_playlists=extras)
    assert "Доп. плейлист: «Night Drive» (25%)" in intro["caption"]
    assert "🎶" in intro["caption"]


def test_ended_counts_songs_and_names_next_show():
    v = telegram.view_ended("SBA", date(2026, 12, 4), 21, datetime(2026, 12, 5, 20, 0, tzinfo=TZ))
    assert "Прозвучал 21 трек" not in v["caption"] and "Прозвучало 21 трек." in v["caption"]
    assert "суббота, 5 декабря, в 20:00" in v["caption"]


def test_public_config_hides_token():
    cfg = telegram.public_config({**telegram.DEFAULT_CONFIG, "token": "123456:ABCDEFGHIJKLMNOPQRSTUVWXyz"})
    assert "token" not in cfg and cfg["token_set"] and cfg["token_hint"] == "123456:…WXyz"


def test_song_near_its_end_adds_whats_next():
    queue = [song(i) for i in range(2, 5)]
    v = telegram.view_song("SBA", date(2026, 12, 4), PLAYLIST, song(1), None, up_next=queue)
    assert v["state"] == "next" and "Далее в эфире" in v["caption"] and "1. Artist 2 — Song 2" in v["caption"]
    assert "Song 1" in v["caption"]  # still the current song
    plain = telegram.view_song("SBA", date(2026, 12, 4), PLAYLIST, song(1), None, up_next=[])
    assert plain["state"] == "song" and "Далее" not in plain["caption"]


def test_youtube_thumbnails_try_the_largest_size_first():
    assert telegram._sources("https://i.ytimg.com/vi_webp/ab-c_1/hqdefault.webp") == [
        "https://i.ytimg.com/vi/ab-c_1/maxresdefault.jpg",
        "https://i.ytimg.com/vi/ab-c_1/sddefault.jpg",
        "https://i.ytimg.com/vi/ab-c_1/hqdefault.jpg",
    ]
    assert telegram._sources("https://lh3.googleusercontent.com/pic=w544") == ["https://lh3.googleusercontent.com/pic=w544"]


def test_song_like_button_sits_beside_youtube():
    v = telegram.view_song("SBA", date(2026, 12, 4), PLAYLIST, song(1, video_id="abc_123"), None)
    v = {**v, "like": {**v["like"], "count": 4}}
    cfg = {**telegram.DEFAULT_CONFIG, "site_url": "https://radio.example.com"}
    like, yt = telegram.markup(cfg, v, likes=True)["inline_keyboard"][1]
    assert like == {"text": "❤️ Нравится · 4", "callback_data": "like:abc_123"}
    assert yt["text"] == "▶️ YouTube Music" and yt["url"].endswith("abc_123")
    # Not receiving presses, or turned off: no like button, the YouTube one keeps its full label.
    assert telegram.markup(cfg, v, likes=False)["inline_keyboard"][1][0]["text"] == "▶️ Трек на YouTube Music"
    assert len(telegram.markup({**cfg, "like_button": False}, v, likes=True)["inline_keyboard"][1]) == 1
    assert telegram.like_text(0) == "🤍 Нравится"


def test_like_presses_are_received_and_answered(monkeypatch):
    import asyncio

    cfg = {**telegram.DEFAULT_CONFIG, "enabled": True, "token": "1:" + "a" * 30, "chat_id": "-100"}
    calls, likes = [], []
    batches = [[
        {"update_id": 7, "callback_query": {"id": "cq1", "data": "like:abc_123", "from": {"id": 42}}},
        {"update_id": 8, "message": {"chat": {"id": -100, "type": "supergroup", "title": "Fans"}}},
    ]]

    async def fake_call(token, method, data=None, files=None):
        calls.append((method, data))
        if method == "getUpdates":
            if not batches:
                raise asyncio.CancelledError
            return batches.pop(0)
        return True

    async def fake_config():
        return cfg

    async def on_like(video_id, user):
        likes.append((video_id, user["id"]))
        return "❤️ ok"

    monkeypatch.setattr(telegram, "call", fake_call)
    monkeypatch.setattr(telegram, "get_config", fake_config)
    try:
        asyncio.run(telegram.poll_updates(on_like))
    except asyncio.CancelledError:
        pass
    assert likes == [("abc_123", 42)]
    assert ("answerCallbackQuery", {"callback_query_id": "cq1", "text": "❤️ ok"}) in calls
    assert calls[-1][1]["offset"] == 9 and "callback_query" in calls[0][1]["allowed_updates"]
    assert telegram.polling_ok()
    # While polling, the chat list comes from what the poller saw.
    assert asyncio.run(telegram.recent_chats(cfg["token"]))[0]["title"] == "Fans"
    telegram._poll.update(ok=False, bot_username="", token="", error="")


def test_private_start_confirms_login_and_group_start_is_ignored(monkeypatch):
    import asyncio

    cfg = {**telegram.DEFAULT_CONFIG, "enabled": False, "token": "1:" + "b" * 30, "chat_id": ""}
    calls, starts = [], []
    batches = [[
        {"update_id": 20, "message": {"chat": {"id": 555, "type": "private"}, "from": {"id": 555, "first_name": "Max"},
                                      "text": "/start login_abc123"}},
        {"update_id": 21, "message": {"chat": {"id": -100, "type": "supergroup", "title": "Fans"},
                                      "from": {"id": 777}, "text": "/start login_ignored"}},
    ]]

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

    async def on_start(payload, user):
        starts.append((payload, user["id"]))
        return "✅ ok"

    monkeypatch.setattr(telegram, "call", fake_call)
    monkeypatch.setattr(telegram, "get_config", fake_config)
    telegram._poll.update(ok=False, bot_username="", token="", error="")
    try:
        asyncio.run(telegram.poll_updates(on_like, on_start))
    except asyncio.CancelledError:
        pass
    assert starts == [("login_abc123", 555)]
    assert any(m == "sendMessage" and d["chat_id"] == 555 and d["text"] == "✅ ok" for m, d in calls)
    assert telegram.login_ready() and telegram.bot_username() == "sba_radio_bot"
    telegram._poll.update(ok=False, bot_username="", token="", error="")
