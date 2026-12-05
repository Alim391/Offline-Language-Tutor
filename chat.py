from app.config import (
    MODEL,
    TEMPERATURE,
    EXIT_COMMANDS,
    DB_PATH,
    DEFAULT_LANGUAGE,
    DEFAULT_LEVEL,
    DEFAULT_EXPLAIN_LANGUAGE,
    SPEAK_CORRECTION,
    SPEAK_EXPLANATION,
)
from app.core.session import TutorSession
from app.llm.base import LLMError
from app.llm.ollama_client import OllamaLLM
from app.speech.factory import build_tts
from app.speech.streaming import speak_stream
from app.storage.db import Database


def main() -> None:
    language = input("Language to learn (e.g. Spanish): ").strip().capitalize() or DEFAULT_LANGUAGE
    level = input("Your level (A1-C2): ").strip() or DEFAULT_LEVEL
    explain_language = (
        input("Explanations language: ").strip().capitalize() or DEFAULT_EXPLAIN_LANGUAGE
    )

    session = TutorSession(
        OllamaLLM(MODEL, TEMPERATURE), Database(DB_PATH), language, level, explain_language
    )
    tts = build_tts([language, explain_language])
    print(f"\nTutor is ready (model: {MODEL}). Type /exit to quit.\n")

    def say_stream(chunks):
        return speak_stream(
            chunks, tts, language, explain_language, SPEAK_CORRECTION, SPEAK_EXPLANATION
        )

    print("Tutor: ", end="", flush=True)
    try:
        tts = say_stream(session.start())
    except LLMError as e:
        print(f"\n{e}")
        return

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
            tts = say_stream(session.reply(user_text))
        except LLMError as e:
            print(f"\n{e}")
        except KeyboardInterrupt:
            print("\n(interrupted)")


if __name__ == "__main__":
    main()