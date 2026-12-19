from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import announce, planner, rotation
from app.schedule import occurrences

TZ = ZoneInfo("Europe/Tallinn")


def tracks(n, dur=200.0, prefix="p", artist=None):
    return [
        {"video_id": f"{prefix}{i}", "title": f"Song {prefix}{i}", "artist": artist or f"Artist {prefix}{i}", "duration": dur}
        for i in range(n)
    ]


# ------------------------------------------------------------------ 2-month rotation

LIB = [
    {"period": "2026-11", "url": "u-novdec", "name": "best november-december"},
    {"period": "2026-09", "url": "u-sepoct", "name": "best september-october"},
    {"period": "2026-07", "url": "u-julaug", "name": "best july-august"},
]


def test_period_keys():
    assert rotation.key_for(date(2026, 12, 2)) == "2026-11"
    assert rotation.key_for(date(2027, 1, 1)) == "2027-01"
    assert rotation.key_for(date(2026, 8, 31)) == "2026-07"
    assert rotation.shift("2026-11", 1) == "2027-01"
    assert rotation.shift("2027-01", -1) == "2026-11"
    assert rotation.shift("2026-11", -2) == "2026-07"
    assert rotation.label("2026-11") == "Nov–Dec 2026"
    assert rotation.spoken("2026-09") == "сентябрь и октябрь"


def test_rotation_now():
    when = date(2026, 12, 4)
    fri = rotation.resolve({"rotation_offset": 0}, LIB, when)
    sat = rotation.resolve({"rotation_offset": 1}, LIB, when)
    sun = rotation.resolve({"rotation_offset": 2}, LIB, when)
    assert (fri["url"], sat["url"], sun["url"]) == ("u-novdec", "u-sepoct", "u-julaug")
    assert fri["note"] is None and sun["note"] is None


def test_rotation_new_year_before_and_after_adding_playlist():
    jan = date(2027, 1, 8)
    # Jan–Feb not added yet: keep the old order, with a note on Friday
    fri = rotation.resolve({"rotation_offset": 0}, LIB, jan)
    assert fri["url"] == "u-novdec" and "Jan–Feb 2027" in fri["note"]
    # Added: everything moves one day back
    lib = LIB + [{"period": "2027-01", "url": "u-janfeb", "name": "jan-feb"}]
    got = [rotation.resolve({"rotation_offset": k}, lib, jan)["url"] for k in range(3)]
    assert got == ["u-janfeb", "u-novdec", "u-sepoct"]


def test_rotation_ignores_future_periods_and_fixed_source():
    lib = LIB + [{"period": "2027-01", "url": "u-janfeb"}]
    assert rotation.resolve({"rotation_offset": 0}, lib, date(2026, 12, 4))["url"] == "u-novdec"
    fixed = rotation.resolve({"source": "fixed", "playlist_url": "x"}, LIB, date(2026, 12, 4))
    assert fixed["url"] == "x"
    assert rotation.resolve({"rotation_offset": 5}, LIB, date(2026, 12, 4)) is None


# ------------------------------------------------------------------ sections

def test_split_even_balances_and_keeps_order():
    items = tracks(10, 100) + tracks(2, 500, prefix="long")
    chunks = planner.split_even(items, 3)
    assert len(chunks) == 3
    assert [t for c in chunks for t in c] == items
    totals = [planner.total_duration(c) for c in chunks]
    assert max(totals) - min(totals) <= 500


def test_split_even_more_chunks_than_items():
    chunks = planner.split_even(tracks(2), 5)
    assert len(chunks) == 2 and all(chunks)


def test_section_plan_modes():
    mixed = planner.section_plan(6118, 32, 7200, 3)  # Nov–Dec playlist: 1h42m
    assert mixed["mode"] == "mixed" and mixed["n"] == 3
    assert 900 < mixed["related_total"] < 1100
    assert planner.section_plan(7150, 40, 7200, 3)["mode"] == "playlist_only"
    # With an additional playlist filling 30 min (1800s) across 3 blocks, related shrinks accordingly.
    with_extra = planner.section_plan(3600, 20, 7200, 3, extra_total=1800, extra_blocks=3)
    assert with_extra["mode"] == "mixed" and 1600 < with_extra["related_total"] < 1700
    full_extra = planner.section_plan(5400, 30, 7200, 3, extra_total=1800, extra_blocks=3)
    assert full_extra["mode"] == "playlist_only"


