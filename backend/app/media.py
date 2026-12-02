"""Audio cache: download with yt-dlp, trim silence, normalise loudness, encode to Opus."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import shutil
import time
from pathlib import Path

from . import config

log = logging.getLogger("radio.media")

TARGET_LUFS = -14
_download_sem = asyncio.Semaphore(3)
_SILENCE_START = re.compile(r"silence_start:\s*([\d.]+)")
_SILENCE_END = re.compile(r"silence_end:\s*([\d.]+)")
_DURATION = re.compile(r"Duration:\s*(\d+):(\d+):([\d.]+)")


class MediaError(Exception):
    pass


def audio_path(video_id: str) -> Path:
    return config.AUDIO_DIR / f"{video_id}.opus"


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
        "ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(sr), "-f", "s16le", "-",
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
        "format": "bestaudio/best",
        "outtmpl": str(config.RAW_DIR / "%(id)s.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "noplaylist": True,
        "retries": 3,
        "fragment_retries": 3,
        "cachedir": str(config.DATA_DIR / "ytdlp-cache"),
    }
    if config.YTDLP_COOKIES.exists():
        # yt-dlp writes cookies back on exit, so give it a private copy.
        tmp = config.TMP_DIR / "cookies.txt"
        shutil.copyfile(config.YTDLP_COOKIES, tmp)
        opts["cookiefile"] = str(tmp)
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
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn",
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
    begin, end = await _silence_bounds(src)
    tmp = dst.with_name(dst.stem + ".part.opus")
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    if begin > 0:
        args += ["-ss", f"{begin:.3f}"]
    args += ["-i", str(src)]
    if end > begin:
        args += ["-t", f"{end - begin:.3f}"]
    args += [
        "-vn",
        "-af", f"loudnorm=I={TARGET_LUFS}:TP=-1.5:LRA=11,aresample=48000,"
               "afade=t=in:d=0.05",
        "-ac", "2", "-c:a", "libopus", "-b:a", "160k", str(tmp),
    ]
    code, out = await run(*args, timeout=900)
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
        try:
            raw = await asyncio.to_thread(_ytdlp_download, video_id)
        except Exception as exc:
            msg = str(exc).replace("\n", " ")
            raise MediaError(f"download failed: {msg[-300:]}") from exc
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
    for f in config.RAW_DIR.glob("*"):
        if f.stat().st_mtime < time.time() - 86400:
            f.unlink(missing_ok=True)
    return removed
