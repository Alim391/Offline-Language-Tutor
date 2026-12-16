"""Recognising spoken commands such as "stop" in any of the supported languages."""
import re

from app.config import VOICE_EXIT_PHRASES


def normalize(text: str) -> str:
    """Lowercase, drop punctuation and apostrophes, so 'Stop.' matches 'stop'
    and "To'xta" matches 'Toʻxta'."""
    text = text.lower().replace("ʻ", "").replace("ʼ", "").replace("‘", "").replace("’", "")
    return re.sub(r"[^\w\s]", "", text).strip()


_EXIT = {normalize(phrase) for phrase in VOICE_EXIT_PHRASES}


def is_exit_phrase(text: str) -> bool:
    """True if the whole utterance is one of the exit phrases."""
    return normalize(text) in _EXIT
