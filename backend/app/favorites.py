"""The "most favorited" section: songs listeners liked on the radio page.

A song qualifies when it has enough likes (in the chosen window), is not excluded in the
control panel, and has not aired in the last few days (so the same hits don't open every show).
"""

from __future__ import annotations

from datetime import datetime, timedelta

from . import db, planner

ORDERS = ("countdown", "top")


def annotate(ranking: list[dict], settings: dict, now: datetime) -> list[dict]:
    """Add ``status`` (ready | few_likes | resting | excluded) and ``rest_until`` to each ranked song."""
    min_likes = int(settings.get("favorites_min_likes") or 1)
    rest = timedelta(days=int(settings.get("favorites_rest_days") or 0))
    out = []
    for r in ranking:
        last = datetime.fromisoformat(r["last_aired"]) if r.get("last_aired") else None
        rest_until = last + rest if (last and rest) else None
        if r.get("hidden"):
            status = "excluded"
        elif int(r.get("likes") or 0) < min_likes:
            status = "few_likes"
        elif rest_until and rest_until > now:
            status = "resting"
        else:
            status = "ready"
        out.append({**r, "status": status, "rest_until": rest_until.isoformat(timespec="seconds") if rest_until else None})
    return out


def pick(ranked: list[dict], target: float, max_per_artist: int = 2, order: str = "countdown",
         avoid_keys: set[str] | None = None) -> list[dict]:
    """Choose ready songs (most liked first) to fill about ``target`` seconds.

    Each pick gets ``rank`` (1 = most liked) and ``source`` = "favorites". ``countdown`` plays
    the most liked song last; ``top`` plays it first.
    """
    ready = [r for r in ranked if r.get("status", "ready") == "ready" and (r.get("duration") or 0) > 0]
    chosen = planner.fill_related(ready, target, set(avoid_keys or ()), max_per_artist)
    position = {r["video_id"]: i for i, r in enumerate(ready)}
    chosen.sort(key=lambda r: position[r["video_id"]])
    tracks = [{
        "video_id": r["video_id"], "title": r["title"], "artist": r["artist"], "thumbnail": r.get("thumbnail") or "",
        "duration": float(r["duration"]), "source": "favorites", "via": "likes",
        "likes": int(r.get("likes") or 0), "rank": i,
    } for i, r in enumerate(chosen, start=1)]
    return list(reversed(tracks)) if order == "countdown" else tracks


async def ranking(settings: dict, now: datetime, limit: int = 200) -> list[dict]:
    rows = await db.favorite_ranking(int(settings.get("favorites_days") or 0), limit)
    return annotate(rows, settings, now)
