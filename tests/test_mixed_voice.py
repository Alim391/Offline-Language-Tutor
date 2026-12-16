import io
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from app.speech.piper_tts import GAP_SECONDS, TARGET_RMS, _level
from app.web.tts_wav import PiperWav


class FakeVoice:
    def __init__(self, rate, amplitude):
        self.rate, self.amplitude = rate, amplitude

    def synthesize(self, text):
        n = self.rate // 10 * len(text.split())          # 0.1 s per word
        audio = (np.sin(np.arange(n) / 5) * self.amplitude).astype(np.int16)
        return [SimpleNamespace(audio_int16_array=audio, sample_rate=self.rate)]


def make_tts():
    tts = PiperWav({"Russian": "ru.onnx", "English": "en.onnx"})
    voices = {"Russian": FakeVoice(22050, 20000), "English": FakeVoice(16000, 1500)}
    tts._model_path = lambda language: Path("x") if language in voices else None
    tts._load = lambda language, path: voices[language]
    return tts


def test_two_voices_become_one_even_clip():
    tts = make_tts()
    audio, rate = tts.synth_mixed([("Нужно", "Russian"), ("went", "English"), (", а не", "Russian")])
    assert rate == 22050                                 # the English piece was resampled
    expected = 2205 + 2205 + 3 * 2205 + 2 * int(rate * GAP_SECONDS)   # ", а не" is 3 tokens
    assert abs(audio.size - expected) < 10
    loud_ru = np.sqrt(np.mean(audio[:2205].astype(float) ** 2))
    start_en = 2205 + int(rate * GAP_SECONDS)
    loud_en = np.sqrt(np.mean(audio[start_en:start_en + 2205].astype(float) ** 2))
    assert abs(loud_ru - TARGET_RMS) < 200 and abs(loud_en - TARGET_RMS) < 200   # same loudness


def test_mixed_wav_and_missing_voice():
    tts = make_tts()
    wav = tts.synth_mixed_wav([("Нужно", "Russian"), ("fui", "Spanish")])   # no Spanish voice: skipped
    with wave.open(io.BytesIO(wav)) as w:
        assert w.getframerate() == 22050 and w.getnframes() == 2205
    assert tts.synth_mixed_wav([("hola", "Spanish")]) is None


def test_level_keeps_silence_silent():
    assert np.all(_level(np.zeros(100, dtype=np.int16)) == 0)


def test_speed_changes_the_tempo_through_piper():
    import pytest

    pytest.importorskip("piper_tts")
    seen = []

    class SpeedVoice(FakeVoice):
        def synthesize(self, text, syn_config=None):
            seen.append(syn_config.length_scale if syn_config else None)
            return super().synthesize(text)

    tts = make_tts()
    voice = SpeedVoice(22050, 10000)
    tts._load = lambda language, path: voice
    tts.synth("hola", "Russian")
    tts.speed = 0.5
    tts.synth("hola", "Russian")
    tts.speed = 2.0
    tts.synth("hola", "Russian")
    assert seen == [None, 2.0, 0.5]       # 0.5x speed = each sound twice as long
