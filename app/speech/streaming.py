"""Speak the tutor's reply while it is still being written.

The reply is cut into sentences as the text streams in. Every finished
sentence goes to a background voice thread, so the tutor starts talking after
the first sentence instead of after the whole reply.

The reply format is: conversation (study language), then
"Correction: ..." (study language), then "Explanation: ..." (explanation
language). The splitter follows these labels and picks the right voice.
"""
import queue
import re
import threading
from typing import Iterable

from app.speech.base import BaseTTS, TTSError

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|\n+")
_LABEL = re.compile(r"^[\s*_#>\-]*(correction|explanation)[\s*_]*:[\s*_]*", re.IGNORECASE)
_MARKUP = re.compile(r"[*_`#<>]")


class SentenceSplitter:
    """Turns streamed text chunks into (part, sentence) pairs.

    part is "talk", "correction" or "explanation".
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._prev_newline = False
        self.part = "talk"

    def feed(self, text: str) -> list[tuple[str, str]]:
        self._buffer += text
        out: list[tuple[str, str]] = []
        while True:
            match = _SENTENCE_END.search(self._buffer)
            if match is None:
                break
            piece, sep = self._buffer[: match.start()], match.group()
            self._buffer = self._buffer[match.end():]
            out.extend(self._handle(piece, sep))
        return out

    def flush(self) -> list[tuple[str, str]]:
        piece, self._buffer = self._buffer, ""
        return self._handle(piece, "")

    def _handle(self, piece: str, sep: str) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        text = piece.strip()
        newlines = sep.count("\n")
        blank_line = newlines >= 2 or (newlines >= 1 and not text and self._prev_newline)

        if text:
            label = _LABEL.match(text)
            if label:
                self.part = label.group(1).lower()
                text = text[label.end():]
            text = _MARKUP.sub("", text).strip()
            if re.search(r"\w", text):
                out.append((self.part, text))
            self._prev_newline = newlines >= 1
        elif newlines >= 1:
            self._prev_newline = True

        if blank_line:
            # an empty line ends the Correction/Explanation block
            self.part = "talk"
        return out


class SpeechQueue:
    """Speaks sentences one after another in a background thread."""

    def __init__(self, tts: BaseTTS) -> None:
        self._tts = tts
        self._queue: queue.Queue = queue.Queue()
        self.error: TTSError | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def say(self, text: str, language: str) -> None:
        self._queue.put((text, language))

    def wait(self) -> None:
        """Block until everything queued has been spoken."""
        self._queue.put(None)
        self._thread.join()

    def cancel(self) -> None:
        """Drop everything that is waiting and stop the current sentence."""
        try:
            while True:
                self._queue.get_nowait()
        except queue.Empty:
            pass
        stop = getattr(self._tts, "stop", None)
        if callable(stop):
            stop()
        self._queue.put(None)

    def _run(self) -> None:
        while True:
            item = self._queue.get()
            if item is None:
                return
            if self.error is not None:
                continue
            try:
                self._tts.speak(*item)
            except TTSError as e:
                self.error = e


def speak_stream(
    chunks: Iterable[str],
    tts: BaseTTS | None,
    language: str,
    explain_language: str,
    speak_correction: bool = True,
    speak_explanation: bool = True,
    correction_intros: dict[str, str] | None = None,
) -> BaseTTS | None:
    """Print the reply as it arrives and speak it sentence by sentence.

    Before the corrected sentence the tutor says a short intro in the explanation
    language (for example "Правильно будет сказать:"), taken from correction_intros.

    Returns tts, or None if the voice stopped working (same as say_last_reply).
    """
    explain_language = explain_language.strip().capitalize()
    splitter = SentenceSplitter()
    speech = SpeechQueue(tts) if tts is not None else None
    intro = (correction_intros or {}).get(explain_language)
    last_part: str | None = None

    silent: set[str] = set()

    def say(text: str, lang: str) -> None:
        if lang in silent:
            return
        if not tts.can_speak(lang):
            silent.add(lang)
            print(f"\n[no voice for {lang}: this part is shown as text only]")
            return
        speech.say(text, lang)

    def enqueue(pairs: list[tuple[str, str]]) -> None:
        nonlocal last_part
        if speech is None:
            return
        for part, sentence in pairs:
            if part == "explanation":
                if speak_explanation:
                    say(sentence, explain_language)
            elif part == "correction":
                if speak_correction:
                    if last_part != "correction" and intro:
                        say(intro, explain_language)
                    say(sentence, language)
            else:
                say(sentence, language)
            last_part = part

    try:
        for text in chunks:
            print(text, end="", flush=True)
            enqueue(splitter.feed(text))
        print()
        enqueue(splitter.flush())
    except BaseException:
        if speech is not None:
            speech.cancel()
        raise

    if speech is None:
        return None
    speech.wait()
    if speech.error is not None:
        print(f"[voice disabled: {speech.error}]")
        return None
    return tts