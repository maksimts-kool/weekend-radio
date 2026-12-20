"""Audio cache: download with yt-dlp, trim silence, normalise loudness, encode to Opus."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from pathlib import Path

from . import config, ytdlp

log = logging.getLogger("radio.media")

# Mastering target, close to what YouTube Music plays at: a phone at 100% is as loud as there.
TARGET_LUFS = -10.5
TARGET_TP = -0.8
TARGET_LRA = 9.0
AUDIO_VERSION = "v2"  # bump when the mastering changes: cached songs are then re-mastered
_download_sem = asyncio.Semaphore(2)  # few at once: encoding must not starve Liquidsoap's real-time clock
_SILENCE_START = re.compile(r"silence_start:\s*([\d.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*([\d.]+)")
_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):([\d.]+)")
_LOUDNORM_JSON = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}")


class MediaError(Exception):
    pass


_UNAVAILABLE = (
    "video unavailable", "not available", "private video", "blocked it in your country", "removed by the uploader",
    "has been removed", "no longer available", "members-only", "join this channel",
)


def is_unavailable_error(exc: Exception | str) -> bool:
    """True when the video itself can't be played (geo-blocked, private, removed, members-only).

    Bot checks, network problems and ffmpeg failures are not about the video: another upload
    of the same song would fail the same way, so they return False.
    """
    msg = " ".join(str(exc).split()).lower()
    if ("not a bot" in msg or "confirm you" in msg or "ffmpeg" in msg or "ffprobe" in msg
            or "timed out" in msg):
        return False
    return any(p in msg for p in _UNAVAILABLE)


def audio_path(video_id: str) -> Path:
    return config.AUDIO_DIR / f"{video_id}.{AUDIO_VERSION}.opus"


def rel(path: Path) -> str:
    return str(path.relative_to(config.DATA_DIR))


async def run(*args: str, timeout: float = 600) -> tuple[int, str]:
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
    )
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise MediaError(f"{args[0]} timed out")
    return proc.returncode or 0, out.decode("utf-8", "replace")


async def decode_mono(path: Path, sr: int = 8000):
    """Whole file as a mono int16 numpy array at ``sr`` Hz (for analysis, e.g. finding a hook)."""
    import numpy as np

    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error", "-threads", "1", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "s16le", "-",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
    )
    data, _ = await proc.communicate()
    return np.frombuffer(data, dtype="<i2")


async def probe_duration(path: Path) -> float:
    code, out = await run(
        "ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path), timeout=60
    )
    try:
        return float(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise MediaError(f"ffprobe could not read {path.name}")


def _ytdlp_download(video_id: str) -> Path:
    from yt_dlp import YoutubeDL  # imported lazily: picks up an auto-updated copy

    opts = {
        **ytdlp.base_opts("cookies.txt"),
        "format": "bestaudio/best",
        "outtmpl": str(config.RAW_DIR / "%(id)s.%(ext)s"),
        "noprogress": True,
        "noplaylist": True,
        "retries": 3,
        "fragment_retries": 3,
    }
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"https://music.youtube.com/watch?v={video_id}", download=True)
        path = Path(ydl.prepare_filename(info))
    if not path.exists():
        matches = list(config.RAW_DIR.glob(f"{video_id}.*"))
        if not matches:
            raise MediaError("yt-dlp finished but no file was written")
        path = matches[0]
    return path


async def _silence_bounds(path: Path) -> tuple[float, float]:
    """(start, end) of the audible part, cutting leading/trailing silence."""
    code, out = await run(
        "ffmpeg", "-hide_banner", "-nostats", "-threads", "1", "-i", str(path), "-vn",
        "-af", "silencedetect=noise=-50dB:d=0.4", "-f", "null", "-",
    )
    m = _DURATION.search(out)
    total = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
    starts = [float(x) for x in _SILENCE_START.findall(out)]
    ends = [float(x) for x in _SILENCE_END.findall(out)]
    begin, end = 0.0, total
    if starts and starts[0] < 0.05 and ends:
        begin = ends[0]
    if starts and (len(ends) < len(starts) or (ends and ends[-1] >= total - 0.05)):
        last_start = starts[-1]
        if last_start > begin + 10:
            end = last_start
    return max(0.0, begin - 0.05), end


async def _normalise(src: Path, dst: Path) -> None:
    """Trim silence and master to TARGET_LUFS with two-pass linear EBU R128 loudnorm + limiter."""
    begin, end = await _silence_bounds(src)
    tmp = dst.with_name(dst.stem + ".part.opus")
    source = ["-hide_banner", "-nostats", "-threads", "1"]
    if begin > 0:
        source += ["-ss", f"{begin:.3f}"]
    source += ["-i", str(src)]
    if end > begin:
        source += ["-t", f"{end - begin:.3f}"]
    target = f"I={TARGET_LUFS}:TP={TARGET_TP}:LRA={TARGET_LRA}"

    # Pass 1: measure the trimmed range.
    _, measure_out = await run("ffmpeg", *source, "-vn", "-af", f"loudnorm={target}:print_format=json",
                               "-f", "null", "-", timeout=900)
    limit = 10 ** (TARGET_TP / 20.0)
    limiter = f"alimiter=limit={limit:.4f}:level=false:attack=5:release=50"
    af = f"loudnorm={target},{limiter},aresample=48000,afade=t=in:d=0.05"  # single pass fallback
    m = _LOUDNORM_JSON.search(measure_out)
    if m:
        try:
            st = json.loads(m.group(0))
            if "-inf" not in str(st.get("input_i", "-inf")):
                af = (
                    f"loudnorm={target}:measured_I={st['input_i']}:measured_TP={st['input_tp']}:"
                    f"measured_LRA={st['input_lra']}:measured_thresh={st['input_thresh']}:"
                    f"offset={st['target_offset']}:linear=true,{limiter},aresample=48000,afade=t=in:d=0.05"
                )
        except (ValueError, KeyError):
            pass

    # Pass 2: apply and encode.
    code, out = await run(
        "ffmpeg", *source, "-vn", "-af", af, "-ac", "2", "-threads", "1", "-c:a", "libopus", "-b:a", "160k", "-y", str(tmp),
        timeout=900,
    )
    if code != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise MediaError(f"ffmpeg failed: {out.strip()[-300:]}")
    os.replace(tmp, dst)


async def ensure_track(video_id: str) -> tuple[Path, float]:
    """Make sure ``video_id`` is in the audio cache. Returns (path, duration)."""
    dst = audio_path(video_id)
    if dst.exists() and dst.stat().st_size > 1000:
        os.utime(dst)  # mark as recently used for cache cleanup
        return dst, await probe_duration(dst)
    async with _download_sem:
        if dst.exists() and dst.stat().st_size > 1000:
            return dst, await probe_duration(dst)
        t0 = time.monotonic()
        # Songs cached with the old, quieter mastering are upgraded locally: no new download.
        legacy = config.AUDIO_DIR / f"{video_id}.opus"
        if legacy.exists() and legacy.stat().st_size > 1000:
            try:
                await _normalise(legacy, dst)
            except MediaError as exc:
                log.warning("Could not re-master cached %s (%s); downloading it again", video_id, exc)
            else:
                # Keep the legacy file: a prepared or live show may still reference it. It is pruned
                # by cleanup_cache once unused for cache_days.
                duration = await probe_duration(dst)
                log.info("Re-mastered cached %s (%.0fs audio) in %.1fs", video_id, duration, time.monotonic() - t0)
                return dst, duration
        try:
            raw = await asyncio.to_thread(_ytdlp_download, video_id)
        except Exception as exc:
            raise MediaError(f"download failed: {ytdlp.describe_error(exc)}") from exc
        try:
            await _normalise(raw, dst)
        finally:
            raw.unlink(missing_ok=True)
        duration = await probe_duration(dst)
        log.info("Cached %s (%.0fs audio) in %.1fs", video_id, duration, time.monotonic() - t0)
        return dst, duration


def cleanup_cache(max_age_days: int, keep: set[str]) -> int:
    """Delete cached audio not used for ``max_age_days`` (except files in ``keep``)."""
    cutoff = time.time() - max_age_days * 86400
    removed = 0
    for folder in (config.AUDIO_DIR, config.TTS_DIR):
        for f in folder.glob("*.opus"):
            if rel(f) in keep:
                continue
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
                    removed += 1
            except FileNotFoundError:
                pass
    for f in config.COVERS_DIR.glob("*.jpg"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except FileNotFoundError:
            pass
    for f in config.RAW_DIR.glob("*"):
        if f.stat().st_mtime < time.time() - 86400:
            f.unlink(missing_ok=True)
    return removed
