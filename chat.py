from app.config import (
    MODEL,
    TEMPERATURE,
    EXIT_COMMANDS,
    DEFAULT_LANGUAGE,
    DEFAULT_LEVEL,
    DEFAULT_EXPLAIN_LANGUAGE,
    DB_PATH
)
from app.llm.base import BaseLLM, LLMError
from app.llm.ollama_client import OllamaLLM
from app.prompts import build_system_prompt, START_MESSAGE, EXAMPLES
from app.storage.db import Database
from app.core.parsing import parse_correction


def stream_reply(llm: BaseLLM, messages: list[dict]) -> str:
    """Print the reply as it streams and return the full text."""
    parts = []
    for text in llm.stream(messages):
        print(text, end="", flush=True)
        parts.append(text)
    print()
    return "".join(parts)


def main() -> None:
    language = input("Language to learn (e.g. Spanish): ").strip().capitalize() or DEFAULT_LANGUAGE
    level = input("Your level (A1-C2): ").strip() or DEFAULT_LEVEL
    explain_language = input("Explanations language: ").strip() or DEFAULT_EXPLAIN_LANGUAGE

    llm = OllamaLLM(MODEL, TEMPERATURE)
    db = Database(DB_PATH)
    session_id = db.create_session(language, level, explain_language)
    messages = [
        {"role": "system", "content": build_system_prompt(language, level, explain_language)}
        ]
    messages += EXAMPLES.get(language, [])
    messages.append({"role": "user", "content": START_MESSAGE})
    print("\nTutor is ready. Type /exit to quit.\n")

    print("Tutor: ", end="", flush=True)
    try:
        reply = stream_reply(llm, messages)
    except LLMError as e:
        print(f"\n{e}")
        return
    messages.append({"role": "assistant", "content": reply})

    db.add_message(session_id, "assistant", reply)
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

        messages.append({"role": "user", "content": user_text})
        print("Tutor: ", end="", flush=True)

        try:
            reply = stream_reply(llm, messages)
        except LLMError as e:
            print(f"\n{e}")
            messages.pop()
            continue
        except KeyboardInterrupt:
            print("\n(interrupted)")
            messages.pop()
            continue

        messages.append({"role": "assistant", "content": reply})
        db.add_message(session_id, "user", user_text)
        db.add_message(session_id, "assistant", reply)

        correction = parse_correction(reply, user_text)
        if correction:
            db.add_mistake(session_id, user_text, correction.corrected, correction.explanation)

if __name__ == "__main__":
    main()