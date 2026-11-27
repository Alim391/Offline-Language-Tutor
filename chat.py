from typing import Iterable

from app.config import (
    MODEL,
    TEMPERATURE,
    EXIT_COMMANDS,
    DB_PATH,
    DEFAULT_LANGUAGE,
    DEFAULT_LEVEL,
    DEFAULT_EXPLAIN_LANGUAGE,
    SPEAK_REPLIES,
    VOICES,
)
from app.core.parsing import spoken_text
from app.core.session import TutorSession
from app.llm.base import LLMError
from app.llm.ollama_client import OllamaLLM
from app.speech.base import BaseTTS, TTSError
from app.speech.mac_say import MacSayTTS
from app.storage.db import Database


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


def main() -> None:
    language = input("Language to learn (e.g. Spanish): ").strip().capitalize() or DEFAULT_LANGUAGE
    level = input("Your level (A1-C2): ").strip() or DEFAULT_LEVEL
    explain_language = input("Explanations language: ").strip() or DEFAULT_EXPLAIN_LANGUAGE

    session = TutorSession(
        OllamaLLM(MODEL, TEMPERATURE), Database(DB_PATH), language, level, explain_language
    )
    tts: BaseTTS | None = MacSayTTS(VOICES) if SPEAK_REPLIES else None
    print(f"\nTutor is ready (model: {MODEL}). Type /exit to quit.\n")

    print("Tutor: ", end="", flush=True)
    try:
        print_stream(session.start())
    except LLMError as e:
        print(f"\n{e}")
        return
    tts = say_last_reply(tts, session, language)

    while True:
        try:
            user_text = input("You: ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nBye!")
            break

        if not user_text:
            continue
        if user_text in EXIT_COMMANDS:
            print("Bye!")
            break

        print("Tutor: ", end="", flush=True)
        try:
            print_stream(session.reply(user_text))
            tts = say_last_reply(tts, session, language)
        except LLMError as e:
            print(f"\n{e}")
        except KeyboardInterrupt:
            print("\n(interrupted)")


if __name__ == "__main__":
    main()