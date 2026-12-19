"""Pure timeline-planning helpers (no network, no I/O) — easy to unit test.

A *track* here is a plain dict with at least: video_id, title, artist, duration (seconds).
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Callable, Iterable, Sequence

Track = dict

_BRACKETS = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_FEAT = re.compile(r"\s+(feat\.?|ft\.?|featuring)\s.*$", re.I)
_NON_ALNUM = re.compile(r"[\W_]+")  # Unicode-aware: "С чистого листа" must not become ""


def norm_key(track: Track) -> str:
    """Identity of a *song* regardless of upload: 'title|first artist', lowercase, no extras.

    YouTube Music often has the same song as an audio track and as a music video with
    different video ids; this key catches both.
    """
    title = _FEAT.sub("", _BRACKETS.sub("", track.get("title", "").casefold()))
    artist = (track.get("artist") or "").casefold().split(",")[0].split("&")[0]
    return f"{_NON_ALNUM.sub('', title)}|{_NON_ALNUM.sub('', artist)}"


def artist_key(track: Track) -> str:
    return _NON_ALNUM.sub("", (track.get("artist") or "").casefold().split(",")[0])


def total_duration(items: Iterable[Track]) -> float:
    return float(sum(t.get("duration") or 0 for t in items))


def split_even(items: Sequence[Track], n: int, dur: Callable[[Track], float] | None = None) -> list[list[Track]]:
    """Split ``items`` (keeping order) into ``n`` contiguous chunks of similar total duration.

    Every chunk gets at least one item; ``n`` is reduced when there are fewer items.
    """
    dur = dur or (lambda t: float(t.get("duration") or 0))
    if not items:
        return []
    n = max(1, min(int(n), len(items)))
    total = sum(dur(t) for t in items)
    chunks: list[list[Track]] = [[] for _ in range(n)]
    acc = 0.0
    k = 0
    for idx, item in enumerate(items):
        d = dur(item)
        left = len(items) - idx  # including this one
        if chunks[k] and k < n - 1:
            must_advance = left <= (n - 1 - k)
            past_boundary = acc + d / 2 > total * (k + 1) / n
            if must_advance or past_boundary:
                k += 1
        chunks[k].append(item)
        acc += d
    return chunks


def pick_seeds(chunk: Sequence[Track], k: int = 4) -> list[Track]:
    """Up to ``k`` tracks spread evenly across the chunk."""
    if len(chunk) <= k:
        return list(chunk)
    step = (len(chunk) - 1) / (k - 1)
    return [chunk[round(i * step)] for i in range(k)]


def interleave(lists: Sequence[Sequence[Track]]) -> list[Track]:
    """Round-robin merge: a1, b1, c1, a2, b2, ... (so every seed is represented early)."""
    out: list[Track] = []
    longest = max((len(x) for x in lists), default=0)
    for i in range(longest):
        for lst in lists:
            if i < len(lst):
                out.append(lst[i])
    return out


def fill_related(
    pool: Sequence[Track],
    target: float,
    used_keys: set[str],
    max_per_artist: int = 2,
    stop_within: float = 30.0,
    fit_window: int = 12,
) -> list[Track]:
    """Pick tracks from ``pool`` (in order) until their total is close to ``target`` seconds.

    * Skips songs already used (``used_keys`` is updated in place).
    * At most ``max_per_artist`` songs per artist in this selection.
    * For the last few minutes it picks the best-fitting length from the next few
      candidates, so the section lands close to its target instead of overshooting.
    """
    picked: list[Track] = []
    total = 0.0
    per_artist: Counter[str] = Counter()
    remaining_pool = list(pool)

    def ok(t: Track) -> bool:
        return (
            norm_key(t) not in used_keys
            and t.get("video_id")
            and (t.get("duration") or 0) > 0
            and per_artist[artist_key(t)] < max_per_artist
        )

    while True:
        remaining = target - total
        if remaining <= stop_within:
            break
        valid = [t for t in remaining_pool if ok(t)]
        if not valid:
            break
        if remaining > 300:
            choice = valid[0]
        else:
            window = valid[:fit_window]
            choice = min(window, key=lambda t: abs(remaining - t["duration"]))
            # Only add it if that brings us closer to the target than stopping now.
            if abs(remaining - choice["duration"]) >= remaining:
                break
        picked.append(choice)
        total += choice["duration"]
        used_keys.add(norm_key(choice))
        per_artist[artist_key(choice)] += 1
        remaining_pool.remove(choice)
    return picked


def pick_rotation(
    items: Sequence[Track],
    target: float,
    last_played: dict[str, float],
    fit_window: int = 12,
) -> list[Track]:
    """Choose songs from a playlist that is longer than the show.

    Songs that never aired come first (in playlist order), then the ones that aired
    longest ago. Picks until ``target`` seconds are filled (best fit for the last few
    minutes) and returns them in their original playlist order. Over several shows every
    song gets its turn.
    """
    priority = sorted(
        range(len(items)),
        key=lambda i: (last_played.get(items[i].get("video_id"), 0.0), i),
    )
    chosen: set[int] = set()
    total = 0.0
    while True:
        remaining = target - total
        if remaining <= 30:
            break
        left = [i for i in priority if i not in chosen]
        if not left:
            break
        if remaining > 300:
            pick = left[0]
        else:
            window = left[:fit_window]
            pick = min(window, key=lambda i: abs(remaining - float(items[i].get("duration") or 0)))
            if abs(remaining - float(items[pick].get("duration") or 0)) >= remaining:
                break
        chosen.add(pick)
        total += float(items[pick].get("duration") or 0)
    if not chosen and items:
        chosen.add(priority[0])
    return [items[i] for i in sorted(chosen)]


def filter_recent(
    items: Sequence[Track], last_played: dict[str, float], cutoff: float
) -> tuple[list[Track], int]:
    """Drop songs that aired at or after ``cutoff`` (epoch seconds); keeps the order.

    Returns ``(eligible, skipped_count)``. A ``cutoff`` of 0 (or less) filters nothing.
    """
    if cutoff <= 0:
        return list(items), 0
    eligible = [t for t in items if last_played.get(t.get("video_id"), 0.0) < cutoff]
    return eligible, len(items) - len(eligible)


def extra_budgets(
    shares: Sequence[float],
    total_target: float,
    main_target: float,
    max_main_fraction: float = 0.9,
) -> tuple[list[float], bool]:
    """Target duration in seconds for each additional playlist.

    Each share is a percentage of ``total_target``. When their combined duration would exceed
    ``max_main_fraction`` of ``main_target`` (the room left after favorites), all budgets are
    scaled down proportionally so the primary playlist still keeps room.
    Returns ``(budgets_seconds, was_scaled)``.
    """
    raw = [max(0.0, float(s)) / 100.0 * total_target for s in shares]
    total_extra = sum(raw)
    cap = max(0.0, main_target * max_main_fraction)
    if total_extra > cap > 0:
        factor = cap / total_extra
        return [b * factor for b in raw], True
    if cap == 0 and total_extra > 0:
        return [0.0 for _ in raw], True
    return raw, False


def distribute_chunks(chunks: Sequence[list[Track]], n: int) -> list[list[Track] | None]:
    """Place ``len(chunks)`` chunks evenly across ``n`` show sections.

    When there are fewer chunks than sections (e.g. a short test show), slots without a chunk
    are ``None`` so the extra playlist is still spaced evenly across the show.
    """
    n = max(1, int(n))
    m = len(chunks)
    if m == 0:
        return [None] * n
    if m >= n:
        return [list(c) for c in chunks[:n]]
    out: list[list[Track] | None] = [None] * n
    if m == 1:
        out[n // 2] = list(chunks[0])
        return out
    for j in range(m):
        pos = round(j * (n - 1) / (m - 1))
        out[pos] = list(chunks[j])
    return out


def section_plan(
    playlist_total: float,
    playlist_count: int,
    target: float,
    sections: int,
    announcement_estimate: float = 15.0,
    extra_total: float = 0.0,
    extra_blocks: int = 0,
) -> dict:
    """Decide the shape of a show.

    Returns ``{"mode": "mixed"|"playlist_only", "n": sections, "related_total": s, "related_per_section": s}``.
    """
    n = max(1, min(int(sections), max(1, playlist_count)))
    # intro + outro + one announcement before every section except the first (+ one per extra block)
    ann_mixed = announcement_estimate * (2 + (2 * n - 1) + max(0, int(extra_blocks)))
    related_total = target - playlist_total - extra_total - ann_mixed
    if related_total < 120:  # less than ~2 songs to add: just play the playlist
        return {"mode": "playlist_only", "n": n, "related_total": 0.0, "related_per_section": 0.0}
    return {
        "mode": "mixed",
        "n": n,
        "related_total": related_total,
        "related_per_section": related_total / n,
    }


def with_offsets(items: list[dict]) -> list[dict]:
    """Add ``start`` (seconds from show start) to each timeline item, in place."""
    t = 0.0
    for it in items:
        it["start"] = round(t, 2)
        t += float(it.get("duration") or 0)
    return items


def describe_sections(items: list[dict], sections: list[dict]) -> list[dict]:
    """Per-section start/duration/track count derived from the item list."""
    out = []
    for sec in sections:
        own = [it for it in items if it.get("section") == sec["index"]]
        if not own:
            continue
        out.append(
            {
                **sec,
                "start": own[0].get("start", 0.0),
                "duration": round(total_duration(own), 2),
                "tracks": sum(1 for it in own if it["type"] == "track"),
            }
        )
    return out
