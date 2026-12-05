from app.config import (
    MODEL,
    TEMPERATURE,
    EXIT_COMMANDS,
    DB_PATH,
    NUM_CTX,
    DEFAULT_LANGUAGE,
    DEFAULT_LEVEL,
    DEFAULT_EXPLAIN_LANGUAGE,
    SPEAK_CORRECTION,
    SPEAK_EXPLANATION,
    CORRECTION_INTROS,
)
from app.core.memory import format_history, prepare_memory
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

    db = Database(DB_PATH)
    llm = OllamaLLM(MODEL, TEMPERATURE, NUM_CTX)
    memory = prepare_memory(db, llm, language)
    session = TutorSession(llm, db, language, level, explain_language, memory)
    tts = build_tts([language, explain_language])
    print(f"\nTutor is ready (model: {MODEL}). Type /exit to quit.\n")

    def say_stream(chunks):
        return speak_stream(
            chunks,
            tts,
            language,
            explain_language,
            SPEAK_CORRECTION,
            SPEAK_EXPLANATION,
            CORRECTION_INTROS,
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
        if user_text == "/history":
            print(format_history(db))
            continue

        print("Tutor: ", end="", flush=True)
        try:
            tts = say_stream(session.reply(user_text))
        except LLMError as e:
            print(f"\n{e}")
        except KeyboardInterrupt:
            print("\n(interrupted)")


if __name__ == "__main__":
    main()