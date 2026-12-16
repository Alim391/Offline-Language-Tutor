from types import SimpleNamespace

import numpy as np
import pytest

from app.speech.base import STTError
from app.speech.faster_whisper_stt import FasterWhisperSTT
from app.speech.recorder import check_audio

CODES = {"Spanish": "es", "English": "en"}


class FakeModel:
    def __init__(self, texts=None, error=None):
        self.texts = texts or []
        self.error = error
        self.kwargs = None

    def transcribe(self, audio, **kwargs):
        self.kwargs = kwargs
        if self.error:
            raise self.error
        return (SimpleNamespace(text=t, no_speech_prob=0.01, avg_logprob=-0.2, compression_ratio=1.2) for t in self.texts), None


def make_stt(model) -> FasterWhisperSTT:
    stt = FasterWhisperSTT("small", CODES)
    stt._model = model  # skip the real model download
    return stt


def test_segments_are_joined_and_stripped():
    stt = make_stt(FakeModel([" Hola, ", "¿cómo estás? "]))
    assert stt.transcribe(np.zeros(10, dtype="float32"), "Spanish") == "Hola, ¿cómo estás?"


def test_language_code_is_passed_to_the_model():
    model = FakeModel(["Hello"])
    make_stt(model).transcribe(np.zeros(10, dtype="float32"), "English")
    assert model.kwargs["language"] == "en"


def test_unknown_language_raises():
    with pytest.raises(STTError):
        make_stt(FakeModel()).transcribe(np.zeros(10, dtype="float32"), "French")


def test_model_failure_becomes_stt_error():
    stt = make_stt(FakeModel(error=RuntimeError("boom")))
    with pytest.raises(STTError):
        stt.transcribe(np.zeros(10, dtype="float32"), "English")


def test_silence_is_rejected():
    with pytest.raises(STTError):
        check_audio(np.zeros(16000, dtype="float32"))
    with pytest.raises(STTError):
        check_audio(np.zeros(0, dtype="float32"))


def test_audible_sound_is_accepted():
    check_audio(np.full(16000, 0.2, dtype="float32"))

def seg(text, logprob=-0.2, no_speech=0.01, compression=1.2):
    return SimpleNamespace(text=text, avg_logprob=logprob, no_speech_prob=no_speech, compression_ratio=compression)


class SegModel(FakeModel):
    def __init__(self, segments):
        super().__init__()
        self.segments = segments

    def transcribe(self, audio, **kwargs):
        self.kwargs = kwargs
        return iter(self.segments), None


def test_a_mumbled_word_is_reported_as_unclear_not_sent():
    stt = make_stt(SegModel([seg("Blorf glamp", logprob=-1.9)]))
    assert stt.transcribe(np.zeros(10, dtype="float32"), "English") == ""
    assert stt.last_unclear is True


def test_silence_is_not_unclear():
    stt = make_stt(SegModel([]))
    assert stt.transcribe(np.zeros(10, dtype="float32"), "English") == ""
    assert stt.last_unclear is False


def test_a_looping_guess_is_cut_and_limited():
    model = SegModel([seg("I go I go I go I go home"), seg("la la la la la la la", compression=3.1)])
    stt = make_stt(model)
    assert stt.transcribe(np.zeros(10, dtype="float32"), "English") == "I go home"
    assert model.kwargs["max_new_tokens"] == 120


def test_an_echo_of_the_example_sentence_is_dropped():
    stt = FasterWhisperSTT("small", CODES, {"English": "I have 25 years old."})
    stt._model = SegModel([seg("I have 25 years old")])
    assert stt.transcribe(np.zeros(10, dtype="float32"), "English") == ""
    assert stt.last_unclear is True
