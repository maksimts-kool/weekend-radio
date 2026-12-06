"""Announcement scripts (Russian): template variables and rendering. Pure functions."""

from __future__ import annotations

import random
import re
from datetime import datetime

# Radio hosts don't read out "(feat. …)", "(Original Mix)", "[Official Video]" and the like.
_SPEECH_NOISE = re.compile(r"\s*[\(\[][^\)\]]*[\)\]]")
_TRAILING_TAG = re.compile(
    r"\s+(?:(?:feat|ft)\.?\s+.*|[-–|]\s*(?:official\s+(?:music\s+)?(?:video|audio|lyric\s+video)|remaster(?:ed)?(?:\s+\d{4})?|radio\s+edit|original\s+mix))$"
    , re.IGNORECASE,
)
_SPACES = re.compile(r"\s+")

WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
WEEKDAYS_ON = ["в понедельник", "во вторник", "в среду", "в четверг", "в пятницу", "в субботу", "в воскресенье"]
_HOURS = {1: "час", 2: "два", 3: "три", 4: "четыре", 5: "пять", 6: "шесть"}


def plural(n: int, forms: tuple[str, str, str]) -> str:
    """Russian plural: plural(1, ("минута", "минуты", "минут")) -> "минута", 3 -> "минуты", 7 -> "минут"."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return forms[0]
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return forms[1]
    return forms[2]


def clean_title(title: str) -> str:
    """Title as an announcer would say it: without anything in brackets or video suffixes."""
    cleaned = _SPACES.sub(" ", _SPEECH_NOISE.sub("", title or "")).strip(" -–|")
    cleaned = _TRAILING_TAG.sub("", cleaned).strip(" -–|")
    return cleaned or (title or "")


def duration_words(minutes: float) -> str:
    """Fits "впереди {duration} музыки": 120 -> "два часа", 90 -> "полтора часа", 8 -> "8 минут"."""
    if minutes < 53:
        m = round(minutes / 5) * 5 if minutes >= 20 else max(1, round(minutes))
        return f"{m} {plural(m, ('минута', 'минуты', 'минут'))}"
    quarters = max(1, round(minutes / 15))
    hours, q = divmod(quarters, 4)
    if hours == 1 and q == 2:
        return "полтора часа"
    if q == 2:
        return f"{_HOURS.get(hours, hours)} с половиной {plural(hours, ('часа', 'часа', 'часов'))}"
    h = "час" if hours == 1 else f"{_HOURS.get(hours, hours)} {plural(hours, ('час', 'часа', 'часов'))}"
    return h if q == 0 else f"{h} {q * 15} минут"


def _part_of_day(hour: int) -> int:
    """0 утро, 1 день, 2 вечер, 3 ночь."""
    if 5 <= hour < 12:
        return 0
    if 12 <= hour < 17:
        return 1
    if 17 <= hour < 23:
        return 2
    return 3


def greeting(start: datetime) -> str:
    return ["Доброе утро", "Добрый день", "Добрый вечер", "Доброй ночи"][_part_of_day(start.hour)]


def daypart(start: datetime) -> str:
    return ["утро", "день", "вечер", "ночь"][_part_of_day(start.hour)]


def this_daypart(start: datetime) -> str:
    """Accusative, for "спасибо, что провели {this_daypart} с нами"."""
    return ["это утро", "этот день", "этот вечер", "эту ночь"][_part_of_day(start.hour)]


def weekday(dt: datetime) -> str:
    return WEEKDAYS[dt.weekday()]


def weekday_on(dt: datetime) -> str:
    return WEEKDAYS_ON[dt.weekday()]


def spoken_time(dt: datetime) -> str:
    """Like a radio host says it: "в 8 вечера", "в 7 30 вечера" (the voice reads digits as words)."""
    h12 = dt.hour % 12 or 12
    part = ["утра", "дня", "вечера", "ночи"][_part_of_day(dt.hour)]
    return f"в {h12} {part}" if dt.minute == 0 else f"в {h12} {dt.minute:02d} {part}"


def join_names(names: list[str], limit: int = 3) -> str:
    seen: list[str] = []
    for n in names:
        n = (n or "").split(",")[0].strip()
        if n and n.casefold() not in (s.casefold() for s in seen):
            seen.append(n)
        if len(seen) == limit:
            break
    if not seen:
        return "наш плейлист"
    if len(seen) == 1:
        return seen[0]
    return ", ".join(seen[:-1]) + " и " + seen[-1]


class _Safe(dict):
    def __missing__(self, key: str) -> str:
        return ""


def variants(template: str) -> list[str]:
    return [ln.strip() for ln in (template or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]


def render(template: str, values: dict, seed: str) -> str:
    """Pick one variant (one per line) deterministically and fill in the placeholders."""
    options = variants(template)
    if not options:
        return ""
    text = random.Random(seed).choice(options).format_map(_Safe(values))
    text = re.sub(r"\s+([.,!?])", r"\1", text)  # tidy spaces left by empty placeholders
    return _SPACES.sub(" ", text).strip()
