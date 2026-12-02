"""Pure helpers for turning YouTube titles into artist/title and scoring search results."""

from __future__ import annotations

import re

_NOISE = re.compile(
    r"\s*[\(\[][^\)\]]*(official|video|audio|lyric|lyrics|visuali[sz]er|remaster(ed)?|hd|4k|mv|music video|explicit)[^\)\]]*[\)\]]",
    re.I,
)
_DASH = re.compile(r"^(.+?)\s+[-–—|]\s+(.+)$")
_CHANNEL_SUFFIX = re.compile(r"\s*(vevo|official|- topic|music|tv)\s*$", re.I)
_NON_WORD = re.compile(r"[\W_]+")  # Unicode-aware: keeps Cyrillic, accents, etc.
_ISO_DUR = re.compile(r"^P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$")

BAD_WORDS = ("live", "cover", "karaoke", "remix", "sped up", "slowed", "8d", "nightcore", "reverb",
             "instrumental", "acoustic", "piano version", "reaction", "tutorial", "1 hour", "loop")
_BAD = {w: re.compile(rf"(?<!\w){re.escape(w)}(?!\w)", re.I) for w in BAD_WORDS}
# Not radio material when it comes from a recommendation service.
_NOT_A_SONG = re.compile(
    r"(?<!\w)(remix|instrumental|karaoke|live|demo|acoustic|untitled|intro|outro|interlude|skit|"
    r"sped up|slowed|nightcore|8d|a cappella|acapella|minus|минус)(?!\w)",
    re.I,
)


def clean(text: str) -> str:
    return re.sub(r"\s+", " ", _NOISE.sub("", text or "")).strip(" -–|")


def norm(text: str) -> str:
    return _NON_WORD.sub("", (text or "").casefold())


def is_clean_title(title: str) -> bool:
    """False for remixes, live/instrumental versions, '[untitled]' and the like."""
    return bool(title and title.strip()) and not _NOT_A_SONG.search(title)


def split_artist_title(video_title: str, channel: str) -> tuple[str, str]:
    """Best guess at (artist, song title) from a YouTube video title and channel name."""
    channel = (channel or "").strip()
    title = clean(video_title)
    if channel.endswith(" - Topic"):  # YouTube Music auto-generated "Artist - Topic" channels
        return channel[: -len(" - Topic")], title
    m = _DASH.match(title)
    if m:
        return m.group(1).strip(), clean(m.group(2))
    artist = _CHANNEL_SUFFIX.sub("", channel).strip() or channel or "Unknown artist"
    return artist, title


def iso_duration(value: str) -> float:
    """'PT3M45S' -> 225."""
    m = _ISO_DUR.match(value or "")
    if not m:
        return 0.0
    d, h, mi, s = (int(x) if x else 0 for x in m.groups())
    return float(((d * 24 + h) * 60 + mi) * 60 + s)


def score_result(want_artist: str, want_title: str, cand_title: str, cand_channel: str,
                 cand_duration: float, want_duration: float = 0.0) -> float:
    """How likely a search result is the studio version of the wanted song."""
    ct, cc = norm(cand_title), norm(cand_channel)
    wt, wa = norm(want_title), norm(want_artist.split(",")[0])
    score = 0.0
    if wt and wt in ct:
        score += 3
    if wa and (wa in ct or wa in cc):
        score += 2
    if cand_channel.endswith(" - Topic"):
        score += 2
    elif "vevo" in cc:
        score += 1
    for rx in _BAD.values():
        if rx.search(cand_title) and not rx.search(want_title):
            score -= 4
    if want_duration and cand_duration:
        diff = abs(cand_duration - want_duration)
        score += 2 if diff <= 15 else (-2 if diff > 60 else 0)
    if cand_duration and (cand_duration < 60 or cand_duration > 900):
        score -= 3
    return score
