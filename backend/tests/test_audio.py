import asyncio
from pathlib import Path

import numpy as np

from app import announce, config, sound, tts


def test_speech_text_cleanup_and_titles():
    assert tts.prepare_speech("Эс-Би-Эй Уикенд Радио") == "Эс Би Эй Уикенд Радио"
    assert tts.prepare_speech("The Weeknd & Daft Punk") == "The Weekend and Daft Punk"
    assert tts.prepare_speech("Би-2 & Сплин") == "Би-2 и Сплин"
    assert announce.clean_title("Blinding Lights - Official Video") == "Blinding Lights"
    assert announce.clean_title("Starboy feat. Daft Punk") == "Starboy"
    assert announce.clean_title("Heroes - Remastered 2017") == "Heroes"


def test_bed_styles_and_non_wrapping_jingles():
    for style in sound.BED_STYLES:
        b = sound.bed(bars=4, style=style)
        assert b.ndim == 2 and b.shape[1] == 2
        assert np.isfinite(b).all()
        assert 0.4 < np.abs(b).max() <= 0.86

    # Ensure flourish tail at the end of jingle_backing never wraps around to t=0
    jb = sound.jingle_backing(voice_seconds=2.0, hit=1.0, seed=1)
    # Very first 20ms of riser starts quiet (fade-in), never a wrapped loud chord
    first_20ms = np.abs(jb[: int(0.02 * sound.SR)]).max()
    assert first_20ms < 0.08


def test_render_announcement_and_jingle_end_to_end(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "ASSETS_DIR", tmp_path / "assets")
    monkeypatch.setattr(config, "TTS_DIR", tmp_path / "tts")
    monkeypatch.setattr(config, "TMP_DIR", tmp_path / "tmp")
    for d in (config.ASSETS_DIR, config.TTS_DIR, config.TMP_DIR):
        d.mkdir(parents=True, exist_ok=True)

    settings = {
        "tts_engine": "espeak",
        "voice": "ru_RU-irina-medium",
        "music_bed": True,
        "bed_style": "lounge",
        "jingle_music": "generated",
    }

    async def run_all():
        ann_path, ann_dur = await tts.render_announcement(
            "Добрый вечер! Вы слушаете Эс-Би-Эй Уикенд Радио.", settings
        )
        assert ann_path.exists() and ann_path.stat().st_size > 2000
        assert ann_dur > 4.5

        jin_path, jin_dur = await tts.render_jingle(
            "Музыка выходного дня — Эс-Би-Эй Уикенд Радио!", settings, seed=2
        )
        assert jin_path.exists() and jin_path.stat().st_size > 2000
        assert jin_dur > 3.5

        # Also test song-hook multiband ducking path
        fake_song = tmp_path / "song.wav"
        sound.write_wav(fake_song, sound.bed(bars=8, style="deep"))
        hook_path, hook_dur = await tts.render_jingle(
            "Вы слушаете Эс-Би-Эй Уикенд Радио!", settings, seed=3, music=fake_song
        )
        assert hook_path.exists() and hook_path.stat().st_size > 2000
        assert hook_dur > 3.5

    asyncio.run(run_all())


def test_piper_wav_works_across_piper_1_3_and_1_4_and_empty_text(tmp_path: Path, monkeypatch):
    """Regression test: piper-tts 1.3.0 SynthesisConfig has no sentence_silence, and wave.open
    must never fail with '# channels not specified' even on empty/punctuation text."""
    class FakeChunk:
        sample_rate = 22050
        audio_int16_bytes = b"\x10\x00" * 1000

    class FakeVoice:
        class config:
            sample_rate = 22050

        def synthesize(self, text, syn_config=None):
            assert syn_config is not None
            if not text.strip(" .!?,"):
                return iter(())
            return iter([FakeChunk(), FakeChunk()])

    monkeypatch.setitem(tts._voice_cache, "ru_RU-irina-medium", FakeVoice())
    out1 = tmp_path / "two_sentences.wav"
    tts._piper_wav("Привет! Как дела?", "ru_RU-irina-medium", out1, jingle=False)
    assert out1.exists() and out1.stat().st_size > 10000  # includes 0.28s silence gap

    out2 = tmp_path / "empty.wav"
    tts._piper_wav("...", "ru_RU-irina-medium", out2, jingle=True)
    assert out2.exists() and out2.stat().st_size > 100
    tts._voice_cache.pop("ru_RU-irina-medium", None)



async def _loudness(path: Path) -> float:
    import json

    from app import media

    _, out = await media.run(
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(path),
        "-af", "loudnorm=I=-10.5:TP=-0.8:LRA=9:print_format=json", "-f", "null", "-",
    )
    return float(json.loads(tts._LOUDNORM_JSON.search(out).group(0))["input_i"])


def test_ensure_track_masters_two_pass_and_upgrades_legacy_cache_without_download(tmp_path: Path, monkeypatch):
    from app import media

    audio = tmp_path / "cache" / "audio"
    audio.mkdir(parents=True)
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "AUDIO_DIR", audio)
    monkeypatch.setattr(config, "RAW_DIR", tmp_path / "cache" / "raw")

    assert media.TARGET_LUFS == -10.5 and media.TARGET_TP == -0.8 and media.TARGET_LRA == 9.0
    assert media.audio_path("abc") == audio / "abc.v2.opus"

    def no_download(video_id):
        raise AssertionError("legacy cached songs must be re-mastered locally, not downloaded")

    monkeypatch.setattr(media, "_ytdlp_download", no_download)

    async def run_all():
        # An old cache entry: quiet (about -23 LUFS), the way the previous mastering left things.
        wav = tmp_path / "song.wav"
        sound.write_wav(wav, sound.bed(bars=12, style="deep") * 0.25)
        legacy = audio / "abc.opus"
        code, out = await media.run(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(wav),
            "-c:a", "libopus", "-b:a", "160k", str(legacy),
        )
        assert code == 0 and legacy.stat().st_size > 1000
        before = await _loudness(legacy)
        assert before < -16

        path, duration = await media.ensure_track("abc")
        assert path == audio / "abc.v2.opus" and path.exists()
        assert legacy.exists()  # kept: a prepared or live show may still reference it
        assert duration > 10
        assert abs(await _loudness(path) - media.TARGET_LUFS) < 1.0

        # Second call hits the new cache directly (still no download).
        again, _ = await media.ensure_track("abc")
        assert again == path

    asyncio.run(run_all())
