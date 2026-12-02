"""Generated, royalty-free radio sound elements (numpy synth).

* ``bed``    – a seamless 8-bar instrumental loop (112 BPM, A minor: Am7 – Fmaj7 – Cmaj7 – G6)
               played under the announcer, like a radio talk bed.
* ``whoosh`` – a rising noise sweep that leads into a jingle.
* ``impact`` – a low boom + crash + chord stab that lands with the jingle voice.
* ``jingle_sfx`` – the sound effects around a jingle voice that rides on a real song's hook:
  riser (whoosh + snare roll) → impact + sub drop → swoosh out. No music of its own.
* ``jingle_backing`` – the fully generated alternative (adds a groove, laser and flourish).
* ``find_hook`` – where a song's chorus probably is (its loudest stretch after the intro).

Your own files in ``/data/assets`` (``bed.mp3``, ``jingles/*.mp3``) take precedence.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 44100
BPM = 112
BEAT = 60.0 / BPM
BAR = 4 * BEAT
VERSION = "v3"  # bump when the sound changes, so cached announcements are re-rendered

# (bass note, pad notes) as MIDI numbers, one chord per bar
PROGRESSION = [
    (45, [57, 60, 64, 67]),  # Am7
    (41, [53, 57, 60, 64]),  # Fmaj7
    (48, [60, 64, 67, 71]),  # Cmaj7
    (43, [55, 59, 62, 64]),  # G6
]


def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _t(seconds: float) -> np.ndarray:
    return np.arange(int(seconds * SR)) / SR


def _place(buf: np.ndarray, sig: np.ndarray, at: float, gain: float = 1.0) -> None:
    """Add a mono or stereo signal into a stereo buffer at time ``at`` (wrapping around = loopable)."""
    start = int(at * SR)
    if sig.ndim == 1:
        sig = np.stack([sig, sig], axis=1)
    n = len(buf)
    start %= n
    first = min(len(sig), n - start)
    buf[start:start + first] += sig[:first] * gain
    rest = sig[first:]
    while len(rest):  # wrap the tail around to the start, so the loop is seamless
        chunk = rest[:n]
        buf[:len(chunk)] += chunk * gain
        rest = rest[n:]


def _soft_saw(freq: float, t: np.ndarray, harmonics: int = 5) -> np.ndarray:
    out = np.zeros_like(t)
    for k in range(1, harmonics + 1):
        out += np.sin(2 * np.pi * freq * k * t) / k ** 1.6
    return out


def _adsr(t: np.ndarray, attack: float, release_at: float, release: float) -> np.ndarray:
    env = np.clip(t / max(attack, 1e-4), 0, 1)
    tail = np.clip((t - release_at) / max(release, 1e-4), 0, 1)
    return env * (1 - tail)


def bed(bars: int = 8, seed: int = 7) -> np.ndarray:
    rng = np.random.default_rng(seed)
    length = bars * BAR
    buf = np.zeros((int(length * SR), 2))
    pump = np.ones(len(buf))

    for bar in range(bars):
        bass, pad = PROGRESSION[bar % len(PROGRESSION)]
        t0 = bar * BAR

        # Pad: detuned soft saws, panned apart, overlapping into the next bar.
        t = _t(BAR + 0.6)
        env = _adsr(t, 0.35, BAR, 0.6)
        left = sum(_soft_saw(_hz(n - 0.06), t) for n in pad) * env
        right = sum(_soft_saw(_hz(n + 0.06), t) for n in pad) * env
        _place(buf, np.stack([left, right], axis=1), t0, 0.035)

        # Bass: plucked root on 1, the "and" of 2, and 3.
        for beat_pos in (0, 1.5, 2):
            t = _t(BEAT * 0.9)
            f = _hz(bass)
            tone = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(4 * np.pi * f * t)
            _place(buf, tone * np.exp(-t * 5.5), t0 + beat_pos * BEAT, 0.16)

        # Arpeggio: 8th-note plucks through the chord, an octave up, ping-pong.
        for step in range(8):
            t = _t(0.28)
            note = pad[step % len(pad)] + 12
            tone = np.sin(2 * np.pi * _hz(note) * t) + 0.3 * np.sin(6 * np.pi * _hz(note) * t)
            pan = 0.7 if step % 2 else 0.3
            sig = tone * np.exp(-t * 14)
            _place(buf, np.stack([sig * (1 - pan), sig * pan], axis=1), t0 + step * BEAT / 2, 0.05)

        for beat in range(4):
            at = t0 + beat * BEAT
            # Kick: pitch-dropping sine.
            t = _t(0.35)
            phase = 2 * np.pi * np.cumsum(48 + 80 * np.exp(-t * 32)) / SR
            _place(buf, np.sin(phase) * np.exp(-t * 9), at, 0.30)
            # Clap on 2 and 4.
            if beat in (1, 3):
                t = _t(0.16)
                noise = rng.standard_normal(len(t))
                clap = np.diff(noise, prepend=0) * np.exp(-t * 28)
                _place(buf, clap, at, 0.035)
            # Hi-hat on the off-beat.
            t = _t(0.07)
            noise = rng.standard_normal(len(t))
            hat = np.diff(np.diff(noise, prepend=0), prepend=0) * np.exp(-t * 70)
            _place(buf, np.stack([hat * 0.8, hat], axis=1), at + BEAT / 2, 0.012)
            # Sidechain "pump" on pads/arp.
            s = int(at * SR)
            tt = _t(BEAT)
            pump[s:s + len(tt)] = np.minimum(pump[s:s + len(tt)], 1 - 0.45 * np.exp(-tt * 9))

    buf *= pump[:, None] * 0.5 + 0.5
    return _master(buf)


def whoosh(seconds: float = 1.3, seed: int = 3) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = _t(seconds)
    noise = rng.standard_normal((len(t), 2))
    # Crude rising "filter": blend from low-passed (cumulative) to raw noise.
    low = np.cumsum(noise, axis=0)
    low -= np.convolve(low[:, 0], np.ones(200) / 200, mode="same")[:, None]
    mix = (t / seconds)[:, None]
    sig = (low / (np.abs(low).max() + 1e-9)) * (1 - mix) + noise * 0.25 * mix
    sweep = np.sin(2 * np.pi * np.cumsum(300 + 2500 * (t / seconds) ** 2) / SR)
    env = (t / seconds) ** 2.2
    return _master((sig + 0.15 * sweep[:, None]) * env[:, None], peak=0.7)


def impact(seconds: float = 2.4, seed: int = 5) -> np.ndarray:
    rng = np.random.default_rng(seed)
    t = _t(seconds)
    boom = np.sin(2 * np.pi * np.cumsum(42 + 60 * np.exp(-t * 12)) / SR) * np.exp(-t * 2.2)
    noise = rng.standard_normal((len(t), 2))
    crash = np.diff(noise, axis=0, prepend=0) * np.exp(-t * 4.5)[:, None]
    stab = sum(_soft_saw(_hz(n), t, 6) for n in [57, 60, 64, 69]) * np.exp(-t * 5)
    sig = boom[:, None] * 0.9 + crash * 0.12 + stab[:, None] * 0.12
    return _master(sig, peak=0.9)


def snare_roll(seconds: float, seed: int = 11) -> np.ndarray:
    """Accelerating, crescendoing snare roll that ends exactly at ``seconds``."""
    rng = np.random.default_rng(seed)
    buf = np.zeros((int(seconds * SR) + SR, 2))
    hits, t_hit, gap = [], seconds - 0.05, BEAT / 4
    while t_hit > seconds - 1.1 and t_hit > 0:
        hits.append(t_hit)
        t_hit -= gap
        gap = min(gap * 1.18, BEAT / 2)
    for at in sorted(hits):
        t = _t(0.14)
        noise = np.diff(rng.standard_normal(len(t)), prepend=0)
        body = np.sin(2 * np.pi * 190 * t) * np.exp(-t * 30)
        level = 0.25 + 0.75 * (at / seconds) ** 2
        pan = rng.uniform(0.35, 0.65)
        sig = (noise * 0.5 + body) * np.exp(-t * 22) * level
        _place(buf, np.stack([sig * (1 - pan), sig * pan], axis=1), at, 0.5)
    return buf[: int(seconds * SR)]


def laser(seconds: float) -> np.ndarray:
    """Rising synth sweep with vibrato (the "pew" of a radio sweeper)."""
    t = _t(seconds)
    freq = 180 * (16 ** (t / seconds)) * (1 + 0.02 * np.sin(2 * np.pi * 9 * t))
    sig = np.sin(2 * np.pi * np.cumsum(freq) / SR) * (t / seconds) ** 1.5
    return np.stack([sig, np.roll(sig, int(0.012 * SR))], axis=1)


def sub_drop(seconds: float = 1.6) -> np.ndarray:
    t = _t(seconds)
    sig = np.sin(2 * np.pi * np.cumsum(30 + 45 * np.exp(-t * 2.5)) / SR) * np.exp(-t * 1.8)
    return sig


def flourish(seed: int) -> np.ndarray:
    """A quick rising arpeggio + bright chord stab with a shimmering tail."""
    rng = np.random.default_rng(seed)
    root = [57, 53, 60, 55][seed % 4] + 12  # one of the progression's chords, an octave up
    shape = [[0, 3, 7, 12], [0, 4, 7, 11], [0, 7, 12, 15], [0, 5, 9, 12]][rng.integers(0, 4)]
    step = BEAT / 4
    buf = np.zeros((int((len(shape) * step + 2.4) * SR), 2))
    for i, interval in enumerate(shape):
        t = _t(0.5)
        f = _hz(root + interval)
        tone = (np.sin(2 * np.pi * f * t) + 0.4 * np.sin(4 * np.pi * f * t) + 0.15 * np.sin(6 * np.pi * f * t))
        sig = tone * np.exp(-t * 9)
        pan = 0.25 if i % 2 else 0.75
        _place(buf, np.stack([sig * (1 - pan), sig * pan], axis=1), i * step, 0.22)
    t = _t(2.2)
    chord = sum(_soft_saw(_hz(root + iv), t, 6) for iv in shape) * np.exp(-t * 2.2)
    shimmer = sum(np.sin(2 * np.pi * _hz(root + iv + 24) * t) for iv in shape) * np.exp(-t * 1.4)
    tail = chord * 0.10 + shimmer * 0.05
    _place(buf, np.stack([tail, np.roll(tail, int(0.015 * SR))], axis=1), len(shape) * step, 1.0)
    return buf


def jingle_backing(voice_seconds: float, hit: float = 1.3, seed: int = 1) -> np.ndarray:
    """Everything around a jingle voice that starts at ``hit`` and lasts ``voice_seconds``."""
    end_voice = hit + voice_seconds
    total = end_voice + 2.6
    buf = np.zeros((int(total * SR), 2))
    # Riser into the hit.
    _place(buf, whoosh(hit, seed=seed), 0, 1.4)
    _place(buf, snare_roll(hit, seed=seed + 1), 0, 1.1)
    _place(buf, laser(hit), 0, 0.16)
    # The hit.
    _place(buf, impact(seed=seed + 2), hit, 0.5)
    _place(buf, sub_drop(), hit, 0.35)
    # A bar or two of groove under the voice, fading out.
    groove = bed(bars=2, seed=seed + 3)
    g_len = min(len(groove), int((voice_seconds + 0.6) * SR))
    fade = np.linspace(1, 0, g_len) ** 1.5
    _place(buf, groove[:g_len] * fade[:, None], hit, 0.4)
    # Flourish right after the last word, then a swoosh out.
    _place(buf, flourish(seed), end_voice + 0.05, 1.5)
    out = whoosh(0.9, seed=seed + 4)[::-1]
    _place(buf, out, end_voice + 0.5, 0.35)
    return _master(buf, peak=0.8)


def jingle_sfx(voice_seconds: float, hit: float = 1.3, seed: int = 1) -> np.ndarray:
    """Effects only (the music comes from a song): riser → impact + sub drop → swoosh out."""
    end_voice = hit + voice_seconds
    total = end_voice + 2.2
    buf = np.zeros((int(total * SR), 2))
    _place(buf, whoosh(hit, seed=seed), 0, 1.2)
    _place(buf, snare_roll(hit, seed=seed + 1), 0, 1.0)
    _place(buf, impact(seed=seed + 2), hit, 0.45)
    _place(buf, sub_drop(), hit, 0.4)
    _place(buf, whoosh(1.1, seed=seed + 4)[::-1], end_voice + 0.4, 0.55)
    return _master(buf, peak=0.8)


def find_hook(samples: np.ndarray, sr: int, window: float = 8.0) -> float:
    """Start (seconds) of the loudest ``window``-second stretch after the intro: usually the chorus."""
    frame = int(sr * 0.25)
    n_frames = len(samples) // frame
    if n_frames < 8:
        return 0.0
    rms = np.sqrt((samples[: n_frames * frame].astype(np.float64).reshape(n_frames, frame) ** 2).mean(axis=1))
    win = max(1, int(window / 0.25))
    duration = n_frames * 0.25
    first = int(max(12.0, duration * 0.18) / 0.25)  # skip the intro
    last = n_frames - win - int(8 / 0.25)  # and the outro
    if last <= first:
        return max(0.0, (duration - window) / 2)
    sums = np.convolve(rms, np.ones(win), mode="valid")
    best = first + int(np.argmax(sums[first:last + 1]))
    # Choruses often start right after a quieter bar: step back to the rise in level.
    lookback = max(first, best - 8)
    rise = lookback + int(np.argmax(np.diff(rms[lookback:best + 2]))) + 1 if best > lookback else best
    return round(rise * 0.25, 2)


def _master(buf: np.ndarray, peak: float = 0.85) -> np.ndarray:
    buf = np.tanh(buf * 1.2)
    m = np.abs(buf).max()
    return buf / m * peak if m > 0 else buf


def write_wav(path: Path, data: np.ndarray) -> None:
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    tmp = path.with_suffix(".part.wav")
    with wave.open(str(tmp), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())
    tmp.replace(path)


def ensure_assets(folder: Path) -> dict[str, Path]:
    """Generate bed/whoosh/impact WAVs once; returns their paths."""
    folder.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, make in (("bed", bed), ("whoosh", whoosh), ("impact", impact)):
        path = folder / f"gen-{name}-{VERSION}.wav"
        if not path.exists():
            write_wav(path, make())
        out[name] = path
    return out
