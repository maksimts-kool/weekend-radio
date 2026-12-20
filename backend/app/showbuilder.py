"""Builds a ready-to-air show: playlist → sections → related songs → audio → announcements."""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, timedelta
from typing import Callable

from . import announce, config, db, planner, recommend, rotation, tts, youtube
from . import favorites as fav
from .media import MediaError, ensure_track, is_unavailable_error, probe_duration, rel
from .schedule import next_after

log = logging.getLogger("radio.builder")

Progress = Callable[[str, int, int], None]

OFFSET_WORDS = {0: "the current two-month period", 1: "the previous period", 2: "two periods back"}

# Shown on the radio page while an announcement plays.
ANNOUNCEMENT_TITLES = {
    "intro": "Добро пожаловать в эфир",
    "playlist": "Снова плейлист",
    "extra": "Дополнительный плейлист",
    "related": "Дальше: похожие треки",
    "break": "Вы слушаете нас",
    "favorites": "Любимое слушателей",
    "requests": "Заявки слушателей",
    "outro": "До встречи",
    "jingle": "Позывной",
}


class BuildError(Exception):
    pass


async def _download_all(tracks: list[dict], progress: Progress, label: str, done_before: int, total: int,
                        *, fallback_search: bool = False) -> list[dict]:
    """Download tracks concurrently (3 at a time); returns the ones that worked, in order.

    With ``fallback_search``, a track whose video is unavailable (geo-blocked, taken down) is
    downloaded from another upload of the same song. The track keeps its original ``video_id``
    (play history, no-repeat rule and likes stay bound to it); ``audio_video_id`` is the video
    the audio came from.
    """
    counter = {"n": done_before}

    async def one(t: dict) -> dict | None:
        orig_id = t["video_id"]
        cached_alt_id = ""
        try:
            if fallback_search and db.pool is not None:
                cached = await db.cache_get("ytalt", orig_id, max_age_days=120)
                if isinstance(cached, dict) and cached.get("video_id"):
                    cached_alt_id = cached["video_id"]
                    try:
                        path, duration = await ensure_track(cached_alt_id)
                        counter["n"] += 1
                        progress(label, counter["n"], total)
                        return {**t, "file": rel(path), "duration": round(duration, 2), "audio_video_id": cached_alt_id}
                    except MediaError as exc:
                        log.info("Cached alternate %s for %s no longer works: %s", cached_alt_id, orig_id, exc)
            try:
                path, duration = await ensure_track(orig_id)
                result = {**t, "file": rel(path), "duration": round(duration, 2)}
            except MediaError as exc:
                if not (fallback_search and is_unavailable_error(exc) and t.get("artist") and t.get("title")):
                    raise
                result = None
                alts = await youtube.find_alternates(t["artist"], t["title"], exclude_id=orig_id,
                                                     duration_hint=float(t.get("duration") or 0))
                for cand in alts:
                    alt_id = cand["video_id"]
                    if alt_id == cached_alt_id:
                        continue
                    try:
                        path, duration = await ensure_track(alt_id)
                    except MediaError as alt_exc:
                        log.info("Alternate %s for %s failed: %s", alt_id, orig_id, alt_exc)
                        continue
                    log.info("Using alternate video %s for unavailable %s (%s – %s)",
                             alt_id, orig_id, t["artist"], t["title"])
                    if db.pool is not None:
                        await db.cache_set("ytalt", orig_id, {"video_id": alt_id})
                    result = {**t, "file": rel(path), "duration": round(duration, 2), "audio_video_id": alt_id}
                    break
                if result is None:
                    raise
        except MediaError as exc:
            log.warning("Skipping %s – %s: %s", t["artist"], t["title"], exc)
            result = None
        counter["n"] += 1
        progress(label, counter["n"], total)
        return result

    results = await asyncio.gather(*(one(t) for t in tracks))
    return [t for t in results if t]


TRACK_KEYS = ("video_id", "title", "artist", "duration", "thumbnail", "source", "file")


def track_item(t: dict, section: int) -> dict:
    item = {"type": "track", "section": section, "via": t.get("via", ""), **{k: t[k] for k in TRACK_KEYS}}
    if t.get("rank"):  # most favorited: place in tonight's countdown and likes when picked
        item.update(rank=t["rank"], likes=t.get("likes", 0))
    if t.get("playlist_name"):  # additional playlist name
        item["playlist_name"] = t["playlist_name"]
    if t.get("requester"):  # listener song request: who asked for it
        item["requester"] = t["requester"]
    if t.get("request_id"):
        item["request_id"] = t["request_id"]
    return item


async def _favorites(settings: dict, want: float, progress: Progress) -> list[dict]:
    """Downloaded songs for the "most favorited" section; songs that fail are replaced by the next ones."""
    ranked = await fav.ranking(settings, datetime.now(config.TZ))
    per_artist = int(settings.get("favorites_max_per_artist") or 2)
    order = settings.get("favorites_order", "countdown")
    failed: set[str] = set()
    got: list[dict] = []
    for _ in range(3):
        picks = fav.pick([r for r in ranked if r["video_id"] not in failed], want, per_artist, order)
        got = await _download_all(picks, progress, "Downloading favorites", 0, max(1, len(picks)),
                                  fallback_search=True)
        missing = {p["video_id"] for p in picks} - {t["video_id"] for t in got}
        if not missing:
            break
        failed |= missing
    ready = sum(1 for r in ranked if r["status"] == "ready")
    log.info("Most favorited: %d song(s), %.0f s (%d of %d liked songs could play)",
             len(got), planner.total_duration(got), ready, len(ranked))
    return got


