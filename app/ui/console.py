from typing import Iterable

from app.core.parsing import spoken_text
from app.core.session import TutorSession
from app.speech.base import BaseTTS, TTSError


def print_stream(chunks: Iterable[str]) -> None:
    """Print the reply chunk by chunk as it arrives."""
    for text in chunks:
        print(text, end="", flush=True)
    print()


def say_last_reply(tts: BaseTTS | None, session: TutorSession, language: str) -> BaseTTS | None:
    """Read the tutor's last reply aloud. Returns None if the voice stops working."""
    if tts is None:
        return None
    text = spoken_text(session.last_reply)
    if not text:
        return tts
    try:
        tts.speak(text, language)
    except TTSError as e:
        print(f"[voice disabled: {e}]")
        return None
    return tts