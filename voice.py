# from app.config import (
#     MODEL,
#     TEMPERATURE,
#     EXIT_COMMANDS,
#     DB_PATH,
#     DEFAULT_LANGUAGE,
#     DEFAULT_LEVEL,
#     DEFAULT_EXPLAIN_LANGUAGE,
#     SPEAK_REPLIES,
#     VOICES,
#     WHISPER_MODEL,
#     LANGUAGE_CODES,
#     CONFIRM_TRANSCRIPT,
# )
# from app.core.session import TutorSession
# from app.llm.base import LLMError
# from app.llm.ollama_client import OllamaLLM
# from app.speech.base import BaseSTT, BaseTTS, STTError
# from app.speech.faster_whisper_stt import FasterWhisperSTT
# from app.speech.mac_say import MacSayTTS
# from app.speech.recorder import Recorder
# from app.storage.db import Database
# from app.ui.console import print_stream, say_last_reply


# def listen(recorder: Recorder, stt: BaseSTT, language: str) -> str:
#     """Record one phrase (Enter to stop) and return the recognized text."""
#     print("Listening... speak, then press Enter.")
#     audio = recorder.record_until_enter()
#     print("Recognizing...")
#     return stt.transcribe(audio, language)


# def main() -> None:
#     language = input("Language to learn (e.g. Spanish): ").strip().capitalize() or DEFAULT_LANGUAGE
#     level = input("Your level (A1-C2): ").strip() or DEFAULT_LEVEL
#     explain_language = input("Explanations language: ").strip() or DEFAULT_EXPLAIN_LANGUAGE

#     stt = FasterWhisperSTT(WHISPER_MODEL, LANGUAGE_CODES)
#     print(f"Loading the speech model '{WHISPER_MODEL}' (the first run downloads it)...")
#     try:
#         stt.load()
#     except STTError as e:
#         print(e)
#         return

#     session = TutorSession(
#         OllamaLLM(MODEL, TEMPERATURE), Database(DB_PATH), language, level, explain_language
#     )
#     recorder = Recorder()
#     tts: BaseTTS | None = MacSayTTS(VOICES) if SPEAK_REPLIES else None
#     print(f"\nTutor is ready (model: {MODEL}). Type /exit to quit.\n")

#     print("Tutor: ", end="", flush=True)
#     try:
#         print_stream(session.start())
#     except LLMError as e:
#         print(f"\n{e}")
#         return
#     tts = say_last_reply(tts, session, language)

#     while True:
#         try:
#             typed = input("\nPress Enter to speak (or type a message): ").strip()
#         except (KeyboardInterrupt, EOFError):
#             print("\nBye!")
#             break
#         if typed in EXIT_COMMANDS:
#             print("Bye!")
#             break

#         if typed:
#             text = typed
#         else:
#             try:
#                 text = listen(recorder, stt, language)
#             except STTError as e:
#                 print(e)
#                 continue
#             except KeyboardInterrupt:
#                 print("\n(cancelled)")
#                 continue
#             if not text:
#                 print("(nothing recognized, try again)")
#                 continue
#             print(f"You (heard): {text}")
#             if CONFIRM_TRANSCRIPT:
#                 edited = input("Enter = send, type the right text to fix it, '-' = discard: ").strip()
#                 if edited == "-":
#                     continue
#                 if edited:
#                     text = edited

#         print("Tutor: ", end="", flush=True)
#         try:
#             print_stream(session.reply(text))
#             tts = say_last_reply(tts, session, language)
#         except LLMError as e:
#             print(f"\n{e}")
#         except KeyboardInterrupt:
#             print("\n(interrupted)")


# if __name__ == "__main__":
#     main()

import re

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
    WHISPER_MODEL,
    LANGUAGE_CODES,
    CONFIRM_TRANSCRIPT,
    AUTO_LISTEN,
    SILENCE_SECONDS,
    VOICE_EXIT_PHRASES,
)
from app.core.session import TutorSession
from app.llm.base import LLMError
from app.llm.ollama_client import OllamaLLM
from app.speech.base import BaseSTT, BaseTTS, STTError
from app.speech.faster_whisper_stt import FasterWhisperSTT
from app.speech.mac_say import MacSayTTS
from app.speech.recorder import Recorder
from app.storage.db import Database
from app.ui.console import print_stream, say_last_reply

MAX_CONSECUTIVE_ERRORS = 3