async def _requests(rows: list[dict], fav_ids: set[str], fav_keys: set[str], budget: float,
                    progress: Progress) -> list[dict]:
    """Downloaded songs for the listener-requests section, oldest request first, within ``budget`` seconds."""
    picks: list[dict] = []
    seen_ids, seen_keys, total = set(fav_ids), set(fav_keys), 0.0
    for r in rows:
        t = {"video_id": r["video_id"], "title": r["title"], "artist": r["artist"],
             "duration": float(r.get("duration") or 0), "thumbnail": r.get("thumbnail") or "",
             "source": "request", "requester": r.get("requester_name") or "", "request_id": r["id"]}
        key = planner.norm_key(t)
        if t["video_id"] in seen_ids or key in seen_keys:
            continue
        if total + t["duration"] > budget and picks:
            break
        if t["duration"] > budget:  # even alone it would take too much of the show
            continue
        seen_ids.add(t["video_id"])
        seen_keys.add(key)
        picks.append(t)
        total += t["duration"]
    if not picks:
        return []
    got = await _download_all(picks, progress, "Downloading requests", 0, len(picks), fallback_search=True)
    log.info("Listener requests: %d of %d song(s) downloaded, %.0f s", len(got), len(picks), planner.total_duration(got))
    return got


MAX_SEARCHES_PER_SECTION = 14


async def _related_pool(seeds: list[dict], settings: dict, used_keys: set[str], used_ids: set[str],
                        need: float) -> list[dict]:
    """Playable related songs for one section, best matches first.

    Uses the services turned on in the settings: each seed is looked up on MusicBrainz;
    ListenBrainz and Deezer suggest related songs, and each suggestion is matched to a
    YouTube video until there is enough music. YouTube's own "Mix" of a seed is already a
    list of videos: it is mixed in ("always") or only used when the others run short ("fallback").
    """
    on = recommend.enabled(settings)
    min_s, max_s = float(settings["related_min_seconds"]), float(settings["related_max_seconds"])
    lists = []
    for seed in seeds:
        per_seed = [await recommend.similar(seed["artist"], seed["title"], on["listenbrainz"], on["deezer"])]
        mix_id = seed.get("audio_video_id") or seed.get("video_id")
        if on["youtube_mix"] == "always" and mix_id:
            per_seed.append([{**m, "via": "youtube-mix"} for m in await youtube.youtube_mix(mix_id)])
        lists.append(planner.interleave([x for x in per_seed if x]))
    # Big gaps (up to a whole show of related music) need more lookups than a small top-up.
    max_searches = max(MAX_SEARCHES_PER_SECTION, min(45, int(need / 120) + 6))
    pool: list[dict] = []
    pool_ids: set[str] = set()
    total, searched, seen = 0.0, 0, set()

    def add(t: dict, via: str) -> None:
        nonlocal total
        if t["video_id"] in used_ids or t["video_id"] in pool_ids or not (min_s <= t["duration"] <= max_s):
            return
        pool.append({**t, "via": via})
        pool_ids.add(t["video_id"])
        total += t["duration"]

    for cand in planner.interleave(lists):
        if total >= need * 1.3 + 300:
            break
        key = planner.norm_key(cand)
        if key in used_keys or key in seen:
            continue
        seen.add(key)
        if cand.get("video_id"):  # from YouTube Mix: already a video, no search needed
            add(cand, cand.get("via", "youtube-mix"))
            continue
        if cand.get("duration") and not (min_s <= cand["duration"] <= max_s):
            continue  # known length out of range: don't spend a search on it
        if searched >= max_searches:
            continue
        searched += 1
        t = await youtube.find_song(cand["artist"], cand["title"], cand.get("duration") or 0)
        if t:
            add(t, cand.get("via", ""))
    if total < need and on["youtube_mix"] == "fallback":
        log.info("Recommendations gave %.0f of %.0f s; adding YouTube Mix suggestions", total, need)
        mixes = [await youtube.youtube_mix(s.get("audio_video_id") or s["video_id"]) for s in seeds if s.get("video_id")]
        for mix in planner.interleave(mixes):
            if planner.norm_key(mix) not in used_keys:
                add(mix, "youtube-mix")
    vias: dict[str, int] = {}
    for t in pool:
        vias[t["via"]] = vias.get(t["via"], 0) + 1
    log.info("Related candidates for %s: %s", ", ".join(s["artist"] for s in seeds),
             ", ".join(f"{k or '?'} {v}" for k, v in vias.items()) or "none")
    names = [s["artist"] for s in seeds]
    for t in pool:
        t["seeds"] = names
    return pool


