"""Weekly schedule maths: when is each show, which one is next."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta

DAY_NAMES = ("friday", "saturday", "sunday")
WEEKDAY_INDEX = {"friday": 4, "saturday": 5, "sunday": 6}


@dataclass(frozen=True)
class Occurrence:
    day: str
    start: datetime
    end: datetime
    duration_min: int

    @property
    def show_id(self) -> str:
        return show_id(self.day, self.start)


def show_id(day: str, start: datetime) -> str:
    return f"{start:%Y-%m-%d}-{day}"


def parse_hhmm(value: str) -> time:
    hh, mm = (value or "20:00").strip().split(":")[:2]
    return time(int(hh) % 24, int(mm) % 60)


def occurrences(days_cfg: dict, now: datetime, horizon_days: int = 8) -> list[Occurrence]:
    """Enabled show slots from yesterday (shows can cross midnight) up to ``horizon_days`` ahead."""
    tz = now.tzinfo
    out: list[Occurrence] = []
    for offset in range(-1, horizon_days + 1):
        date = (now + timedelta(days=offset)).date()
        for name in DAY_NAMES:
            cfg = days_cfg.get(name) or {}
            if not cfg.get("enabled") or date.weekday() != WEEKDAY_INDEX[name]:
                continue
            start = datetime.combine(date, parse_hhmm(cfg.get("start_time", "20:00")), tzinfo=tz)
            dur = int(cfg.get("duration_min") or 120)
            out.append(Occurrence(name, start, start + timedelta(minutes=dur), dur))
    out.sort(key=lambda o: o.start)
    return out


def current_or_next(days_cfg: dict, now: datetime) -> Occurrence | None:
    for occ in occurrences(days_cfg, now):
        if occ.end > now:
            return occ
    return None


def next_after(days_cfg: dict, after: datetime) -> Occurrence | None:
    for occ in occurrences(days_cfg, after):
        if occ.start > after:
            return occ
    return None