def normalize(text: str) -> str:
    """Lowercase and drop punctuation, so 'Stop.' matches 'stop'."""
    return re.sub(r"[^\w\s]", "", text.lower()).strip()


def listen(recorder: Recorder, stt: BaseSTT, language: str) -> str:
    """Push-to-talk: record one phrase (Enter to stop) and return the recognized text."""
    print("Listening... speak, then press Enter.")
    audio = recorder.record_until_enter()
    print("Recognizing...")
    return stt.transcribe(audio, language)


def listen_auto(recorder: Recorder, stt: BaseSTT, language: str) -> str:
    """Hands-free: wait for speech, stop after a pause, return the recognized text."""

    def show(state: str) -> None:
        if state == "listening":
            print("Listening...", flush=True)
        elif state == "done":
            print("Recognizing...", flush=True)

    audio = recorder.record_until_pause(SILENCE_SECONDS, on_state=show)
    return stt.transcribe(audio, language)


def main() -> None:
    language = input("Language to learn (e.g. Spanish): ").strip().capitalize() or DEFAULT_LANGUAGE
    level = input("Your level (A1-C2): ").strip() or DEFAULT_LEVEL
    explain_language = input("Explanations language: ").strip() or DEFAULT_EXPLAIN_LANGUAGE

    stt = FasterWhisperSTT(WHISPER_MODEL, LANGUAGE_CODES)
    print(f"Loading the speech model '{WHISPER_MODEL}' (the first run downloads it)...")
    try:
        stt.load()
    except STTError as e:
        print(e)
        return

    session = TutorSession(
        OllamaLLM(MODEL, TEMPERATURE), Database(DB_PATH), language, level, explain_language
    )
    recorder = Recorder()
    tts: BaseTTS | None = MacSayTTS(VOICES) if SPEAK_REPLIES else None

    if AUTO_LISTEN:
        print(f"\nTutor is ready (model: {MODEL}). Hands-free mode: just talk.")
        print("Say 'stop' to quit, or press Ctrl+C to pause and type.\n")
    else:
        print(f"\nTutor is ready (model: {MODEL}). Type /exit to quit.\n")

    print("Tutor: ", end="", flush=True)
    try:
        print_stream(session.start())
    except LLMError as e:
        print(f"\n{e}")
        return
    tts = say_last_reply(tts, session, language)

    errors = 0
    while True:
        if AUTO_LISTEN:
            heard = False
            try:
                text = listen_auto(recorder, stt, language)
                heard = True
                errors = 0
            except STTError as e:
                print(e)
                errors += 1
                if errors >= MAX_CONSECUTIVE_ERRORS:
                    print("Too many errors in a row, stopping hands-free mode.")
                    break
                continue
            except KeyboardInterrupt:
                try:
                    text = input(
                        "\n(paused) Type a message, /exit to quit, Enter to keep listening: "
                    ).strip()
                except (KeyboardInterrupt, EOFError):
                    print("\nBye!")
                    break
                if text in EXIT_COMMANDS:
                    print("Bye!")
                    break
                if not text:
                    continue

            if heard:
                if not text:
                    continue  # noise or silence, keep listening quietly
                print(f"You (heard): {text}")
                if normalize(text) in VOICE_EXIT_PHRASES:
                    print("Bye!")
                    break
        else:
            try:
                typed = input("\nPress Enter to speak (or type a message): ").strip()
            except (KeyboardInterrupt, EOFError):
                print("\nBye!")
                break
            if typed in EXIT_COMMANDS:
                print("Bye!")
                break

            if typed:
                text = typed
            else:
                try:
                    text = listen(recorder, stt, language)
                except STTError as e:
                    print(e)
                    continue
                except KeyboardInterrupt:
                    print("\n(cancelled)")
                    continue
                if not text:
                    print("(nothing recognized, try again)")
                    continue
                print(f"You (heard): {text}")
                if CONFIRM_TRANSCRIPT:
                    edited = input(
                        "Enter = send, type the right text to fix it, '-' = discard: "
                    ).strip()
                    if edited == "-":
                        continue
                    if edited:
                        text = edited

        print("Tutor: ", end="", flush=True)
        try:
            print_stream(session.reply(text))
            tts = say_last_reply(tts, session, language)
        except LLMError as e:
            print(f"\n{e}")
        except KeyboardInterrupt:
            print("\n(interrupted)")


if __name__ == "__main__":
    main()