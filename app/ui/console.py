from typing import Iterable

from app.config import LANGUAGES, LEVELS, find_language


def print_stream(chunks: Iterable[str]) -> None:
    """Print the reply chunk by chunk as it arrives."""
    for text in chunks:
        print(text, end="", flush=True)
    print()


def language_menu() -> str:
    """'1. English  2. Русский (Russian) ...' for the console."""
    items = []
    for number, (name, info) in enumerate(LANGUAGES.items(), start=1):
        label = name if info["native"] == name else f"{info['native']} ({name})"
        items.append(f"{number}. {label}")
    return "\n".join(items)


def choose_language(question: str, default: str, ask=input, say=print) -> str:
    """Ask until the answer is a supported language (number, name or native name)."""
    while True:
        answer = ask(f"{question} [{default}]: ").strip()
        if not answer:
            return default
        name = find_language(answer)
        if name is not None:
            return name
        say("Unknown language. Type its number or name from the list.")


def choose_level(default: str, ask=input, say=print) -> str:
    while True:
        answer = ask(f"Your level ({'/'.join(LEVELS)}) [{default}]: ").strip().upper()
        if not answer:
            return default
        if answer in LEVELS:
            return answer
        say(f"Type one of: {', '.join(LEVELS)}.")


def ask_lesson_settings(
    default_language: str, default_level: str, default_explain: str, ask=input, say=print
) -> tuple[str, str, str]:
    """The three questions at the start of a console lesson."""
    say("Languages:\n" + language_menu())
    language = choose_language("Language to learn", default_language, ask, say)
    level = choose_level(default_level, ask, say)
    explain = choose_language("Explanations language", default_explain, ask, say)
    return language, level, explain
