from unittest.mock import MagicMock, patch

import pytest

from app.speech.base import TTSError
from app.speech.mac_say import MacSayTTS


def test_speak_calls_say_with_the_voice_and_text_on_stdin():
    tts = MacSayTTS({"Spanish": "Mónica"})
    with patch("app.speech.mac_say.subprocess.run") as run:
        run.return_value = MagicMock(returncode=0, stderr="")
        tts.speak("Hola, ¿cómo estás?", "Spanish")

    args, kwargs = run.call_args
    assert args[0] == ["say", "-v", "Mónica", "-r", "175", "-f", "-"]
    assert kwargs["input"] == "Hola, ¿cómo estás?"


def test_unknown_language_raises():
    with pytest.raises(TTSError):
        MacSayTTS({"Spanish": "Mónica"}).speak("Bonjour", "French")


def test_say_failure_raises_with_the_reason():
    tts = MacSayTTS({"Russian": "Milena"})
    with patch("app.speech.mac_say.subprocess.run") as run:
        run.return_value = MagicMock(returncode=1, stderr="Voice 'Milena' not found")
        with pytest.raises(TTSError) as err:
            tts.speak("Привет", "Russian")
    assert "not found" in str(err.value)


def test_missing_say_binary_raises():
    with patch("app.speech.mac_say.subprocess.run", side_effect=FileNotFoundError):
        with pytest.raises(TTSError):
            MacSayTTS({"English": "Samantha"}).speak("Hi", "English")