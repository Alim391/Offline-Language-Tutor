from types import SimpleNamespace

from app.speech.base import BaseTTS, TTSError
from app.ui.console import say_last_reply


class FakeTTS(BaseTTS):
    def __init__(self, error=None):
        self.error = error
        self.spoken = []

    def speak(self, text, language):
        if self.error:
            raise self.error
        self.spoken.append((text, language))


def session_with(reply: str):
    return SimpleNamespace(last_reply=reply)


def test_reads_only_the_spoken_part():
    tts = FakeTTS()
    reply = "Nice!\n\nCorrection: I'm good.\nExplanation: Нужен глагол to be.\n\nHow are you?"
    assert say_last_reply(tts, session_with(reply), "English") is tts
    assert tts.spoken == [("Nice! How are you?", "English")]


def test_voice_is_disabled_after_an_error():
    tts = FakeTTS(error=TTSError("no voice"))
    assert say_last_reply(tts, session_with("Hello!"), "English") is None


def test_nothing_is_spoken_without_a_voice():
    assert say_last_reply(None, session_with("Hello!"), "English") is None


def test_empty_spoken_text_is_skipped():
    tts = FakeTTS()
    assert say_last_reply(tts, session_with("Correction: Hi."), "English") is tts
    assert tts.spoken == []