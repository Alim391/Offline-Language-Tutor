from types import SimpleNamespace

import numpy as np

from app.prompts import keep_mistakes_prompts
from app.speech.faster_whisper_stt import FasterWhisperSTT

CODES = {"English": "en", "Spanish": "es", "Russian": "ru"}


class FakeModel:
    def __init__(self, probs):
        self.probs = probs
        self.kwargs = None

    def detect_language(self, audio, vad_filter=False):
        best = max(self.probs, key=lambda x: x[1])
        return best[0], best[1], self.probs

    def transcribe(self, audio, **kwargs):
        self.kwargs = kwargs
        return iter([SimpleNamespace(text="texto", no_speech_prob=0.01, avg_logprob=-0.2, compression_ratio=1.2)]), None


def run(probs, language="Spanish", other="Russian"):
    stt = FasterWhisperSTT("small", CODES, keep_mistakes_prompts())
    stt._model = FakeModel(probs)
    stt.transcribe(np.zeros(10, dtype="float32"), language, other)
    return stt._model.kwargs, stt.last_language


def test_question_in_the_explanation_language_is_not_turned_into_spanish():
    kwargs, heard = run([("ru", 0.9), ("es", 0.05)])
    assert kwargs["language"] == "ru" and heard == "ru"
    assert kwargs["initial_prompt"] is None


def test_only_the_two_lesson_languages_are_possible():
    # an accent makes Whisper think of Portuguese or English: still Spanish
    kwargs, _ = run([("pt", 0.6), ("en", 0.3), ("es", 0.05), ("ru", 0.01)])
    assert kwargs["language"] == "es"
    assert kwargs["initial_prompt"] == "Yo soy ir al mercado ayer."


def test_close_call_goes_to_the_studied_language():
    kwargs, _ = run([("ru", 0.4), ("es", 0.35)])
    assert kwargs["language"] == "es"


def test_without_a_second_language_no_detection():
    kwargs, _ = run([("ru", 0.99)], other=None)
    assert kwargs["language"] == "es"