def test_extra_budgets_and_scaling():
    budgets, scaled = planner.extra_budgets([20, 15], total_target=7200, main_target=6300)
    assert not scaled
    assert budgets == [1440.0, 1080.0]
    # When favorites leave only 3600s and extra asks for 80% of 7200 (5760s), cap at 90% of main_target (3240s).
    budgets, scaled = planner.extra_budgets([50, 30], total_target=7200, main_target=3600)
    assert scaled
    assert abs(sum(budgets) - 3240.0) < 1e-6
    assert abs(budgets[0] / budgets[1] - 50 / 30) < 1e-6


def test_distribute_chunks_spreads_evenly():
    c = [[t] for t in tracks(3, prefix="e")]
    assert planner.distribute_chunks(c, 3) == c
    assert planner.distribute_chunks(c[:1], 3) == [None, c[0], None]
    assert planner.distribute_chunks(c[:2], 3) == [c[0], None, c[1]]
    assert planner.distribute_chunks([], 3) == [None, None, None]


# ------------------------------------------------------------------ related fill

def test_fill_related_hits_target_without_duplicates():
    pool = tracks(30, 210, prefix="r") + tracks(5, 150, prefix="short")
    used = {planner.norm_key(pool[0])}
    picked = planner.fill_related(pool, 1500, used, max_per_artist=2)
    total = planner.total_duration(picked)
    assert abs(total - 1500) <= 120
    assert pool[0] not in picked
    assert len({t["video_id"] for t in picked}) == len(picked)


def test_fill_related_artist_limit():
    pool = tracks(10, 200, prefix="same", artist="Same Artist")
    picked = planner.fill_related(pool, 2000, set(), max_per_artist=2)
    assert len(picked) == 2


def test_norm_key_matches_video_and_audio_versions():
    a = {"title": "I Love You So (Official Video)", "artist": "The Walters"}
    b = {"title": "I Love You So", "artist": "The Walters, Someone"}
    assert planner.norm_key(a) == planner.norm_key(b)


# ------------------------------------------------------------------ song rotation for long playlists

def test_pick_rotation_first_time_takes_playlist_order():
    items = tracks(66, 196)  # ~3.6 h like Sep–Oct
    picked = planner.pick_rotation(items, 7140, {})
    assert picked == items[: len(picked)]
    assert abs(planner.total_duration(picked) - 7140) <= 200


def test_pick_rotation_prefers_never_or_least_recently_played():
    items = tracks(66, 196)
    first = planner.pick_rotation(items, 7140, {})
    history = {t["video_id"]: 1000.0 for t in first}
    second = planner.pick_rotation(items, 7140, history)
    unplayed = [t for t in items if t["video_id"] not in history]
    # every song that has never aired gets in before any repeat
    assert all(t in second for t in unplayed)
    assert [items.index(t) for t in second] == sorted(items.index(t) for t in second)
    # after two shows every song has aired at least once
    assert {t["video_id"] for t in first + second} == {t["video_id"] for t in items}


# ------------------------------------------------------------------ schedule + speech

def test_occurrences_next_friday():
    days = {
        "friday": {"enabled": True, "start_time": "20:00", "duration_min": 120},
        "saturday": {"enabled": True, "start_time": "20:00", "duration_min": 120},
        "sunday": {"enabled": False, "start_time": "18:00", "duration_min": 120},
    }
    now = datetime(2026, 12, 2, 12, 0, tzinfo=TZ)  # Wednesday
    occ = [o for o in occurrences(days, now) if o.end > now]
    assert occ[0].day == "friday" and occ[0].start == datetime(2026, 12, 4, 20, 0, tzinfo=TZ)
    assert occ[1].day == "saturday"
    assert all(o.day != "sunday" for o in occ)


