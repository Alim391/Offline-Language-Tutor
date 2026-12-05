from app.config import PIPER_VOICES, SPEAK_REPLIES, TTS_ENGINE, VOICES
from app.speech.base import BaseTTS
from app.speech.mac_say import MacSayTTS
from app.speech.piper_tts import PiperTTS


def build_tts(languages: list[str]) -> BaseTTS | None:
    """Create the voice chosen in config.py (None if speech is switched off)."""
    if not SPEAK_REPLIES:
        return None
    say = MacSayTTS(VOICES)
    if TTS_ENGINE != "piper":
        return say
    piper = PiperTTS(PIPER_VOICES, fallback=say)
    piper.warm_up(languages)
    return piper