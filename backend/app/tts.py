"""The station's voice: Piper TTS (neural, offline; espeak-ng fallback) plus radio production.

* **Announcements**: warm FM broadcast voice chain (chest warmth, room-mud cut, presence,
  smooth leveling, subtle stereo studio reflection) over an instrumental music bed with
  140 ms lookahead ducking and two-pass linear EBU R128 loudness normalization.
* **Jingles**: crisp, wide station IDs with silky air-riser, clean sub impact, static stereo
  micro-widening, sidechain-ducked ping-pong echo throw, and multiband vocal-pocket ducking
  when riding on a song's chorus hook.

Everything is loudness-matched to the music, encoded to Opus and cached by content hash.
Your own ``bed.mp3`` and ``jingles/*.mp3`` in ``/data/assets`` replace the generated sound.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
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

DEFAULT_VOICE = "ru_RU-irina-medium"

VOICES = [
    ("ru_RU-irina-medium", "Ирина — тёплый, чистый (рекомендуется)"),
    ("ru_RU-ruslan-medium", "Руслан — глубокий мужской баритон"),
    ("ru_RU-denis-medium", "Денис — мягкий мужской"),
    ("ru_RU-dmitri-medium", "Дмитрий — классический мужской"),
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
    ("ru_RU-irina-medium", "Irina (Russian, female)"),
    ("ru_RU-ruslan-medium", "Ruslan (Russian, male)"),
    ("ru_RU-dmitri-medium", "Dmitri (Russian, male)"),
    ("", "Off: transliterate (S chistogo lista)"),
]

_HF = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
_CYRILLIC_RUN = re.compile(r"[\u0400-\u04FF]+(?:[\s\-–'’]+[\u0400-\u04FF]+)*")
_LETTER = re.compile(r"[^\W\d_]")
_ACRONYM_HYPHENS = re.compile(r"\b([А-ЯЁа-яё]{1,3})(?:-[А-ЯЁа-яё]{1,3})+\b")
_CYR_AMP = re.compile(r"([\u0400-\u04FF0-9])\s*&\s*([\u0400-\u04FF])|([\u0400-\u04FF])\s*&\s*([\u0400-\u04FF0-9])")
_LAT_AMP = re.compile(r"([A-Za-z0-9])\s*&\s*([A-Za-z])")
_LOUDNORM_JSON = re.compile(r"\{[^{}]*\"input_i\"[^{}]*\}")

_TRANSLIT = dict(zip(
    "абвгдеёжзийклмнопрстуфхцчшщъыьэюяіїєґ",
    ["a", "b", "v", "g", "d", "e", "yo", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t",
     "u", "f", "kh", "ts", "ch", "sh", "shch", "", "y", "", "e", "yu", "ya", "i", "yi", "ye", "g"],
))


def prepare_speech(text: str) -> str:
    """Clean up text quirks that trip TTS phonemizers (hyphenated letter-acronyms, '&', stylizations)."""
    s = _ACRONYM_HYPHENS.sub(lambda m: m.group(0).replace("-", " "), text or "")
    s = _CYR_AMP.sub(lambda m: f"{m.group(1) or m.group(3)} и {m.group(2) or m.group(4)}", s)
    s = _LAT_AMP.sub(r"\1 and \2", s)
    s = re.sub(r"\bWeeknd\b", "Weekend", s, flags=re.IGNORECASE)
    return s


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


def _piper_wav(text: str, voice: str, out: Path, jingle: bool = False) -> None:
    try:
        from piper_tts import PiperVoice, SynthesisConfig
    except ImportError:
        from piper import PiperVoice  # type: ignore[no-redef]
        try:
            from piper import SynthesisConfig  # type: ignore[no-redef]
        except ImportError:
            SynthesisConfig = None  # type: ignore[assignment]

    spoken = prepare_speech(text)
    pause_sec = 0.16 if jingle else 0.28
    syn_cfg = (
        SynthesisConfig(
            length_scale=0.92 if jingle else 0.96,
            noise_scale=0.58,
            noise_w_scale=0.36,
        )
        if SynthesisConfig is not None
        else None
    )

    with _voice_lock:
        pv = _voice_cache.get(voice)
        if pv is None:
            pv = PiperVoice.load(str(_ensure_voice(voice)))
            _voice_cache[voice] = pv

        sr = int(getattr(getattr(pv, "config", None), "sample_rate", 22050))
        if syn_cfg is not None:
            chunks = list(pv.synthesize(spoken, syn_config=syn_cfg))
            gap = b"\x00\x00" * int(sr * pause_sec)
            pcm_parts: list[bytes] = []
            for idx, chunk in enumerate(chunks):
                if idx > 0 and gap:
                    pcm_parts.append(gap)
                sr = chunk.sample_rate
                pcm_parts.append(chunk.audio_int16_bytes)
            with wave.open(str(out), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(sr)
                wf.writeframes(b"".join(pcm_parts) if pcm_parts else b"\x00\x00" * int(sr * 0.1))
        else:  # piper-tts < 1.3
            with wave.open(str(out), "wb") as wf:
                pv.synthesize(spoken, wf)


_CYRILLIC_LANGS = {"ru", "uk", "be", "bg", "sr", "mk", "kk"}


def _voice_lang(voice: str) -> str:
    return (voice or "en").split("_")[0].split("-")[0].lower()


async def _espeak_wav(text: str, voice: str, out: Path, jingle: bool = False) -> None:
    lang = _voice_lang(voice)
    speed = "168" if jingle else "158"
    spoken = prepare_speech(text)
    for v in (lang, "en-us"):
        code, msg = await run("espeak-ng", "-v", v, "-s", speed, "-p", "46", "-w", str(out), spoken)
        if code == 0:
            return
    raise MediaError(f"espeak-ng failed: {msg}")


async def _mixed_piper_wav(text: str, voice: str, cyrillic_voice: str, out: Path, jingle: bool = False) -> None:
    """Latin parts with the main voice, Cyrillic names/titles with a Russian voice, joined."""
    parts: list[Path] = []
    try:
        for i, (seg, cyr) in enumerate(split_scripts(text)):
            if not _LETTER.search(seg):
                continue  # punctuation only
            part = out.with_name(f"{out.stem}.part{i}.wav")
            await asyncio.to_thread(_piper_wav, seg.strip(), cyrillic_voice if cyr else voice, part, jingle)
            parts.append(part)
        if not parts:
            raise MediaError("nothing to say")
        chain = "".join(f"[{i}:a]aresample=22050,aformat=channel_layouts=mono[a{i}];" for i in range(len(parts)))
        chain += "".join(f"[a{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}:v=0:a=1[out]"
        args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
        for part in parts:
            args += ["-threads", "1", "-i", str(part)]
        code, msg = await run(*args, "-filter_complex", chain, "-map", "[out]", "-threads", "1", str(out))
        if code != 0:
            raise MediaError(f"joining voices failed: {msg.strip()[-200:]}")
    finally:
        for part in parts:
            part.unlink(missing_ok=True)


async def speech_wav(
    text: str, engine: str, voice: str, out: Path, cyrillic_voice: str = "", jingle: bool = False
) -> str:
    """Synthesize ``text`` to ``out`` and return the engine actually used."""
    if _voice_lang(voice) in _CYRILLIC_LANGS:
        # A Russian voice reads Cyrillic natively and English names with English sounds.
        if engine == "piper":
            try:
                await asyncio.to_thread(_piper_wav, text, voice, out, jingle)
                return "piper"
            except Exception as exc:
                log.warning("Piper failed (%s), falling back to espeak-ng", exc)
        await _espeak_wav(text, voice, out, jingle)
        return "espeak"
    has_cyrillic = bool(_CYRILLIC_RUN.search(text))
    if engine == "piper":
        if has_cyrillic and cyrillic_voice:
            try:
                await _mixed_piper_wav(text, voice, cyrillic_voice, out, jingle)
                return "piper"
            except Exception as exc:
                log.warning("Russian voice failed (%s), transliterating instead", exc)
        try:
            await asyncio.to_thread(_piper_wav, transliterate(text), voice, out, jingle)
            return "piper"
        except Exception as exc:
            log.warning("Piper failed (%s), falling back to espeak-ng", exc)
    await _espeak_wav(transliterate(text), voice, out, jingle)
    return "espeak"


# ---------------------------------------------------------------- production

_AUDIO_EXT = ("mp3", "wav", "ogg", "opus", "m4a", "flac")
MIX_VERSION = 11  # bump when the mix below changes, so cached announcements are re-rendered


def voice_fx(voice: str = "") -> str:
    """FM broadcast voice chain: chest warmth, anti-mud cut, VITS de-harsh, crisp presence & soft leveling."""
    if "ruslan" in (voice or ""):
        eq = (
            "highpass=f=85:poles=2,"
            "equalizer=f=130:t=q:w=1.2:g=1.5,"
            "equalizer=f=280:t=q:w=1.1:g=-4.0,"
            "equalizer=f=3150:t=q:w=1.8:g=-1.2,"
            "equalizer=f=4400:t=q:w=1.0:g=3.4,"
            "treble=f=7000:g=2.8,"
        )
    else:
        eq = (
            "highpass=f=80:poles=2,"
            "equalizer=f=135:t=q:w=1.1:g=2.2,"
            "equalizer=f=330:t=q:w=1.4:g=-2.4,"
            "equalizer=f=3150:t=q:w=1.8:g=-1.8,"
            "equalizer=f=4800:t=q:w=1.0:g=2.2,"
            "treble=f=7500:g=1.8,"
        )
    return (
        eq
        + "acompressor=threshold=-20dB:ratio=3.2:attack=10:release=180:makeup=4dB:knee=4dB,"
        + "alimiter=limit=0.88:level=false:attack=5:release=50"
    )


def jingle_voice_fx(voice: str = "") -> str:
    """Punchy, upfront station-ID voice EQ & compression (without pitch-shift or chorus wobble)."""
    mud_cut = "-4.0" if "ruslan" in (voice or "") else "-2.5"
    pres_gain = "3.8" if "ruslan" in (voice or "") else "3.0"
    return (
        "highpass=f=90:poles=2,"
        "equalizer=f=130:t=q:w=1.1:g=2.4,"
        f"equalizer=f=310:t=q:w=1.2:g={mud_cut},"
        "equalizer=f=3150:t=q:w=1.8:g=-1.5,"
        f"equalizer=f=4600:t=q:w=1.0:g={pres_gain},"
        "treble=f=7200:g=2.4,"
        "acompressor=threshold=-22dB:ratio=4.2:attack=6:release=140:makeup=5dB:knee=4dB,"
        "alimiter=limit=0.90:level=false:attack=4:release=40"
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


async def assets(bed_style: str = "lounge") -> dict[str, Path]:
    return await asyncio.to_thread(sound.ensure_assets, config.ASSETS_DIR, bed_style)


def _key(*parts: object) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


async def _encode(
    args: list[str], chain: str, dst: Path, target_i: float = -15.0, target_tp: float = -1.5, lra: float = 9.0
) -> None:
    """Render filtergraph and master with two-pass linear EBU R128 loudness (prevents AGC pumping on fades)."""
    mix_wav = config.TMP_DIR / f"{dst.stem}.{os.getpid()}.{threading.get_ident()}.mix.wav"
    tmp_dst = dst.with_name(f"{dst.stem}.part{dst.suffix}")
    codec = ["-c:a", "libopus", "-b:a", "160k"] if dst.suffix == ".opus" else ["-c:a", "libmp3lame", "-b:a", "192k"]
    try:
        code, out = await run(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-threads", "1", *args,
            "-filter_complex", chain, "-map", "[out]", "-ac", "2", "-ar", "48000", "-threads", "1",
            "-c:a", "pcm_f32le", str(mix_wav),
        )
        if code != 0 or not mix_wav.exists():
            raise MediaError(f"ffmpeg failed rendering mix: {out.strip()[-300:]}")

        # Pass 1: measure true integrated loudness so linear gain preserves fade-in/out shapes cleanly
        _, measure_out = await run(
            "ffmpeg", "-hide_banner", "-nostats", "-threads", "1", "-i", str(mix_wav),
            "-af", f"loudnorm=I={target_i}:TP={target_tp}:LRA={lra}:print_format=json",
            "-f", "null", "-",
        )
        af = f"loudnorm=I={target_i}:TP={target_tp}:LRA={lra},aresample=48000"
        m = _LOUDNORM_JSON.search(measure_out)
        if m:
            try:
                st = json.loads(m.group(0))
                if "-inf" not in str(st.get("input_i", "-inf")):
                    limit = 10 ** (target_tp / 20.0)
                    af = (
                        f"loudnorm=I={target_i}:TP={target_tp}:LRA={lra}:"
                        f"measured_I={st['input_i']}:measured_TP={st['input_tp']}:"
                        f"measured_LRA={st['input_lra']}:measured_thresh={st['input_thresh']}:"
                        f"offset={st['target_offset']}:linear=true,"
                        f"alimiter=limit={limit:.4f}:level=false:attack=5:release=50,aresample=48000"
                    )
            except (ValueError, KeyError):
                pass

        code, out = await run(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-threads", "1", "-i", str(mix_wav),
            "-af", af, "-ac", "2", "-threads", "1", *codec, str(tmp_dst),
        )
        if code != 0 or not tmp_dst.exists():
            raise MediaError(f"ffmpeg failed mastering voice: {out.strip()[-300:]}")
        os.replace(tmp_dst, dst)
    except Exception:
        tmp_dst.unlink(missing_ok=True)
        dst.unlink(missing_ok=True)
        raise
    finally:
        mix_wav.unlink(missing_ok=True)


async def render_announcement(text: str, settings: dict, out_path: Path | None = None) -> tuple[Path, float]:
    """Announcer over the music bed. Returns (path, duration)."""
    engine = settings.get("tts_engine", "piper")
    voice = settings.get("voice") or DEFAULT_VOICE
    cyr_voice = settings.get("voice_cyrillic", "")
    use_bed = bool(settings.get("music_bed", True))
    bed_style = str(settings.get("bed_style") or "lounge")
    if bed_style not in sound.BED_STYLES:
        bed_style = "lounge"
    bed = custom_bed() if use_bed else None
    bed_tag = f"{bed.name}:{bed.stat().st_mtime}" if bed else f"{sound.VERSION}:{bed_style}"
    dst = out_path or config.TTS_DIR / (
        f"{_key('ann', MIX_VERSION, engine, voice, cyr_voice, use_bed, bed_tag, text)}.opus"
    )
    if out_path is None and dst.exists():
        os.utime(dst)
        return dst, await probe_duration(dst)

    wav = config.TMP_DIR / f"{dst.stem}.wav"
    await speech_wav(text, engine, voice, wav, cyr_voice, jingle=False)
    try:
        talk = await probe_duration(wav)
        vfx = voice_fx(voice)
        if use_bed:
            bed = bed or (await assets(bed_style))["bed"]
            lead, tail = 2.2, 2.5  # room for Liquidsoap crossfade before & after speech
            total = lead + talk + tail
            voice_ms = int(lead * 1000)
            sc_ms = max(0, voice_ms - 140)  # 140 ms lookahead ducking
            chain = (
                f"[0:a]aresample=48000,aformat=channel_layouts=mono,{vfx},asplit=2[vm][vsc];"
                "[vm]pan=stereo|c0=c0|c1=c0,asplit=2[vdry][vwet0];"
                "[vwet0]highpass=f=250,lowpass=f=3600,adelay=17|23,volume=0.06[vwet];"
                f"[vdry][vwet]amix=inputs=2:normalize=0,volume=1.35,adelay={voice_ms}:all=1,apad=whole_dur={total:.2f}[v];"
                f"[vsc]pan=stereo|c0=c0|c1=c0,volume=1.5,adelay={sc_ms}:all=1,apad=whole_dur={total:.2f}[sc];"
                f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.2f},volume=0.42[b];"
                "[b][sc]sidechaincompress=threshold=0.025:ratio=3.6:attack=85:release=900:knee=6[duck];"
                f"[duck]afade=t=in:d=1.1:curve=qsin,afade=t=out:st={total - 2.1:.2f}:d=2.1:curve=qsin[bedout];"
                "[v][bedout]amix=inputs=2:normalize=0:duration=longest[out]"
            )
            await _encode(["-i", str(wav), "-stream_loop", "-1", "-i", str(bed)], chain, dst,
                          target_i=-11.0, target_tp=-1.0, lra=9.0)
        else:
            chain = (
                f"[0:a]aresample=48000,aformat=channel_layouts=mono,{vfx},"
                "pan=stereo|c0=c0|c1=c0,asplit=2[vdry][vwet0];"
                "[vwet0]highpass=f=250,lowpass=f=3600,adelay=17|23,volume=0.06[vwet];"
                "[vdry][vwet]amix=inputs=2:normalize=0,apad=pad_dur=0.6[out]"
            )
            await _encode(["-i", str(wav)], chain, dst, target_i=-11.2, target_tp=-1.0, lra=7.0)
    finally:
        wav.unlink(missing_ok=True)
    return dst, await probe_duration(dst)


async def render_jingle(
    text: str, settings: dict, seed: int = 1, music: Path | None = None, out_path: Path | None = None
) -> tuple[Path, float]:
    """A produced station ID. Returns (path, duration).

    With ``music`` (a song from the show) the jingle rides on that song's hook: the
    pre-chorus plays filtered under a silky air-riser, the chorus drops in at the impact with
    multiband vocal-pocket ducking (the song's bass & highs keep grooving while its lead vocals
    step out of the announcer's way), and swells back up under the stereo delay tail.
    """
    engine = settings.get("tts_engine", "piper")
    voice = settings.get("voice") or DEFAULT_VOICE
    use_song = music is not None and music.exists()
    dst = out_path or config.TTS_DIR / (
        f"{_key('jingle', MIX_VERSION, engine, voice, sound.VERSION, seed, music.name if use_song else '', text)}.opus"
    )
    if out_path is None and dst.exists():
        os.utime(dst)
        return dst, await probe_duration(dst)
    wav = config.TMP_DIR / f"{dst.stem}.wav"
    sfx_wav = config.TMP_DIR / f"{dst.stem}.sfx.wav"
    await speech_wav(text, engine, voice, wav, settings.get("voice_cyrillic", ""), jingle=True)
    try:
        voice_len = await probe_duration(wav)
        hit = 1.0  # the impact lands and the voice starts right after
        delay_ms = int(hit * 1000) + 25
        sc_ms = max(0, delay_ms - 100)
        jvfx = jingle_voice_fx(voice)
        if use_song:
            from .media import decode_mono

            total = hit + voice_len + 2.2
            hook = sound.find_hook(await decode_mono(music), 8000)
            song_from = max(0.0, hook - hit)
            await asyncio.to_thread(lambda: sound.write_wav(sfx_wav, sound.jingle_sfx(voice_len, hit, seed)))
            chain = (
                f"[0:a]aresample=48000,aformat=channel_layouts=mono,{jvfx},asplit=2[jm][jsc];"
                "[jm]pan=stereo|c0=c0|c1=c0,asplit=3[jdry][jwide0][jthrow0];"
                "[jwide0]highpass=f=300,lowpass=f=4800,adelay=11|17,volume=0.22[jwide];"
                f"[jdry][jwide]amix=inputs=2:normalize=0,volume=1.65,adelay={delay_ms}:all=1,apad=whole_dur={total:.2f}[v];"
                f"[jsc]pan=stereo|c0=c0|c1=c0,volume=2.2,adelay={sc_ms}:all=1,apad=whole_dur={total:.2f},asplit=3[sc_lo][sc_mid][sc_ec];"
                f"[jthrow0]highpass=f=600,lowpass=f=3200,adelay={delay_ms}:all=1,"
                "aecho=0.75:0.78:200|400:0.48|0.28,pan=stereo|c0=0.82*c0+0.18*c1|c1=0.18*c0+0.82*c1,"
                f"volume=0.52,apad=whole_dur={total:.2f}[throw_raw];"
                "[throw_raw][sc_ec]sidechaincompress=threshold=0.02:ratio=9:attack=5:release=240[t];"
                # Song: filtered build -> smooth crossfade into full chorus -> multiband vocal-pocket duck
                "[2:a]aresample=48000,aformat=channel_layouts=stereo,asplit=2[s1][s2];"
                f"[s1]atrim=0:{hit + 0.04:.2f},asetpts=PTS-STARTPTS,highpass=f=380,lowpass=f=2400,"
                f"afade=t=in:d={hit * 0.85:.2f}:curve=qsin,volume=0.65[pre];"
                f"[s2]atrim={max(0.0, hit - 0.04):.2f}:{total:.2f},asetpts=PTS-STARTPTS,"
                f"afade=t=out:st={max(0.4, total - hit - 1.9):.2f}:d=1.9:curve=qsin[post];"
                "[pre][post]acrossfade=d=0.08:c1=tri:c2=tri,volume=0.88,asplit=3[sb_lo0][sb_mid0][sb_hi0];"
                "[sb_lo0]lowpass=f=250:poles=2[sb_lo];"
                "[sb_hi0]highpass=f=4500:poles=2[sb_hi];"
                "[sb_lo][sb_hi]amix=inputs=2:normalize=0[sb_edge];"
                "[sb_edge][sc_lo]sidechaincompress=threshold=0.03:ratio=2.4:attack=20:release=450[song_edge];"
                "[sb_mid0]highpass=f=250:poles=2,lowpass=f=4500:poles=2[sb_mid];"
                "[sb_mid][sc_mid]sidechaincompress=threshold=0.012:ratio=12:attack=12:release=680:knee=4[song_mid];"
                "[song_edge][song_mid]amix=inputs=2:normalize=0[songd];"
                f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.2f},volume=0.58[fx];"
                "[fx][songd][v][t]amix=inputs=4:normalize=0:duration=longest[out]"
            )
            inputs = ["-i", str(wav), "-i", str(sfx_wav), "-ss", f"{song_from:.2f}", "-t", f"{total:.2f}", "-i", str(music)]
        else:
            total = hit + voice_len + 2.6
            await asyncio.to_thread(lambda: sound.write_wav(sfx_wav, sound.jingle_backing(voice_len, hit, seed)))
            chain = (
                f"[0:a]aresample=48000,aformat=channel_layouts=mono,{jvfx},asplit=2[jm][jsc];"
                "[jm]pan=stereo|c0=c0|c1=c0,asplit=3[jdry][jwide0][jthrow0];"
                "[jwide0]highpass=f=300,lowpass=f=4800,adelay=11|17,volume=0.22[jwide];"
                f"[jdry][jwide]amix=inputs=2:normalize=0,volume=1.60,adelay={delay_ms}:all=1,apad=whole_dur={total:.2f}[v];"
                f"[jsc]pan=stereo|c0=c0|c1=c0,volume=2.0,adelay={sc_ms}:all=1,apad=whole_dur={total:.2f},asplit=2[sc_bg][sc_ec];"
                f"[jthrow0]highpass=f=600,lowpass=f=3200,adelay={delay_ms}:all=1,"
                "aecho=0.75:0.78:200|400:0.48|0.28,pan=stereo|c0=0.82*c0+0.18*c1|c1=0.18*c0+0.82*c1,"
                f"volume=0.52,apad=whole_dur={total:.2f}[throw_raw];"
                "[throw_raw][sc_ec]sidechaincompress=threshold=0.02:ratio=9:attack=5:release=240[t];"
                f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{total:.2f},volume=0.60[bg];"
                "[bg][sc_bg]sidechaincompress=threshold=0.025:ratio=3.8:attack=25:release=520[bgd];"
                "[bgd][v][t]amix=inputs=3:normalize=0:duration=longest[out]"
            )
            inputs = ["-i", str(wav), "-i", str(sfx_wav)]
        await _encode(inputs, chain, dst, target_i=-10.2, target_tp=-0.8, lra=8.0)
    finally:
        wav.unlink(missing_ok=True)
        sfx_wav.unlink(missing_ok=True)
    return dst, await probe_duration(dst)


async def preview_audio(text: str, settings: dict, kind: str = "announcement") -> Path:
    """Produced sample (MP3) for the control panel's live voice/bed/jingle preview."""
    if kind == "jingle":
        out = config.TMP_DIR / "jingle-preview.mp3"
        # Pick a cached song if available and jingle_music == 'songs', otherwise generated backing
        music = None
        if settings.get("jingle_music", "songs") == "songs":
            cached = sorted(config.AUDIO_DIR.glob("*.opus"), key=lambda p: p.stat().st_mtime, reverse=True)
            if cached:
                music = cached[0]
        await render_jingle(text, settings, seed=1, music=music, out_path=out)
        return out
    out = config.TMP_DIR / "announcement-preview.mp3"
    await render_announcement(text, settings, out_path=out)
    return out


async def preview_wav(text: str, settings: dict) -> Path:
    """Plain voice sample WAV."""
    out = config.TMP_DIR / "voice-preview.wav"
    await speech_wav(text, settings.get("tts_engine", "piper"), settings.get("voice") or DEFAULT_VOICE, out,
                     settings.get("voice_cyrillic", ""))
    return out