async def build_show(
    show: dict, day_cfg: dict, settings: dict, days_cfg: dict, library: list[dict], progress: Progress
) -> dict:
    """Return a complete timeline dict for ``show``. Raises BuildError on fatal problems."""
    show_id = show["id"]
    start = datetime.fromisoformat(show["scheduled_start"])
    target = float(show["duration_min"]) * 60
    rng = random.Random(show_id)
    warnings: list[str] = []
    # No-repeat rule: a song that aired within the last N days is not played again.
    no_repeat_days = int(settings.get("no_repeat_days") or 0)
    cutoff = start.timestamp() - no_repeat_days * 86400 if no_repeat_days > 0 else 0.0
    recent_ids = await db.recently_played_ids(no_repeat_days, before=start) if no_repeat_days > 0 else set()

    # 1. Playlist -------------------------------------------------------------------
    choice = rotation.resolve(day_cfg, library, start.date())
    if not choice:
        raise BuildError(
            f"No playlist for {show['day'].title()}: add playlists to the library "
            f"(this day plays {OFFSET_WORDS.get(int(day_cfg.get('rotation_offset') or 0), 'an older period')})."
        )
    if choice["note"]:
        warnings.append(choice["note"])
    progress("Reading playlist", 0, 1)
    try:
        pl = await youtube.fetch_playlist(choice["url"])
    except youtube.PlaylistError as exc:
        raise BuildError(str(exc)) from exc
    if choice["period"]:
        await db.refresh_library_metadata(choice["period"], pl)
    else:
        await db.refresh_fixed_playlist_name(show["day"], pl["id"], pl["name"])
    if not pl["tracks"]:
        raise BuildError(f"Playlist '{pl['name']}' has no playable tracks.")
    await db.update_show(show_id, playlist_id=pl["id"], playlist_name=pl["name"])
    log.info("Show %s: playlist '%s' (%s) – %d tracks, %.0f min", show_id, pl["name"],
             choice["period_label"], len(pl["tracks"]), pl["duration"] / 60)

    # 1b. Most favorited: songs listeners liked, played at the end of the show. They leave
    # the playlist for tonight, and the rest of the show is planned around them.
    fav_minutes = float(day_cfg.get("favorites_min") or 0)
    fav_tracks: list[dict] = []
    if fav_minutes:
        if fav_minutes * 60 > target / 2:
            warnings.append("The most favorited section is limited to half the show.")
        fav_tracks = await _favorites(settings, min(fav_minutes * 60, target / 2), progress)
        if not fav_tracks:
            warnings.append("No most favorited section: not enough liked songs are ready (see Favorites).")
    fav_ids = {t["video_id"] for t in fav_tracks}
    fav_keys = {planner.norm_key(t) for t in fav_tracks}

    # 1b2. Listener requests that were not played live (made off-air): they get their own section
    # at the end of the show, up to 30% of its length, and leave the playlist for tonight.
    req_tracks: list[dict] = []
    if settings.get("requests_enabled", True):
        req_tracks = await _requests(await db.queued_requests(limit=15), fav_ids, fav_keys, target * 0.3, progress)
    req_ids = {t["video_id"] for t in req_tracks}
    req_keys = {planner.norm_key(t) for t in req_tracks}
    req_reserve = planner.total_duration(req_tracks) + 15.0 if req_tracks else 0.0
    # What is left for the main playlist, additional playlists, and related songs.
    main_target = target - (planner.total_duration(fav_tracks) + 15.0 if fav_tracks else 0.0) - req_reserve

    # 1c. Additional playlists: each takes a configured percentage of the show, rotated least
    # recently aired first and split evenly across the show's sections.
    extra_cfgs = [
        ep for ep in (day_cfg.get("extra_playlists") or [])
        if isinstance(ep, dict) and str(ep.get("url") or "").strip() and float(ep.get("share_pct") or 0) > 0
    ]
    extra_budgets, extra_scaled = planner.extra_budgets(
        [float(ep["share_pct"]) for ep in extra_cfgs], target, main_target
    )
    if extra_scaled:
        warnings.append("Additional playlist shares were scaled down to leave room for the main playlist and favorites.")
    taken_ids = set(fav_ids) | req_ids
    taken_keys = set(fav_keys) | req_keys
    extra_all_ids: set[str] = set()
    extra_all_keys: set[str] = set()
    built_extras: list[dict] = []
    for ep_i, (ep_cfg, ep_budget) in enumerate(zip(extra_cfgs, extra_budgets), start=1):
        ep_label = ep_cfg.get("name") or ep_cfg["url"]
        if ep_budget < 30:
            warnings.append(f"Additional playlist '{ep_label}' skipped: show is too short for its share.")
            continue
        progress(f"Reading additional playlist ({ep_i}/{len(extra_cfgs)})", 0, 1)
        try:
            ep_pl = await youtube.fetch_playlist(ep_cfg["url"])
        except youtube.PlaylistError as exc:
            log.warning("Show %s: additional playlist '%s' failed: %s", show_id, ep_label, exc)
            warnings.append(f"Additional playlist '{ep_label}' skipped: {exc}")
            continue
        await db.refresh_extra_playlist_metadata(ep_pl)
        ep_name = ep_pl["name"]
        extra_all_ids |= {t["video_id"] for t in ep_pl["tracks"]}
        extra_all_keys |= {planner.norm_key(t) for t in ep_pl["tracks"]}
        ep_candidates = [
            t for t in ep_pl["tracks"]
            if t["video_id"] not in taken_ids and planner.norm_key(t) not in taken_keys
        ]
        if not ep_candidates:
            warnings.append(f"Additional playlist '{ep_name}' has no playable tracks left for this show.")
            continue
        ep_history: dict[str, float] | None = None
        if no_repeat_days > 0:
            ep_history = await db.last_played([t["video_id"] for t in ep_candidates])
            ep_candidates, ep_skipped = planner.filter_recent(ep_candidates, ep_history, cutoff)
            if ep_skipped:
                log.info("Show %s: additional playlist '%s': %d song(s) skipped (aired in the last %d days)",
                         show_id, ep_name, ep_skipped, no_repeat_days)
            if not ep_candidates:
                warnings.append(f"All songs in additional playlist '{ep_name}' aired in the last {no_repeat_days} days.")
                continue
        ep_rotating = planner.total_duration(ep_candidates) > ep_budget
        ep_backlog: list[dict] = []
        if ep_rotating:
            if ep_history is None:
                ep_history = await db.last_played([t["video_id"] for t in ep_candidates])
            ep_selected = planner.pick_rotation(ep_candidates, ep_budget, ep_history)
            ep_chosen_ids = {t["video_id"] for t in ep_selected}
            ep_backlog = sorted(
                (t for t in ep_candidates if t["video_id"] not in ep_chosen_ids),
                key=lambda t: ep_history.get(t["video_id"], 0.0),
            )
        else:
            ep_selected = list(ep_candidates)
            if planner.total_duration(ep_selected) < ep_budget - 120:
                warnings.append(
                    f"Additional playlist '{ep_name}' is {planner.total_duration(ep_selected) / 60:.0f} min "
                    f"(requested {int(round(float(ep_cfg['share_pct'])))}% / {ep_budget / 60:.0f} min); playing all songs."
                )
        if day_cfg.get("shuffle"):
            rng.shuffle(ep_selected)
        ep_wanted = len(ep_selected)
        ep_tracks = await _download_all(ep_selected, progress, f"Downloading {ep_name}", 0, max(1, ep_wanted),
                                        fallback_search=True)
        while ep_rotating and ep_backlog and planner.total_duration(ep_tracks) < ep_budget - 120:
            ep_tracks += await _download_all(
                [ep_backlog.pop(0)], progress, f"Downloading {ep_name}", len(ep_tracks), max(1, ep_wanted),
                fallback_search=True,
            )
        if not ep_tracks:
            warnings.append(f"None of the songs in additional playlist '{ep_name}' could be downloaded.")
            continue
        if ep_pl["skipped"]:
            warnings.append(f"{ep_pl['skipped']} song(s) in '{ep_name}' are private or deleted on YouTube.")
        ep_tracks = [{**t, "source": "extra", "playlist_name": ep_name} for t in ep_tracks]
        taken_ids |= {t["video_id"] for t in ep_tracks}
        taken_keys |= {planner.norm_key(t) for t in ep_tracks}
        ep_dur = planner.total_duration(ep_tracks)
        log.info("Show %s: additional playlist '%s' (%s%%) – %d of %d tracks, %.1f min",
                 show_id, ep_name, ep_cfg["share_pct"], len(ep_tracks), len(ep_pl["tracks"]), ep_dur / 60)
        built_extras.append({
            "id": ep_pl["id"],
            "name": ep_name,
            "thumbnail": ep_pl["thumbnail"],
            "share_pct": int(round(float(ep_cfg["share_pct"]))),
            "tracks": ep_tracks,
            "total_tracks": len(ep_pl["tracks"]),
            "duration": ep_dur,
            "rotating": ep_rotating,
        })

    tracks = [t for t in pl["tracks"] if t["video_id"] not in taken_ids and planner.norm_key(t) not in taken_keys]
    if not tracks:  # main playlist completely overlapped favorites/extras: keep non-favorites
        tracks = [t for t in pl["tracks"]
                  if t["video_id"] not in fav_ids | req_ids and planner.norm_key(t) not in fav_keys | req_keys]
    if not tracks:  # the playlist is nothing but favorites: play it as the playlist
        fav_tracks, fav_ids, fav_keys = [], set(), set()
        tracks = list(pl["tracks"])
        main_target = target - req_reserve

    # No-repeat rule (applies in "rotate" and "all" mode alike): songs that aired within the
    # last N days stay out; related songs fill the gap, or the whole show if nothing is left.
    all_main_candidates = list(tracks)  # last resort when there is nothing to fill with
    history: dict[str, float] | None = None
    force_rotation = False
    if no_repeat_days > 0:
        history = await db.last_played([t["video_id"] for t in tracks])
        tracks, main_skipped = planner.filter_recent(tracks, history, cutoff)
        if main_skipped:
            log.info("Show %s: %d playlist song(s) skipped by the %d-day no-repeat rule",
                     show_id, main_skipped, no_repeat_days)
            warnings.append(
                f"{main_skipped} playlist song(s) already aired in the last {no_repeat_days} days "
                "and were left out of this show."
            )
        if not tracks and not recommend.any_enabled(settings):
            warnings.append(
                f"Every playlist song aired in the last {no_repeat_days} days and related songs are turned off "
                "in Settings: replaying the least recently aired songs."
            )
            tracks = list(all_main_candidates)
            force_rotation = True

    extra_total = sum(ep["duration"] for ep in built_extras)
    sections_wanted = int(day_cfg.get("sections") or 3)
    extra_blocks_est = sum(min(sections_wanted, len(ep["tracks"])) for ep in built_extras)
    # Room for main-playlist music if the playlists fill the whole show (intro, outro, station breaks).
    music_room = max(60.0, main_target - extra_total - 15.0 * (sections_wanted + 1 + extra_blocks_est))
    rotating = (
        (force_rotation or day_cfg.get("long_playlist", "rotate") == "rotate")
        and planner.total_duration(tracks) > music_room
    )
    backlog: list[dict] = []
    if rotating:
        if history is None:
            history = await db.last_played([t["video_id"] for t in tracks])
        selected = planner.pick_rotation(tracks, music_room, history)
        chosen_ids = {t["video_id"] for t in selected}
        backlog = sorted((t for t in tracks if t["video_id"] not in chosen_ids),
                         key=lambda t: history.get(t["video_id"], 0.0))
        fresh = sum(1 for t in selected if t["video_id"] not in history)
        log.info("Playlist is longer than the show: %d of %d songs this time (%d never aired before)",
                 len(selected), len(tracks), fresh)
        tracks = selected
    if day_cfg.get("shuffle"):
        rng.shuffle(tracks)

    # 2. Download the playlist (real durations decide how much related music we need)
    est_total = len(tracks) + 12
    wanted_count = len(tracks)
    if tracks:
        tracks = await _download_all(tracks, progress, "Downloading playlist", 0, est_total, fallback_search=True)
        if not tracks and not recommend.any_enabled(settings):
            raise BuildError("None of the playlist songs could be downloaded. See the log for details.")
        if not tracks:
            warnings.append("None of the playlist songs could be downloaded: the show is filled with related songs.")
        # Rotation mode: replace songs that failed to download with the next ones in line.
        while tracks and rotating and backlog and planner.total_duration(tracks) < music_room - 150:
            tracks += await _download_all([backlog.pop(0)], progress, "Downloading playlist", len(tracks), est_total,
                                          fallback_search=True)
        failed = wanted_count - len(tracks)
        if failed > 0 and tracks:
            warnings.append(f"{failed} playlist song(s) could not be downloaded.")
    if pl["skipped"]:
        warnings.append(f"{pl['skipped']} playlist song(s) are private or deleted on YouTube.")
    if rotating and tracks:
        warnings.append(
            f"Playlist is {pl['duration'] / 3600:.1f} h: this show plays {len(tracks)} of {len(pl['tracks'])} songs, "
            "least recently aired first."
        )

    playlist_total = planner.total_duration(tracks)
    chunks = planner.split_even(tracks, sections_wanted)
    # Related songs are always seeded from the WHOLE main playlist, never just from the songs
    # playing tonight (the no-repeat rule or rotation may leave only a few of them): each
    # section is seeded from a different part of the full playlist.
    # Songs whose original video was unavailable carry their alternate upload, so a YouTube
    # Mix seed still gets a playable ID.
    alt_by_id = {
        t["video_id"]: t["audio_video_id"]
        for t in [*tracks, *fav_tracks, *req_tracks, *(x for ep in built_extras for x in ep["tracks"])]
        if t.get("audio_video_id")
    }
    seed_source = [{**t, "audio_video_id": alt_by_id[t["video_id"]]} if t["video_id"] in alt_by_id else t
                   for t in pl["tracks"]]
    if day_cfg.get("shuffle"):
        # Separate RNG: keeps the main `rng` sequence (track order) untouched, yet every show
        # gets its own cross-section of the playlist, deterministic per show.
        random.Random(f"{show_id}:seeds").shuffle(seed_source)
    n_wanted = len(chunks) if chunks else max(1, sections_wanted)
    seed_groups = planner.split_even(seed_source, n_wanted)
    n = len(seed_groups)  # == len(chunks) when there are playlist songs (pl["tracks"] is a superset)
    if not chunks:
        if not wanted_count:  # otherwise "None of the playlist songs could be downloaded" already said it
            warnings.append(
                f"No playlist songs available for this show: it is filled with related songs "
                f"in the style of '{pl['name']}'."
            )
    for ep in built_extras:
        ep["chunks"] = planner.distribute_chunks(planner.split_even(ep["tracks"], n), n)
    extra_blocks = sum(1 for ep in built_extras for ch in ep["chunks"] if ch)
    if chunks:
        shape = planner.section_plan(
            playlist_total, len(tracks), main_target, n, extra_total=extra_total, extra_blocks=extra_blocks
        )
        if shape["mode"] == "mixed" and not recommend.any_enabled(settings):
            warnings.append("Related songs are turned off in Settings: the show will be shorter than planned.")
            shape = {**shape, "mode": "playlist_only", "related_total": 0.0, "related_per_section": 0.0}
    else:
        ann_est = 15.0 * (2 + n + extra_blocks)
        related_total = max(120.0, main_target - extra_total - ann_est)
        shape = {"mode": "mixed", "n": n, "related_total": related_total, "related_per_section": related_total / n}

    # 3. Related songs per section ----------------------------------------------------
    used = {planner.norm_key(t) for t in pl["tracks"]} | fav_keys | req_keys | extra_all_keys
    used_ids = {t["video_id"] for t in pl["tracks"]} | fav_ids | req_ids | extra_all_ids | recent_ids
    # Alternate uploads that stood in for unavailable playlist songs must not come back as related songs.
    used_ids |= {t["audio_video_id"] for t in [*tracks, *fav_tracks, *req_tracks, *(x for ep in built_extras for x in ep["tracks"])]
                 if t.get("audio_video_id")}
    related_sections: list[list[dict]] = []
    leftovers: list[dict] = []
    if shape["mode"] == "mixed":
        per_section = shape["related_total"] / n
        done = len(tracks)
        for i, chunk in enumerate(seed_groups):
            progress(f"Finding related songs ({i + 1}/{n})", done, est_total)
            seeds = planner.pick_seeds(chunk, 4)
            pool = await _related_pool(seeds, settings, used, used_ids, per_section)
            if planner.total_duration(pool) < per_section:  # thin: widen with seeds from the whole playlist
                seed_ids = {s["video_id"] for s in seeds}
                extra = [t for t in planner.pick_seeds(seed_source, 6) if t["video_id"] not in seed_ids]
                pool += await _related_pool(extra, settings, used, used_ids, per_section)
            picked = planner.fill_related(pool, per_section, used, int(settings["related_max_per_artist"]))
            picked_ids = {p["video_id"] for p in picked}
            # Download; replace failures from the rest of the pool.
            got = await _download_all(picked, progress, f"Downloading related ({i + 1}/{n})", done, est_total + len(picked))
            done += len(picked)
            spare = [t for t in pool if t["video_id"] not in picked_ids and planner.norm_key(t) not in used]
            while planner.total_duration(got) < per_section - 120 and spare:
                cand = spare.pop(0)
                used.add(planner.norm_key(cand))
                got += await _download_all([cand], progress, f"Downloading related ({i + 1}/{n})", done, est_total + 1)
            if not got:
                warnings.append(f"No related songs found for section {i + 1}.")
            related_sections.append(got)
            leftovers.extend(spare)
            used_ids |= {t["video_id"] for t in got}

    # Related-only show that found nothing playable (and no additional playlist to lean on):
    # never air an empty show, replay the least recently aired playlist songs instead.
    if not tracks and not any(related_sections) and not built_extras:
        warnings.append(
            f"No related songs could be found, so the least recently aired playlist songs "
            f"play again (they aired in the last {no_repeat_days} days)." if no_repeat_days > 0
            else "No related songs could be found: playing the playlist again."
        )
        history = history if history is not None else await db.last_played([t["video_id"] for t in pl["tracks"]])
        fallback = planner.pick_rotation(all_main_candidates or list(pl["tracks"]), music_room, history)
        tracks = await _download_all(fallback, progress, "Downloading playlist", 0, max(1, len(fallback)),
                                     fallback_search=True)
        if not tracks:
            raise BuildError("No related songs were found and none of the playlist songs could be downloaded.")
        playlist_total = planner.total_duration(tracks)
        chunks = planner.split_even(tracks, sections_wanted)
        seed_groups = chunks
        n = len(chunks)
        related_sections = []

    # 4. Announcements and jingles ---------------------------------------------------------
    has_related = any(related_sections)
    station = settings["station_name"]  # as displayed
    spoken_station = settings.get("station_spoken") or station  # as the announcer says it
    nxt = next_after(days_cfg, start + timedelta(minutes=int(show["duration_min"])))
    next_show = f"{announce.weekday_on(nxt.start)} {announce.spoken_time(nxt.start)}" if nxt else ""
    extra_names = [ep["name"] for ep in built_extras if ep.get("name")]
    if not extra_names:
        plus_extra = ""
    elif len(extra_names) == 1:
        plus_extra = f" и «{extra_names[0]}»"
    else:
        plus_extra = ", " + ", ".join(f"«{nm}»" for nm in extra_names[:-1]) + f" и «{extra_names[-1]}»"
    base_vars = {
        "station": spoken_station,
        "tagline": settings.get("tagline", ""),
        "weekday": announce.weekday(start),
        "weekday_on": announce.weekday_on(start),
        "daypart": announce.daypart(start),
        "this_daypart": announce.this_daypart(start),
        "greeting": announce.greeting(start),
        "playlist": pl["name"],
        "period": rotation.spoken(choice["period"]) if choice["period"] else pl["name"],
        "duration": announce.duration_words(show["duration_min"]),
        "plus_extra": plus_extra,
        "plus_related": ", а также похожие треки, подобранные специально для вас" if has_related else "",
        "plus_favorites": ", а в финале — самые любимые треки слушателей" if fav_tracks else "",
        "plus_requests": ", а также заявки слушателей" if req_tracks else "",
        "next_show": next_show,
        "next_show_line": f"Ждём вас снова {next_show}." if nxt else "",
    }
    templates = settings["templates"]

    def first_vars(section_tracks: list[dict]) -> dict:
        first = section_tracks[0]
        return {
            "first_title": announce.clean_title(first["title"]),
            "first_artist": first["artist"].split(",")[0],
        }

    sections_meta: list[dict] = []
    blocks: list[tuple[dict, list[dict], str]] = []  # (section meta, tracks, announcement kind)
    idx = 0
    for i in range(n):
        chunk = chunks[i] if i < len(chunks) else []  # no playlist songs: related-only show
        kind = "playlist" if (has_related or built_extras) else "break"
        if chunk:
            sections_meta.append(
                {"index": idx, "kind": "playlist", "title": "Из плейлиста", "subtitle": pl["name"], "seeds": []}
            )
            blocks.append((sections_meta[-1], chunk, "intro" if not blocks else kind))
            idx += 1
        for ep in built_extras:
            ep_chunk = ep["chunks"][i]
            if ep_chunk:
                sections_meta.append(
                    {
                        "index": idx,
                        "kind": "extra",
                        "title": "Доп. плейлист",
                        "subtitle": ep["name"],
                        "playlist_id": ep["id"],
                        "share_pct": ep["share_pct"],
                        "seeds": [],
                    }
                )
                blocks.append((sections_meta[-1], ep_chunk, "intro" if not blocks else "extra"))
                idx += 1
        if has_related and i < len(related_sections) and related_sections[i]:
            rel_tracks = related_sections[i]
            seeds = rel_tracks[0].get("seeds", [])
            sections_meta.append(
                {
                    "index": idx,
                    "kind": "related",
                    "title": "Похожие треки",
                    "subtitle": f"В духе: {announce.join_names(seeds)}",
                    "seeds": seeds,
                }
            )
            blocks.append((sections_meta[-1], rel_tracks, "intro" if not blocks else "related"))
            idx += 1
    if not blocks:
        raise BuildError("Nothing playable could be found for this show. See the log for details.")
    last_related_section = next((s["index"] for s in reversed(sections_meta) if s["kind"] == "related"), None)
    req_block: tuple[dict, list[dict], str] | None = None
    if req_tracks:
        sections_meta.append({"index": idx, "kind": "requests", "title": "Заявки слушателей",
                              "subtitle": "Треки, которые просили слушатели", "seeds": []})
        req_block = (sections_meta[-1], req_tracks, "requests")
        idx += 1
    fav_block: tuple[dict, list[dict], str] | None = None
    if fav_tracks:
        sections_meta.append({"index": idx, "kind": "favorites", "title": "Любимое слушателей",
                              "subtitle": "Самые популярные треки по лайкам на сайте", "seeds": []})
        fav_block = (sections_meta[-1], fav_tracks, "favorites")

    # Jingles: your own files in /data/assets/jingles, otherwise voiced station IDs.
    jingle_every = int(settings.get("jingle_every") or 0)
    own_jingles = tts.custom_jingles()
    jingle_texts = [announce.render(line, base_vars, "") for line in announce.variants(settings.get("jingles", ""))]
    rng.shuffle(jingle_texts)
    jingle_count = 0
    # Jingles ride on hooks of tonight's songs (a different song each time, never the one
    # just played or about to play), unless the generated backing is chosen in Settings.
    all_playlist_tracks = list(tracks) + [t for ep in built_extras for t in ep["tracks"]]
    if not all_playlist_tracks:  # related-only show
        all_playlist_tracks = [t for sec in related_sections for t in sec]
    hook_songs = all_playlist_tracks if settings.get("jingle_music", "songs") == "songs" else []
    rng.shuffle(hook_songs)

    def pick_hook_song(avoid: set[str]) -> Path | None:
        for i, t in enumerate(hook_songs):
            if t["video_id"] not in avoid:
                hook_songs.append(hook_songs.pop(i))  # rotate: used songs go to the back
                return config.DATA_DIR / t["file"]
        return None

    async def jingle_item(section: int, avoid: set[str]) -> dict | None:
        nonlocal jingle_count
        n = jingle_count
        jingle_count += 1
        music = None
        if own_jingles:
            path = own_jingles[n % len(own_jingles)]
            dur = await probe_duration(path)
            text = ""
        elif jingle_texts:
            text = jingle_texts[n % len(jingle_texts)]
            music = pick_hook_song(avoid)
            path, dur = await tts.render_jingle(text, settings, seed=n % 8 + 1, music=music)
        else:
            return None
        return {"type": "announcement", "kind": "jingle", "section": section, "text": text,
                "title": ANNOUNCEMENT_TITLES["jingle"], "artist": station, "file": rel(path),
                "duration": round(dur, 2), "thumbnail": "",
                "music": music.stem if music else ""}

    announcement_count = len(blocks) + 1 + (1 if fav_block else 0) + (1 if req_block else 0)

    async def add_block(out: list[dict], n_done: int, meta: dict, sec_tracks: list[dict], kind: str) -> None:
        """The section's announcement, its songs, and a station ID every few songs."""
        values = {**base_vars, **first_vars(sec_tracks), "seeds": announce.join_names(meta["seeds"]),
                  "extra_playlist": meta.get("subtitle", ""), "section_number": meta["index"] + 1}
        text = announce.render(templates.get(kind, ""), values, f"{show_id}:{kind}:{meta['index']}")
        progress("Recording announcements", n_done, announcement_count)
        if text:
            path, dur = await tts.render_announcement(text, settings)
            out.append({
                "type": "announcement", "kind": kind, "section": meta["index"], "text": text,
                "title": ANNOUNCEMENT_TITLES[kind],
                "artist": station, "file": rel(path), "duration": round(dur, 2), "thumbnail": "",
            })
        for k, t in enumerate(sec_tracks, start=1):
            out.append(track_item(t, meta["index"]))
            # A station ID every few songs (not right before an announcement, which IDs the station anyway).
            if jingle_every and k % jingle_every == 0 and k < len(sec_tracks):
                jingle = await jingle_item(meta["index"], {t["video_id"], sec_tracks[k]["video_id"]})
                if jingle:
                    out.append(jingle)

    items: list[dict] = []
    if jingle_every:  # open the show with a station ID, like real radio
        opener = await jingle_item(blocks[0][0]["index"], {blocks[0][1][0]["video_id"]})
        if opener:
            items.append(opener)
    for n_done, (meta, sec_tracks, kind) in enumerate(blocks):
        await add_block(items, n_done, meta, sec_tracks, kind)
    # Added after the length is fine-tuned, right before the outro: listener requests, then favorites.
    fav_items: list[dict] = []
    if req_block:
        await add_block(fav_items, len(blocks), *req_block)
    if fav_block:
        await add_block(fav_items, len(blocks) + (1 if req_block else 0), *fav_block)

    outro_text = announce.render(templates["outro"], {**base_vars}, f"{show_id}:outro")
    if outro_text:
        path, dur = await tts.render_announcement(outro_text, settings)
        outro = {"type": "announcement", "kind": "outro", "section": sections_meta[-1]["index"], "text": outro_text,
                 "title": ANNOUNCEMENT_TITLES["outro"], "artist": station, "file": rel(path), "duration": round(dur, 2), "thumbnail": ""}
    else:
        outro = None

    # 5. Fine-tune the length using the last related section ---------------------------------
    def total_now() -> float:
        return planner.total_duration(items) + planner.total_duration(fav_items) + (outro["duration"] if outro else 0)

    if has_related and last_related_section is not None:
        last_sec = last_related_section
        # too short: add best-fitting spare songs to the end
        spare = [t for t in leftovers if planner.norm_key(t) not in used]
        while target - total_now() > 75 and spare:
            gap = target - total_now()
            spare.sort(key=lambda t: abs(gap - t["duration"]))
            cand = spare.pop(0)
            used.add(planner.norm_key(cand))
            got = await _download_all([cand], progress, "Topping up", 0, 1)
            for t in got:
                own_idx = [i for i, it in enumerate(items) if it["section"] == last_sec]
                pos = own_idx[-1] + 1 if own_idx else len(items)
                items.insert(pos, track_item(t, last_sec))
        # too long: drop songs from the end of the last related section (keep its first song)
        while True:
            own = [i for i, it in enumerate(items) if it["section"] == last_sec and it["type"] == "track"]
            if len(own) <= 1:
                break
            last = items[own[-1]]
            if total_now() - last["duration"] >= target - 60:
                items.pop(own[-1])
            else:
                break

    items += fav_items
    if outro:
        items.append(outro)
    planner.with_offsets(items)
    total = planner.total_duration(items)
    if total > target + 600:
        warnings.append(f"The playlist alone is {total / 60:.0f} min, longer than the {target / 60:.0f} min show.")

    timeline = {
        "version": 1,
        "show_id": show_id,
        "day": show["day"],
        "playlist": {k: pl[k] for k in ("id", "name", "author", "thumbnail")} | {
            "track_count": len(tracks), "total_tracks": len(pl["tracks"]), "duration": round(playlist_total, 1),
            "period": choice["period"], "period_label": choice["period_label"], "rotating": rotating},
        "extra_playlists": [
            {
                "id": ep["id"],
                "name": ep["name"],
                "thumbnail": ep["thumbnail"],
                "share_pct": ep["share_pct"],
                "track_count": len(ep["tracks"]),
                "total_tracks": ep["total_tracks"],
                "duration": round(ep["duration"], 1),
                "rotating": ep["rotating"],
            }
            for ep in built_extras
        ],
        "favorites": len(fav_tracks),
        "target": target,
        "total": round(total, 2),
        "mode": "mixed" if has_related else "playlist_only",
        "sections": planner.describe_sections(items, sections_meta),
        "items": items,
        "warnings": warnings,
        "built_at": db.now_iso(),
    }
    log.info("Show %s ready: %d items, %.1f min (%s)", show_id, len(items), total / 60, timeline["mode"])
    return timeline
