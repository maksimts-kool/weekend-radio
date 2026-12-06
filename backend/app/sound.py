"""Generated, royalty-free radio sound elements (pure NumPy studio synth & DSP).

* ``bed``    – seamless 8-bar instrumental talk-over beds in three styles:
               ``"lounge"`` (108 BPM sunset Rhodes & chill-house groove),
               ``"deep"``   (104 BPM midnight warm poly-synth & deep pulse),
               ``"ambient"`` (92 BPM drumless velvet pad & Rhodes swells).
* ``whoosh`` – silky resonant pink-noise filter sweep + harmonic shimmer into a jingle.
* ``impact`` – tight deep sub thump + warm Rhodes chord stab + fast airy sparkle
               (clears the vocal frequency band immediately so speech stays crisp).
* ``jingle_sfx`` – effects around a jingle voice riding on a song's hook:
                   silky air-riser → clean deep impact → soft exit breeze.
* ``jingle_backing`` – fully generated station-ID backing (riser → hit + groove → Rhodes flourish).
* ``find_hook`` – start (seconds) of a song's loudest chorus stretch after the intro.

Your own files in ``/data/assets`` (``bed.mp3``, ``jingles/*.mp3``) take precedence.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SR = 44100
BPM = 108
BEAT = 60.0 / BPM
BAR = 4 * BEAT
VERSION = "v4"  # bump when the sound changes, so cached announcements are re-rendered

BED_STYLES = ("lounge", "deep", "ambient")

# 8-bar sunset neo-soul / lounge progression (A minor / C major).
# Chord voicings sit warmly in MIDI 52-64 so the 1-4 kHz vocal band stays wide open.
LOUNGE_PROGRESSION = [
    (45, [55, 59, 60, 64]),  # Am9     (A2 | G3 B3 C4 E4)
    (41, [52, 55, 57, 60]),  # Fmaj9   (F2 | E3 G3 A3 C4)
    (36, [52, 55, 59, 62]),  # Cmaj9   (C2 | E3 G3 B3 D4)
    (43, [52, 55, 57, 59]),  # G6(9)   (G2 | E3 G3 A3 B3)
    (45, [55, 59, 60, 64]),  # Am9
    (38, [53, 57, 60, 64]),  # Dm9     (D2 | F3 A3 C4 E4)
    (41, [52, 55, 57, 60]),  # Fmaj9
    (43, [53, 55, 57, 62]),  # G13sus4 (G2 | F3 G3 A3 D4)
]

DEEP_PROGRESSION = [
    (41, [51, 55, 56, 60]),  # Fm9     (F2  | Eb3 G3 Ab3 C4)
    (37, [48, 51, 53, 56]),  # Dbmaj9  (Db2 | C3 Eb3 F3 Ab3)
    (44, [51, 55, 56, 58]),  # Abmaj9  (Ab2 | Eb3 G3 Ab3 Bb3)
    (39, [50, 51, 55, 58]),  # Eb6(9)  (Eb2 | D3 Eb3 G3 Bb3)
]


def _hz(midi: float) -> float:
    return 440.0 * 2 ** ((midi - 69) / 12)


def _t(seconds: float) -> np.ndarray:
    return np.arange(int(seconds * SR)) / SR


def _place(buf: np.ndarray, sig: np.ndarray, at: float, gain: float = 1.0, wrap: bool = True) -> None:
    """Add a mono or stereo signal into a stereo buffer at ``at`` seconds.

    With ``wrap=True`` (for loops), tails past the end wrap seamlessly to sample 0.
    With ``wrap=False`` (for one-shot jingles/effects), tails stop at buffer boundaries.
    """
    start = int(at * SR)
    if sig.ndim == 1:
        sig = np.stack([sig, sig], axis=1)
    n = len(buf)
    if not wrap:
        if start >= n:
            return
        if start < 0:
            sig = sig[-start:]
            start = 0
        end = min(len(sig), n - start)
        if end > 0:
            buf[start:start + end] += sig[:end] * gain
        return
    start %= n
    first = min(len(sig), n - start)
    buf[start:start + first] += sig[:first] * gain
    rest = sig[first:]
    while len(rest):
        chunk = rest[:n]
        buf[:len(chunk)] += chunk * gain
        rest = rest[n:]


def _adsr(t: np.ndarray, attack: float, release_at: float, release: float) -> np.ndarray:
    env = np.clip(t / max(attack, 1e-4), 0, 1)
    tail = np.clip((t - release_at) / max(release, 1e-4), 0, 1)
    return env * (1 - tail)


def _rich_saw(freq: float, t: np.ndarray, harmonics: int = 8) -> np.ndarray:
    out = np.zeros_like(t)
    max_k = min(harmonics, int((SR * 0.45) / max(freq, 20.0)))
    for k in range(1, max_k + 1):
        out += np.sin(2 * np.pi * freq * k * t) / k
    return out


def _rhodes_note(freq: float, dur: float, vel: float = 0.8) -> np.ndarray:
    """Warm electric piano (Rhodes): fundamental body + soft FM bell attack transient."""
    t = _t(dur)
    mod = 0.65 * vel * np.exp(-t * 7.5) * np.sin(2 * np.pi * freq * 2.0 * t)
    tine = 0.14 * vel * np.exp(-t * 18.0) * np.sin(2 * np.pi * freq * 7.0 * t)
    body = np.sin(2 * np.pi * freq * t + mod) * np.exp(-t * 2.1)
    env = _adsr(t, 0.008, max(0.01, dur - 0.18), 0.18)
    return np.tanh((body + tine) * 1.15) * env * vel


def _fft_filter(sig: np.ndarray, low_hz: float = 0.0, high_hz: float = 22050.0, order: float = 2.0) -> np.ndarray:
    """Smooth Butterworth-slope filter in FFT domain (seamless across periodic loop boundaries)."""
    orig_1d = sig.ndim == 1
    x = sig[:, None] if orig_1d else sig
    n = len(x)
    if n == 0:
        return sig
    freqs = np.fft.rfftfreq(n, 1.0 / SR)
    gain = np.ones_like(freqs)
    if low_hz > 0:
        gain /= np.sqrt(1.0 + (low_hz / np.maximum(freqs, 1e-3)) ** (2 * order))
        gain[0] = 0.0
    if high_hz < SR / 2:
        gain /= np.sqrt(1.0 + (freqs / high_hz) ** (2 * order))
    y = np.fft.irfft(np.fft.rfft(x, axis=0) * gain[:, None], n=n, axis=0)
    return y[:, 0] if orig_1d else y


def _fft_bell(sig: np.ndarray, center_hz: float, gain_db: float, q: float = 1.2) -> np.ndarray:
    """Smooth parametric EQ bell in FFT domain (used to carve a vocal pocket in beds)."""
    orig_1d = sig.ndim == 1
    x = sig[:, None] if orig_1d else sig
    n = len(x)
    if n == 0:
        return sig
    freqs = np.maximum(np.fft.rfftfreq(n, 1.0 / SR), 1.0)
    oct_dist = np.log2(freqs / center_hz)
    bw = 1.0 / max(q, 0.2)
    shape = np.exp(-0.5 * (oct_dist / (bw * 0.5)) ** 2)
    lin = 10.0 ** ((gain_db * shape) / 20.0)
    y = np.fft.irfft(np.fft.rfft(x, axis=0) * lin[:, None], n=n, axis=0)
    return y[:, 0] if orig_1d else y


def _reverb(sig: np.ndarray, decay: float = 1.8, damp_hz: float = 3200.0, seed: int = 99) -> np.ndarray:
    """Lush stereo plate/hall reverb via circular FFT convolution with frequency-damped diffuse IR."""
    rng = np.random.default_rng(seed)
    n = len(sig)
    if n == 0:
        return sig
    ir_len = min(n, int(min(decay * 3.2, 4.5) * SR))
    t = np.arange(ir_len) / SR
    bloom = 1.0 - np.exp(-t / 0.022)
    noise_l = rng.standard_normal(ir_len)
    noise_r = rng.standard_normal(ir_len)
    env_body = np.exp(-t / max(decay * 0.45, 0.1)) * bloom
    env_warm = np.exp(-t / max(decay * 0.75, 0.15)) * bloom
    ir_bright = np.stack([noise_l, noise_r], axis=1) * env_body[:, None]
    ir_warm = _fft_filter(np.stack([noise_l, -noise_r], axis=1), low_hz=140, high_hz=1100, order=2) * env_warm[:, None]
    ir = _fft_filter(ir_bright, low_hz=180, high_hz=damp_hz, order=2) * 0.55 + ir_warm * 0.75
    if ir_len < n:
        ir = np.vstack([ir, np.zeros((n - ir_len, 2))])
    ir /= np.sqrt(np.sum(ir ** 2) / 2 + 1e-12)
    x = sig[:, None] if sig.ndim == 1 else sig
    if x.shape[1] == 1:
        x = np.repeat(x, 2, axis=1)
    return np.fft.irfft(np.fft.rfft(x, axis=0) * np.fft.rfft(ir, axis=0), n=n, axis=0)


def _bed_lounge(bars: int = 8, seed: int = 7) -> np.ndarray:
    """Warm 108 BPM sunset Rhodes & chill-house groove."""
    rng = np.random.default_rng(seed)
    length = bars * BAR
    n_samples = int(length * SR)
    harmonic_bus = np.zeros((n_samples, 2))
    rhodes_bus = np.zeros((n_samples, 2))
    bass_bus = np.zeros((n_samples, 2))
    drum_bus = np.zeros((n_samples, 2))
    pump = np.ones(n_samples)

    for bar in range(bars):
        bass_midi, chord = LOUNGE_PROGRESSION[bar % len(LOUNGE_PROGRESSION)]
        t0 = bar * BAR

        # Velvet analog pad: stereo detuned saws, low-passed smoothly below 780 Hz
        t_pad = _t(BAR + 0.8)
        env_pad = _adsr(t_pad, 0.45, BAR, 0.8)
        pad_l = sum(_rich_saw(_hz(n - 0.08), t_pad, 6) + 0.5 * _rich_saw(_hz(n + 0.04), t_pad, 6) for n in chord) * env_pad
        pad_r = sum(_rich_saw(_hz(n + 0.08), t_pad, 6) + 0.5 * _rich_saw(_hz(n - 0.04), t_pad, 6) for n in chord) * env_pad
        _place(harmonic_bus, np.stack([pad_l, pad_r], axis=1), t0, 0.042)

        # Warm Rhodes electric piano: laid-back chord on beat 1 and soft syncopation on 2.5
        comps = [(0.0, BAR * 0.62, 0.78), (2.5 * BEAT, BAR * 0.34, 0.48)]
        for comp_off, comp_dur, comp_vel in comps:
            for idx, note in enumerate(chord):
                sig = _rhodes_note(_hz(note), comp_dur, comp_vel * rng.uniform(0.92, 1.06))
                tt = _t(comp_dur)
                pan = 0.5 + 0.28 * np.sin(2 * np.pi * 2.4 * tt + idx * 0.7)
                stereo = np.stack([sig * np.sqrt(1 - pan), sig * np.sqrt(pan)], axis=1)
                _place(rhodes_bus, stereo, t0 + comp_off + idx * 0.014, 0.11)

        # Delicate warm Rhodes turnaround motif only at the end of every 4th bar
        if bar % 4 == 3:
            motif = [chord[-1] + 12, chord[2] + 12, chord[1] + 12]
            for m_i, m_note in enumerate(motif):
                sig = _rhodes_note(_hz(m_note), BEAT * 0.9, 0.36 - m_i * 0.05)
                pan = 0.32 if m_i % 2 == 0 else 0.68
                _place(rhodes_bus, np.stack([sig * (1 - pan), sig * pan], axis=1), t0 + (2.5 + m_i * 0.5) * BEAT, 0.09)

        # Deep groovy nu-disco / lounge bassline
        bass_pat = [
            (0.0, BEAT * 1.35, bass_midi, 0.95),
            (1.75 * BEAT, BEAT * 0.45, bass_midi + 12, 0.42),
            (2.5 * BEAT, BEAT * 0.85, bass_midi, 0.82),
            (3.5 * BEAT, BEAT * 0.45, bass_midi + 7, 0.55),
        ]
        for b_off, b_dur, b_note, b_vel in bass_pat:
            tb = _t(b_dur)
            f = _hz(b_note)
            sub = np.sin(2 * np.pi * f * tb)
            harm = 0.45 * np.sin(4 * np.pi * f * tb) * np.exp(-tb * 6.0) + 0.18 * np.sin(6 * np.pi * f * tb) * np.exp(-tb * 10.0)
            b_env = _adsr(tb, 0.012, max(0.02, b_dur - 0.06), 0.06) * np.exp(-tb * 2.4)
            _place(bass_bus, np.tanh((sub + harm) * 1.2) * b_env * b_vel, t0 + b_off, 0.24)

        # Soft broadcast-friendly percussion
        for beat in range(4):
            at = t0 + beat * BEAT
            tk = _t(0.24)
            k_phase = 2 * np.pi * np.cumsum(50.0 + 95.0 * np.exp(-tk * 48.0)) / SR
            kick = np.sin(k_phase) * np.exp(-tk * 12.5) * _adsr(tk, 0.003, 0.18, 0.06)
            _place(drum_bus, kick, at, 0.30)

            if beat in (1, 3):
                tc = _t(0.14)
                c_noise = rng.standard_normal((len(tc), 2))
                c_env = (0.55 * np.exp(-np.maximum(tc, 0) * 65) +
                         0.75 * np.exp(-np.maximum(tc - 0.011, 0) * 42) * (tc >= 0.011))
                wood = np.sin(2 * np.pi * 340 * tc) * np.exp(-tc * 55)
                clap = _fft_filter(c_noise * c_env[:, None], low_hz=850, high_hz=4200, order=2)
                _place(drum_bus, clap * 0.045 + wood[:, None] * 0.04, at, 1.0)

            for sub_step, s_vel in enumerate((0.14, 0.28, 0.55, 0.22)):
                swing = 0.03 * BEAT if sub_step % 2 == 1 else 0.0
                th = _t(0.055)
                shaker = rng.standard_normal((len(th), 2)) * _adsr(th, 0.006, 0.02, 0.035)[:, None]
                _place(drum_bus, _fft_filter(shaker, low_hz=6200, high_hz=13500, order=2),
                       at + sub_step * (BEAT / 4) + swing, 0.022 * s_vel)

            s = int(at * SR)
            tt = _t(BEAT)
            end_s = min(n_samples, s + len(tt))
            pump[s:end_s] = np.minimum(pump[s:end_s], 1.0 - 0.38 * np.exp(-tt[:end_s - s] * 8.5))

    harmonic_bus = _fft_filter(harmonic_bus, low_hz=130, high_hz=780, order=3)
    rhodes_bus = _fft_filter(rhodes_bus, low_hz=150, high_hz=2600, order=2)
    bass_bus = _fft_filter(bass_bus, low_hz=32, high_hz=260, order=3)

    reverb_send = harmonic_bus * 0.55 + rhodes_bus * 0.45 + _fft_filter(drum_bus, low_hz=600, high_hz=6000) * 0.14
    wet = _reverb(reverb_send, decay=2.1, damp_hz=2800, seed=seed + 10)
    musical = _fft_bell((harmonic_bus + rhodes_bus + wet * 0.34) * pump[:, None], 1650.0, -2.8, 0.9)
    return _master(musical + bass_bus * (0.75 + 0.25 * pump[:, None]) + drum_bus, peak=0.85)


def _bed_deep(bars: int = 8, seed: int = 17) -> np.ndarray:
    """Midnight 104 BPM deep synth bed: warm analog poly-pad, rolling 8th sub pulse, muted kick."""
    rng = np.random.default_rng(seed)
    beat = 60.0 / 104.0
    bar_len = 4 * beat
    n_samples = int(bars * bar_len * SR)
    pad_bus = np.zeros((n_samples, 2))
    arp_bus = np.zeros((n_samples, 2))
    bass_bus = np.zeros((n_samples, 2))
    drum_bus = np.zeros((n_samples, 2))
    pump = np.ones(n_samples)

    for bar in range(bars):
        bass_midi, chord = DEEP_PROGRESSION[bar % len(DEEP_PROGRESSION)]
        t0 = bar * bar_len

        tp = _t(bar_len + 1.0)
        ep = _adsr(tp, 0.55, bar_len, 1.0)
        pl = sum(_rich_saw(_hz(n - 0.10), tp, 7) + 0.6 * _rich_saw(_hz(n + 0.05), tp, 5) for n in chord) * ep
        pr = sum(_rich_saw(_hz(n + 0.10), tp, 7) + 0.6 * _rich_saw(_hz(n - 0.05), tp, 5) for n in chord) * ep
        _place(pad_bus, np.stack([pl, pr], axis=1), t0, 0.048)

        for idx, b_pos in enumerate((0.0, 1.5, 3.0)):
            note = chord[(bar + idx) % len(chord)]
            sig = _rhodes_note(_hz(note), beat * 1.1, 0.45)
            pan = 0.30 if idx % 2 == 0 else 0.70
            _place(arp_bus, np.stack([sig * np.sqrt(1 - pan), sig * np.sqrt(pan)], axis=1), t0 + b_pos * beat, 0.09)

        for step in range(8):
            tb = _t(beat * 0.48)
            f = _hz(bass_midi + (12 if step == 7 and bar % 2 == 1 else 0))
            vel = 0.55 if step % 2 == 0 else 0.88
            tone = np.sin(2 * np.pi * f * tb) + 0.35 * np.sin(4 * np.pi * f * tb) * np.exp(-tb * 8.0)
            env = _adsr(tb, 0.015, beat * 0.36, 0.10)
            _place(bass_bus, np.tanh(tone * 1.15) * env * vel, t0 + step * (beat / 2), 0.22)

        for b in range(4):
            at = t0 + b * beat
            tk = _t(0.24)
            kick = np.sin(2 * np.pi * np.cumsum(46.0 + 75.0 * np.exp(-tk * 45.0)) / SR) * np.exp(-tk * 13.0)
            _place(drum_bus, kick * _adsr(tk, 0.004, 0.18, 0.06), at, 0.28)
            th = _t(0.08)
            hat = _fft_filter(rng.standard_normal((len(th), 2)) * np.exp(-th * 42.0)[:, None], low_hz=6800, high_hz=13500, order=2)
            _place(drum_bus, hat, at + beat * 0.5, 0.014)

            s = int(at * SR)
            tt = _t(beat)
            e_s = min(n_samples, s + len(tt))
            pump[s:e_s] = np.minimum(pump[s:e_s], 1.0 - 0.45 * np.exp(-tt[:e_s - s] * 7.5))

    pad_bus = _fft_filter(pad_bus, low_hz=120, high_hz=850, order=3)
    arp_bus = _fft_filter(arp_bus, low_hz=180, high_hz=2000, order=2)
    bass_bus = _fft_filter(bass_bus, low_hz=32, high_hz=230, order=3)
    wet = _reverb(pad_bus * 0.5 + arp_bus * 0.6, decay=2.5, damp_hz=2500, seed=seed + 5)
    musical = _fft_bell((pad_bus + arp_bus + wet * 0.42) * pump[:, None], 1600.0, -2.8, 0.9)
    return _master(musical + bass_bus * (0.7 + 0.3 * pump[:, None]) + drum_bus, peak=0.85)


def _bed_ambient(bars: int = 8, seed: int = 29) -> np.ndarray:
    """Drumless warm ambient bed: floating velvet pad, soft Rhodes swells, deep sub warmth."""
    rng = np.random.default_rng(seed)
    beat = 60.0 / 92.0
    bar_len = 4 * beat
    n_samples = int(bars * bar_len * SR)
    pad_bus = np.zeros((n_samples, 2))
    keys_bus = np.zeros((n_samples, 2))
    sub_bus = np.zeros((n_samples, 2))

    for bar in range(bars):
        bass_midi, chord = LOUNGE_PROGRESSION[bar % len(LOUNGE_PROGRESSION)]
        t0 = bar * bar_len

        tp = _t(bar_len + 1.4)
        ep = _adsr(tp, 0.9, bar_len, 1.4)
        pl = sum(_rich_saw(_hz(n - 0.07), tp, 6) for n in chord) * ep
        pr = sum(_rich_saw(_hz(n + 0.07), tp, 6) for n in chord) * ep
        _place(pad_bus, np.stack([pl, pr], axis=1), t0, 0.052)

        for i, note in enumerate(chord):
            sig = _rhodes_note(_hz(note), bar_len * 0.85, 0.55 * rng.uniform(0.9, 1.05))
            pan = 0.25 + 0.5 * (i / max(len(chord) - 1, 1))
            _place(keys_bus, np.stack([sig * np.sqrt(1 - pan), sig * np.sqrt(pan)], axis=1), t0 + i * 0.065, 0.09)

        ts = _t(bar_len + 0.4)
        sub = np.sin(2 * np.pi * _hz(bass_midi) * ts) * _adsr(ts, 0.35, bar_len, 0.4)
        _place(sub_bus, sub, t0, 0.16)

    pad_bus = _fft_filter(pad_bus, low_hz=120, high_hz=720, order=3)
    keys_bus = _fft_filter(keys_bus, low_hz=150, high_hz=2100, order=2)
    sub_bus = _fft_filter(sub_bus, low_hz=30, high_hz=180, order=3)
    wet = _reverb(pad_bus * 0.55 + keys_bus * 0.65, decay=3.0, damp_hz=2400, seed=seed + 9)
    musical = _fft_bell(pad_bus + keys_bus + wet * 0.48, 1600.0, -2.8, 0.9)
    return _master(musical + sub_bus, peak=0.82)


def bed(bars: int = 8, seed: int = 7, style: str = "lounge") -> np.ndarray:
    if style == "deep":
        return _bed_deep(bars=bars, seed=seed)
    if style == "ambient":
        return _bed_ambient(bars=bars, seed=seed)
    return _bed_lounge(bars=bars, seed=seed)


def _sweep_noise(seconds: float, f_start: float, f_end: float, bw_oct: float = 1.3, seed: int = 3) -> np.ndarray:
    """Smooth time-varying resonant pink-noise filter sweep via overlap-add STFT."""
    rng = np.random.default_rng(seed)
    n = max(1, int(seconds * SR))
    win_len = 2048
    hop = 512
    raw = rng.standard_normal((n + win_len * 2, 2))
    window = np.hanning(win_len)[:, None]
    freqs = np.maximum(np.fft.rfftfreq(win_len, 1.0 / SR), 1.0)
    pink = 1.0 / np.sqrt(freqs / 200.0 + 1.0)
    out = np.zeros_like(raw)
    n_frames = (len(raw) - win_len) // hop
    for i in range(n_frames):
        pos = i * hop
        prog = np.clip(pos / n, 0.0, 1.0)
        fc = f_start * ((f_end / f_start) ** (prog ** 1.5))
        oct_dist = np.log2(freqs / fc)
        resp = np.exp(-0.5 * (oct_dist / (bw_oct * 0.5)) ** 2)
        chunk = raw[pos:pos + win_len] * window
        spec = np.fft.rfft(chunk, axis=0) * (resp * pink)[:, None]
        out[pos:pos + win_len] += np.fft.irfft(spec, n=win_len, axis=0) * window
    return out[:n]


def whoosh(seconds: float = 1.0, seed: int = 3) -> np.ndarray:
    """Silky radio air-riser: resonant pink-noise sweep + subtle warm harmonic swell."""
    t = _t(seconds)
    air = _sweep_noise(seconds, 180.0, 4200.0, bw_oct=1.4, seed=seed)
    shimmer_l = sum(_rhodes_note(_hz(m), seconds, 0.3) for m in (57, 64))
    shimmer_r = sum(_rhodes_note(_hz(m + 0.05), seconds, 0.3) for m in (60, 67))
    shimmer = _fft_filter(np.stack([shimmer_l, shimmer_r], axis=1)[::-1], low_hz=250, high_hz=2400, order=2)
    env = (t / max(seconds, 1e-4)) ** 2.4 * _adsr(t, 0.05, max(0.02, seconds - 0.03), 0.03)
    sig = (air / (np.abs(air).max() + 1e-9) * 0.75 + shimmer / (np.abs(shimmer).max() + 1e-9) * 0.35) * env[:, None]
    return _master(sig, peak=0.68)


def impact(seconds: float = 1.8, seed: int = 5) -> np.ndarray:
    """Clean deep radio hit: sub thump + warm low-passed Rhodes chord + fast airy sparkle."""
    rng = np.random.default_rng(seed)
    t = _t(seconds)
    boom = np.sin(2 * np.pi * np.cumsum(40 + 75 * np.exp(-t * 24)) / SR) * np.exp(-t * 2.8)
    sparkle = _fft_filter(rng.standard_normal((len(t), 2)), low_hz=5200, high_hz=14000, order=2) * np.exp(-t * 11.0)[:, None]
    stab_l = sum(_rhodes_note(_hz(n - 0.05), seconds, 0.5) for n in (45, 55, 59, 64))
    stab_r = sum(_rhodes_note(_hz(n + 0.05), seconds, 0.5) for n in (45, 57, 60, 64))
    stab = _fft_filter(np.stack([stab_l, stab_r], axis=1), low_hz=120, high_hz=1500, order=2) * np.exp(-t * 3.5)[:, None]
    sig = boom[:, None] * 0.85 + stab * 0.28 + sparkle * 0.08
    return _master(sig, peak=0.85)


def flourish(seed: int) -> np.ndarray:
    """Warm stereo Rhodes signature motif right as the station ID finishes."""
    chords = [
        [57, 60, 64, 67, 71],  # Am9
        [53, 57, 60, 64, 67],  # Fmaj9
        [60, 64, 67, 71, 74],  # Cmaj9
        [55, 59, 62, 64, 69],  # G6(9)
    ]
    notes = chords[seed % len(chords)]
    step = 0.075
    dur = len(notes) * step + 2.1
    dry = np.zeros((int(dur * SR), 2))
    for i, m in enumerate(notes):
        sig = _rhodes_note(_hz(m), 1.6, 0.65)
        pan = 0.28 + 0.44 * (i / max(len(notes) - 1, 1))
        _place(dry, np.stack([sig * np.sqrt(1 - pan), sig * np.sqrt(pan)], axis=1), i * step, 0.28, wrap=False)
    dry = _fft_filter(dry, low_hz=200, high_hz=4200, order=2)
    wet = _reverb(dry, decay=1.4, damp_hz=3500, seed=seed + 20)
    out = dry + wet * 0.42
    tf = np.arange(len(out)) / SR
    return out * _adsr(tf, 0.01, max(0.05, dur - 0.5), 0.5)[:, None]


def jingle_backing(voice_seconds: float, hit: float = 1.0, seed: int = 1) -> np.ndarray:
    """Fully generated station ID backing: silky whoosh -> deep hit + warm groove -> Rhodes chime."""
    end_voice = hit + voice_seconds
    total = end_voice + 2.6
    buf = np.zeros((int(total * SR), 2))
    _place(buf, whoosh(hit, seed=seed), 0, 0.80, wrap=False)
    _place(buf, impact(seed=seed + 2), hit, 0.65, wrap=False)
    groove = _bed_lounge(bars=4, seed=seed + 3)
    g_len = min(len(groove), int((voice_seconds + 2.1) * SR))
    tg = np.arange(g_len) / SR
    fade = _adsr(tg, 0.05, voice_seconds + 0.4, 1.7)
    _place(buf, groove[:g_len] * fade[:, None], hit, 0.55, wrap=False)
    _place(buf, flourish(seed), end_voice - 0.04, 0.72, wrap=False)
    return _master(buf, peak=0.80)


def jingle_sfx(voice_seconds: float, hit: float = 1.0, seed: int = 1) -> np.ndarray:
    """Effects only (the music comes from a song): silky air-riser -> clean deep hit -> soft breeze."""
    end_voice = hit + voice_seconds
    total = end_voice + 2.2
    buf = np.zeros((int(total * SR), 2))
    _place(buf, whoosh(hit, seed=seed), 0, 0.80, wrap=False)
    _place(buf, impact(seed=seed + 2), hit, 0.70, wrap=False)
    tail_breeze = _sweep_noise(1.1, 1600.0, 320.0, bw_oct=1.6, seed=seed + 4)
    tb = _t(1.1)
    tail_breeze = tail_breeze / (np.abs(tail_breeze).max() + 1e-9) * (_adsr(tb, 0.25, 0.55, 0.55) * np.exp(-tb * 1.8))[:, None]
    _place(buf, tail_breeze, end_voice + 0.05, 0.14, wrap=False)
    return _master(buf, peak=0.78)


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
    buf = np.tanh(buf * 1.15)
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


def ensure_assets(folder: Path, bed_style: str = "lounge") -> dict[str, Path]:
    """Generate bed/whoosh/impact WAVs once per version & style; returns their paths."""
    folder.mkdir(parents=True, exist_ok=True)
    style = bed_style if bed_style in BED_STYLES else "lounge"
    out = {}
    bed_path = folder / f"gen-bed-{style}-{VERSION}.wav"
    if not bed_path.exists():
        write_wav(bed_path, bed(style=style))
    out["bed"] = bed_path
    for name, make in (("whoosh", whoosh), ("impact", impact)):
        path = folder / f"gen-{name}-{VERSION}.wav"
        if not path.exists():
            write_wav(path, make())
        out[name] = path
    return out
