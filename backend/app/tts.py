"""The station's voice: Piper TTS (neural, offline; espeak-ng fallback) plus radio production.

* **Announcements**: the announcer talks over an instrumental music bed that ducks under the
  voice (sidechain), with radio-style voice processing (EQ, compression, a little room).
* **Jingles**: short station IDs: whoosh → impact → deeper, punchier voice with echo.

Everything is loudness-matched to the music, encoded to Opus and cached by content hash.
Your own ``bed.mp3`` and ``jingles/*.mp3`` in ``/data/assets`` replace the generated sound.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import re
import threading
import urllib.request
import wave
from pathlib import Path

from . import config, sound
from .media import MediaError, probe_duration, run

log = logging.getLogger("radio.tts")

VOICES = [
    ("ru_RU-dmitri-medium", "Дмитрий (русский, мужской)"),
    ("ru_RU-ruslan-medium", "Руслан (русский, мужской)"),
    ("ru_RU-denis-medium", "Денис (русский, мужской)"),
    ("ru_RU-irina-medium", "Ирина (русский, женский)"),
    ("en_US-ryan-high", "Ryan (US, male)"),
    ("en_US-lessac-high", "Lessac (US, female)"),
    ("en_US-amy-medium", "Amy (US, female)"),
    ("en_US-joe-medium", "Joe (US, male)"),
    ("en_US-hfc_female-medium", "HFC (US, female)"),
    ("en_GB-alan-medium", "Alan (UK, male)"),
    ("en_GB-jenny_dioco-medium", "Jenny (UK, female)"),
    ("en_GB-northern_english_male-medium", "Northern English (UK, male)"),
]

# Voices for names/titles written in Cyrillic ("" = transliterate for the main voice).
CYRILLIC_VOICES = [
    ("ru_RU-dmitri-medium", "Dmitri (Russian, male)"),
    ("ru_RU-ruslan-medium", "Ruslan (Russian, male)"),
    ("ru_RU-irina-medium", "Irina (Russian, female)"),
    ("", "Off: transliterate (S chistogo lista)"),
]

_HF = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
_CYRILLIC_RUN = re.compile(r"[\u0400-\u04FF]+(?:[\s\-–'’]+[\u0400-\u04FF]+)*")
_LETTER = re.compile(r"[^\W\d_]")
_TRANSLIT = dict(zip(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюяіїєґ",
    ["a", "b", "v", "g", "d", "e", "yo", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
     "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya", "i", "yi", "ye", "g"],
))


def transliterate(text: str) -> str:
    """Cyrillic to Latin letters, so an English voice can read it ("Мумий Тролль" -> "Mumiy Troll")."""
    out = []
    for ch in text:
        low = ch.lower()
        if low in _TRANSLIT:
            lat = _TRANSLIT[low]
            out.append(lat.capitalize() if ch != low else lat)
        else:
            out.append(ch)
    return "".join(out)


def split_scripts(text: str) -> list[tuple[str, bool]]:
    """Split into (segment, is_cyrillic) runs: "Next, С чистого листа by Мумий Тролль." -> 5 parts."""
    parts: list[tuple[str, bool]] = []
    pos = 0
    for m in _CYRILLIC_RUN.finditer(text):
        if m.start() > pos:
            parts.append((text[pos:m.start()], False))
        parts.append((m.group(0), True))
        pos = m.end()
    if pos < len(text):
        parts.append((text[pos:], False))
    return [(seg, cyr) for seg, cyr in parts if seg.strip()]
_voice_cache: dict[str, object] = {}
_voice_lock = threading.Lock()


def _voice_url(voice: str) -> str:
    # en_US-ryan-high -> en/en_US/ryan/high/en_US-ryan-high
    lang, name, quality = voice.split("-", 2)
    family = lang.split("_")[0]
    return f"{_HF}/{family}/{lang}/{name}/{quality}/{voice}"


def _ensure_voice(voice: str) -> Path:
    model = config.VOICES_DIR / f"{voice}.onnx"
    meta = config.VOICES_DIR / f"{voice}.onnx.json"
    if model.exists() and meta.exists():
        return model
    log.info("Downloading Piper voice %s…", voice)
    base = _voice_url(voice)
    for url, dst in ((base + ".onnx.json", meta), (base + ".onnx", model)):
        tmp = dst.with_suffix(dst.suffix + ".part")
        urllib.request.urlretrieve(url, tmp)
        os.replace(tmp, dst)
    return model


def _piper_wav(text: str, voice: str, out: Path) -> None:
    from piper import PiperVoice

    with _voice_lock:
        pv = _voice_cache.get(voice)
        if pv is None:
            pv = PiperVoice.load(str(_ensure_voice(voice)))
            _voice_cache[voice] = pv
        with wave.open(str(out), "wb") as wf:
            if hasattr(pv, "synthesize_wav"):
                pv.synthesize_wav(text, wf)
            else:  # piper-tts < 1.3
                pv.synthesize(text, wf)


_CYRILLIC_LANGS = {"ru", "uk", "be", "bg", "sr", "mk", "kk"}


def _voice_lang(voice: str) -> str:
    return (voice or "en").split("_")[0].split("-")[0].lower()


async def _espeak_wav(text: str, voice: str, out: Path) -> None:
    lang = _voice_lang(voice)
    for v in (lang, "en-us"):
        code, msg = await run("espeak-ng", "-v", v, "-s", "165", "-w", str(out), text)
        if code == 0:
            return
    raise MediaError(f"espeak-ng failed: {msg}")


async def _mixed_piper_wav(text: str, voice: str, cyrillic_voice: str, out: Path) -> None:
    """Latin parts with the main voice, Cyrillic names/titles with a Russian voice, joined."""
    parts: list[Path] = []
    try:
        for i, (seg, cyr) in enumerate(split_scripts(text)):
            if not _LETTER.search(seg):
                continue  # punctuation only
            part = out.with_name(f"{out.stem}.part{i}.wav")
            await asyncio.to_thread(_piper_wav, seg.strip(), cyrillic_voice if cyr else voice, part)
            parts.append(part)
        if not parts:
            raise MediaError("nothing to say")
        chain = "".join(f"[{i}:a]aresample=22050,aformat=channel_layouts=mono[a{i}];" for i in range(len(parts)))
        chain += "".join(f"[a{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[out]"
        args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
        for part in parts:
            args += ["-i", str(part)]
        code, msg = await run(*args, "-filter_complex", chain, "-map", "[out]", str(out))
        if code != 0:
            raise MediaError(f"joining voices failed: {msg.strip()[-200:]}")
    finally:
        for part in parts:
            part.unlink(missing_ok=True)


async def speech_wav(text: str, engine: str, voice: str, out: Path, cyrillic_voice: str = "") -> str:
    """Synthesize ``text`` to ``out`` and return the engine actually used."""
    if _voice_lang(voice) in _CYRILLIC_LANGS:
        # A Russian voice reads Cyrillic natively and English names with English sounds.
        if engine == "piper":
            try:
                await asyncio.to_thread(_piper_wav, text, voice, out)
                return "piper"
            except Exception as exc:
                log.warning("Piper failed (%s), falling back to espeak-ng", exc)
        await _espeak_wav(text, voice, out)
        return "espeak"
    has_cyrillic = bool(_CYRILLIC_RUN.search(text))
    if engine == "piper":
        if has_cyrillic and cyrillic_voice:
            try:
                await _mixed_piper_wav(text, voice, cyrillic_voice, out)
                return "piper"
            except Exception as exc:
                log.warning("Russian voice failed (%s), transliterating instead", exc)
        try:
            await asyncio.to_thread(_piper_wav, transliterate(text), voice, out)
            return "piper"
        except Exception as exc:
            log.warning("Piper failed (%s), falling back to espeak-ng", exc)
    await _espeak_wav(transliterate(text), voice, out)
    return "espeak"


# ---------------------------------------------------------------- production

_AUDIO_EXT = ("mp3", "wav", "ogg", "opus", "m4a", "flac")
MIX_VERSION = 7  # bump when the mix below changes, so cached announcements are re-rendered
VOICE_FX = (  # radio announcer: cut rumble, warm low-mids, presence, steady level, a little room
    "highpass=f=85,equalizer=f=180:t=q:w=1:g=2,equalizer=f=3200:t=q:w=1.2:g=4,"
    "acompressor=threshold=0.06:ratio=4:attack=5:release=150:makeup=3,aecho=0.85:0.4:28:0.10"
)


def custom_bed() -> Path | None:
    for ext in _AUDIO_EXT:
        p = config.ASSETS_DIR / f"bed.{ext}"
        if p.exists():
            return p
    return None


def custom_jingles() -> list[Path]:
    folder = config.ASSETS_DIR / "jingles"
    return sorted(p for p in folder.glob("*") if p.suffix.lstrip(".").lower() in _AUDIO_EXT) if folder.exists() else []


async def assets() -> dict[str, Path]:
    return await asyncio.to_thread(sound.ensure_assets, config.ASSETS_DIR)


def _sample_rate(path: Path) -> int:
    with wave.open(str(path), "rb") as wf:
        return wf.getframerate()


def _key(*parts: object) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


async def _encode(args: list[str], chain: str, dst: Path) -> None:
    code, out = await run("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args,
                          "-filter_complex", chain, "-map", "[out]", "-ac", "2",
                          "-c:a", "libopus", "-b:a", "160k", str(dst))
    if code != 0:
        dst.unlink(missing_ok=True)
        raise MediaError(f"ffmpeg failed rendering voice: {out.strip()[-300:]}")


async def render_announcement(text: str, settings: dict) -> tuple[Path, float]:
    """Announcer over the music bed. Returns (path, duration)."""
    engine = settings.get("tts_engine", "piper")
    voice = settings.get("voice") or "ru_RU-dmitri-medium"
    cyr_voice = settings.get("voice_cyrillic", "")
    use_bed = bool(settings.get("music_bed", True))
    bed = custom_bed() if use_bed else None
    bed_tag = f"{bed.name}:{bed.stat().st_mtime}" if bed else sound.VERSION
    dst = config.TTS_DIR / f"{_key('ann', MIX_VERSION, engine, voice, cyr_voice, use_bed, bed_tag, text)}.opus"
    if dst.exists():
        os.utime(dst)
        return dst, await probe_duration(dst)

    wav = config.TMP_DIR / f"{dst.stem}.wav"
    await speech_wav(text, engine, voice, wav, cyr_voice)
    try:
        talk = await probe_duration(wav)
        if use_bed:
            bed = bed or (await assets())["bed"]
            lead, tail = 1.3, 1.8  # bed alone before the voice starts / after it ends
            total = lead + talk + tail
            chain = (
                f"[0:a]aresample=48000,aformat=channel_layouts=mono,{VOICE_FX},"
                f"pan=stereo|c0=c0|c1=c0,volume=1.4,adelay={int(lead * 1000)}:all=1,apad=pad_dur={tail},asplit=2[v][sc];"
                f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.2f},volume=0.2[b];"
                "[b][sc]sidechaincompress=threshold=0.02:ratio=9:attack=25:release=450[duck];"
                f"[duck]afade=t=in:d=0.6,afade=t=out:st={total - 1.6:.2f}:d=1.6[bedout];"
                "[v][bedout]amix=inputs=2:normalize=0:duration=longest,"
                "loudnorm=I=-14:TP=-1.5:LRA=9,aresample=48000[out]"
            )
            await _encode(["-i", str(wav), "-stream_loop", "-1", "-i", str(bed)], chain, dst)
        else:
            chain = (f"[0:a]aresample=48000,aformat=channel_layouts=mono,{VOICE_FX},pan=stereo|c0=c0|c1=c0,"
                     "apad=pad_dur=0.6,loudnorm=I=-15:TP=-1.5:LRA=7,aresample=48000[out]")
            await _encode(["-i", str(wav)], chain, dst)
    finally:
        wav.unlink(missing_ok=True)
    return dst, await probe_duration(dst)


JINGLE_VOICE = (  # 8% deeper and ~6% faster than the normal voice, punchy, with chorus and a short slap
    "highpass=f=90,equalizer=f=120:t=q:w=1:g=3,equalizer=f=3500:t=q:w=1.4:g=5,"
    "acompressor=threshold=0.05:ratio=6:attack=3:release=120:makeup=4,"
    "chorus=0.7:0.9:45|55:0.35|0.3:0.25|0.4:2|2.3,pan=stereo|c0=c0|c1=c0,aecho=0.85:0.5:90|140:0.25|0.18"
)
ECHO_THROW = "highpass=f=450,lowpass=f=3800,aecho=0.6:0.9:260|520|780|1040:0.55|0.4|0.28|0.18"


async def render_jingle(text: str, settings: dict, seed: int = 1, music: Path | None = None) -> tuple[Path, float]:
    """A produced station ID. Returns (path, duration).

    With ``music`` (a song from the show) the jingle rides on that song's hook: the
    pre-chorus plays filtered under the riser, the chorus drops in at the impact with the
    voice on top (song ducked), and fades out under the echo trail. Without it, a fully
    generated backing is used.
    """
    engine = settings.get("tts_engine", "piper")
    voice = settings.get("voice") or "ru_RU-dmitri-medium"
    use_song = music is not None and music.exists()
    dst = config.TTS_DIR / (
        f"{_key('jingle', MIX_VERSION, engine, voice, sound.VERSION, seed, music.name if use_song else '', text)}.opus"
    )
    if dst.exists():
        os.utime(dst)
        return dst, await probe_duration(dst)
    wav = config.TMP_DIR / f"{dst.stem}.wav"
    sfx_wav = config.TMP_DIR / f"{dst.stem}.sfx.wav"
    await speech_wav(text, engine, voice, wav, settings.get("voice_cyrillic", ""))
    try:
        sr = _sample_rate(wav)
        pitch, tempo = 0.92, 1.15
        voice_len = await probe_duration(wav) / pitch / tempo
        hit = 1.3  # the impact lands (and the voice starts) here
        total = hit + voice_len + 2.2
        delay = int(hit * 1000) + 40
        voice_chain = (
            f"[0:a]asetrate={sr * pitch:.0f},aresample=48000,atempo={tempo},aformat=channel_layouts=mono,"
            f"{JINGLE_VOICE},adelay={delay}:all=1,volume=3.0,asplit=3[v][vk][vt0];"
            f"[vt0]{ECHO_THROW},adelay=120:all=1,volume=0.27[t];"
        )
        if use_song:
            from .media import decode_mono

            hook = sound.find_hook(await decode_mono(music), 8000)
            song_from = max(0.0, hook - hit)
            await asyncio.to_thread(lambda: sound.write_wav(sfx_wav, sound.jingle_sfx(voice_len, hit, seed)))
            chain = voice_chain + (
                # the song: thin and filtered while it builds up, full at the impact, fading at the end
                "[2:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[s1][s2];"
                f"[s1]atrim=0:{hit:.2f},asetpts=PTS-STARTPTS,highpass=f=700,lowpass=f=2800,"
                f"afade=t=in:d={hit * 0.9:.2f},volume=0.7[pre];"
                f"[s2]atrim={hit:.2f}:{total:.2f},asetpts=PTS-STARTPTS,"
                f"afade=t=out:st={max(0.5, total - hit - 2.0):.2f}:d=2.0[post];"
                "[pre][post]concat=n=2:v=0:a=1,volume=0.8[song];"
                # pad the voice key to full length: sidechaincompress stops when its shorter input ends
                f"[vk]apad=whole_dur={total:.2f}[key];"
                "[song][key]sidechaincompress=threshold=0.02:ratio=8:attack=15:release=400[songd];"
                "[1:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.6[fx];"
                "[fx][songd][v][t]amix=inputs=4:normalize=0:duration=longest,"
                "loudnorm=I=-13:TP=-1.0:LRA=8,aresample=48000[out]"
            )
            inputs = ["-i", str(wav), "-i", str(sfx_wav), "-ss", f"{song_from:.2f}", "-t", f"{total:.2f}", "-i", str(music)]
        else:
            await asyncio.to_thread(lambda: sound.write_wav(sfx_wav, sound.jingle_backing(voice_len, hit, seed)))
            chain = voice_chain + (
                "[vk]anullsink;"
                "[1:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.55[b];"
                "[b][v][t]amix=inputs=3:normalize=0:duration=longest,"
                "loudnorm=I=-13:TP=-1.0:LRA=8,aresample=48000[out]"
            )
            inputs = ["-i", str(wav), "-i", str(sfx_wav)]
        await _encode(inputs, chain, dst)
    finally:
        wav.unlink(missing_ok=True)
        sfx_wav.unlink(missing_ok=True)
    return dst, await probe_duration(dst)


async def preview_wav(text: str, settings: dict) -> Path:
    """Plain voice sample for the control panel's voice test."""
    out = config.TMP_DIR / "voice-preview.wav"
    await speech_wav(text, settings.get("tts_engine", "piper"), settings.get("voice") or "ru_RU-dmitri-medium", out,
                     settings.get("voice_cyrillic", ""))
    return out
