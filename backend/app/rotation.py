"""Two-month playlist periods and which playlist each day plays.

The library holds one playlist per two-month period (Jan–Feb, Mar–Apr, … Nov–Dec).
Each day has a *rotation offset*: Friday 0 = the current period, Saturday 1 = the period
before, Sunday 2 = two periods back. When a new period starts and its playlist is added,
every day moves one step back automatically.

If a period has no playlist yet (say, early January before Jan–Feb is added), the newest
playlist that exists counts as "current", so Friday keeps Nov–Dec until Jan–Feb arrives.
"""

from __future__ import annotations

import re
from datetime import date

MONTH_SHORT = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_LONG = ["январь", "февраль", "март", "апрель", "май", "июнь", "июль", "август",
              "сентябрь", "октябрь", "ноябрь", "декабрь"]
_KEY = re.compile(r"^(\d{4})-(\d{2})$")


def key_for(d: date) -> str:
    """Period containing ``d``: '2026-11' for any date in November or December 2026."""
    return f"{d.year}-{((d.month - 1) // 2) * 2 + 1:02d}"


def parse(key: str) -> tuple[int, int]:
    m = _KEY.match(key or "")
    if not m:
        raise ValueError(f"Bad period '{key}'")
    year, month = int(m.group(1)), int(m.group(2))
    if month not in (1, 3, 5, 7, 9, 11):
        raise ValueError(f"A period starts in an odd month, got '{key}'")
    return year, month


def shift(key: str, periods: int) -> str:
    year, month = parse(key)
    index = year * 6 + (month - 1) // 2 + periods
    return f"{index // 6}-{(index % 6) * 2 + 1:02d}"


def label(key: str) -> str:
    year, month = parse(key)
    return f"{MONTH_SHORT[month - 1]}–{MONTH_SHORT[month]} {year}"


def spoken(key: str) -> str:
    """Russian, for announcements: "ноябрь и декабрь"."""
    _, month = parse(key)
    return f"{MONTH_LONG[month - 1]} и {MONTH_LONG[month]}"


def all_keys_around(today: date, back: int = 6, ahead: int = 2) -> list[str]:
    cur = key_for(today)
    return [shift(cur, n) for n in range(ahead, -back - 1, -1)]


def resolve(day_cfg: dict, library: list[dict], when: date) -> dict | None:
    """The playlist ``day_cfg`` plays on ``when``.

    Returns ``{"url", "name", "period", "period_label", "note"}`` or None when nothing fits.
    """
    if day_cfg.get("source") == "fixed":
        url = (day_cfg.get("playlist_url") or "").strip()
        if not url:
            return None
        return {"url": url, "name": day_cfg.get("playlist_name") or "", "period": None,
                "period_label": "Fixed playlist", "note": None}

    current = key_for(when)
    available = sorted(
        (e for e in library if e.get("url") and e.get("period") and e["period"] <= current),
        key=lambda e: e["period"],
        reverse=True,
    )
    offset = int(day_cfg.get("rotation_offset") or 0)
    if offset >= len(available):
        return None
    entry = available[offset]
    wanted = shift(current, -offset)
    note = None
    if entry["period"] != wanted:
        note = f"No {label(wanted)} playlist yet, so this uses {label(entry['period'])}."
    return {
        "url": entry["url"],
        "name": entry.get("name") or label(entry["period"]),
        "period": entry["period"],
        "period_label": label(entry["period"]),
        "note": note,
    }