def test_announce_helpers_russian():
    assert announce.duration_words(120) == "два часа"
    assert announce.duration_words(90) == "полтора часа"
    assert announce.duration_words(60) == "час"
    assert announce.duration_words(150) == "два с половиной часа"
    assert announce.duration_words(8) == "8 минут"
    assert announce.duration_words(22) == "20 минут"
    assert announce.plural(1, ("минута", "минуты", "минут")) == "минута"
    assert announce.plural(3, ("минута", "минуты", "минут")) == "минуты"
    assert announce.plural(11, ("минута", "минуты", "минут")) == "минут"
    assert announce.plural(21, ("минута", "минуты", "минут")) == "минута"
    fri = datetime(2026, 12, 4, 20, 0, tzinfo=TZ)
    assert announce.greeting(fri) == "Добрый вечер"
    assert announce.weekday(fri) == "пятница" and announce.weekday_on(fri) == "в пятницу"
    assert announce.spoken_time(fri) == "в 8 вечера"
    assert announce.spoken_time(datetime(2026, 12, 6, 18, 30, tzinfo=TZ)) == "в 6 30 вечера"
    assert announce.clean_title("Song (Official Music Video)") == "Song"
    assert announce.clean_title("Iris (original mix)") == "Iris"
    assert announce.clean_title("Talk to Me (feat. Tyla, Nile Rodgers)") == "Talk to Me"
    assert announce.clean_title("(Untitled)") == "(Untitled)"  # never speak an empty title
    assert announce.join_names(["A", "B", "A", "C, D"]) == "A, B и C"
    text = announce.render("Привет, {station}, {missing}это {first_title}.", {"station": "SBA", "first_title": "X"}, "s")
    assert text == "Привет, SBA, это X."


def test_jingle_backing_fits_the_voice():
    from app import sound

    data = sound.jingle_backing(voice_seconds=2.5, hit=1.3, seed=3)
    assert data.shape[1] == 2
    assert abs(len(data) / sound.SR - (1.3 + 2.5 + 2.6)) < 0.05
    assert 0.5 < abs(data).max() <= 0.81
    loop = sound.bed(bars=8)
    assert abs(len(loop) / sound.SR - 8 * sound.BAR) < 0.01


def test_find_hook_finds_the_loud_chorus():
    import numpy as np

    from app import sound

    sr = 1000
    quiet, loud = np.full(sr, 500, dtype="<i2"), np.full(sr, 9000, dtype="<i2")
    # 0-30 s verse, 30-40 s chorus, 40-70 s verse, 70-80 s chorus, 80-100 s outro
    song = np.concatenate([quiet] * 30 + [loud] * 10 + [quiet] * 30 + [loud] * 10 + [quiet] * 20)
    hook = sound.find_hook(song, sr, window=8.0)
    assert hook in (30.0, 70.0) or 29.0 <= hook <= 31.0 or 69.0 <= hook <= 71.0


def test_jingle_sfx_is_effects_only_and_fits():
    from app import sound

    fx = sound.jingle_sfx(voice_seconds=3.0, hit=1.3, seed=2)
    assert abs(len(fx) / sound.SR - (1.3 + 3.0 + 2.2)) < 0.05


# ------------------------------------------------------------------ no-repeat filter

def test_filter_recent_excludes_songs_played_at_or_after_cutoff():
    items = tracks(5)
    played = {"p0": 1000.0, "p1": 500.0, "p2": 999.9, "p3": 2000.0}  # p4 never aired
    eligible, skipped = planner.filter_recent(items, played, cutoff=1000.0)
    assert [t["video_id"] for t in eligible] == ["p1", "p2", "p4"]  # order kept
    assert skipped == 2  # p0 is exactly at the cutoff, p3 is after it


def test_filter_recent_off_when_cutoff_is_zero():
    items = tracks(3)
    eligible, skipped = planner.filter_recent(items, {"p0": 5e9, "p1": 5e9}, cutoff=0.0)
    assert eligible == items and skipped == 0


def test_filter_recent_all_recent_and_empty():
    items = tracks(3)
    eligible, skipped = planner.filter_recent(items, {t["video_id"]: 10.0 for t in items}, cutoff=5.0)
    assert eligible == [] and skipped == 3
    assert planner.filter_recent([], {}, cutoff=5.0) == ([], 0)
