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

from app.config import LANGUAGES
from app.speech.base import BaseTTS, TTSError

_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+|\n+")
_LABEL = re.compile(r"^[\s*_#>\-]*(correction|explanation|new word)[\s*_]*:[\s*_]*", re.IGNORECASE)
_MARKUP = re.compile(r"[*_`#<>]")


_SCRIPT_RANGES = [
    ("cyrillic", 0x0400, 0x04FF),
    ("arabic", 0x0600, 0x06FF), ("arabic", 0x0750, 0x077F), ("arabic", 0xFB50, 0xFEFF),
    ("devanagari", 0x0900, 0x097F),
    ("bengali", 0x0980, 0x09FF),
    ("han", 0x3400, 0x4DBF), ("han", 0x4E00, 0x9FFF), ("han", 0x3000, 0x303F),
    ("latin", 0x0041, 0x024F), ("latin", 0x1E00, 0x1EFF),
]


def char_script(ch: str) -> str | None:
    code = ord(ch)
    for name, low, high in _SCRIPT_RANGES:
        if low <= code <= high:
            return name
    return None


def script_of(text: str) -> str | None:
    """'latin', 'cyrillic', 'arabic', 'han', 'devanagari' or 'bengali': the writing
    system most letters of the text use (None if there are no letters)."""
    counts: dict[str, int] = {}
    for ch in text:
        if ch.isalpha() or "\u0900" <= ch <= "\u09FF":   # Indic vowel signs are not isalpha()
            script = char_script(ch)
            if script:
                counts[script] = counts.get(script, 0) + 1
    if not counts:
        return None
    return max(counts, key=counts.get)


def voice_language(sentence: str, language: str, explain_language: str) -> str:
    """The tutor sometimes answers in the explanation language (a question asked in
    Russian, for example). Then that sentence is read with the explanation voice,
    as long as the two languages use different alphabets and so can be told apart."""
    study = LANGUAGES.get(language, {}).get("script")
    other = LANGUAGES.get(explain_language, {}).get("script")
    if not study or not other or study == other:
        return language
    return explain_language if script_of(sentence) == other else language


_QUOTED = re.compile(r"«([^»]*)»|“([^”]*)”|„([^“”]*)[“”]|\"([^\"]*)\"")


def _runs_by_script(text: str, study: str, study_script: str, explain: str) -> list[tuple[str, str]]:
    """Unquoted text: words written in the studied language's alphabet are read by
    its voice, everything else by the explanation voice."""
    out: list[tuple[str, str]] = []
    for token in re.findall(r"\S+\s*", text):
        lang = study if script_of(token) == study_script else explain
        if out and (out[-1][1] == lang or script_of(token) is None):
            out[-1] = (out[-1][0] + token, out[-1][1])
        else:
            out.append((token, lang))
    return out


def split_by_language(text: str, study: str, explain: str) -> list[tuple[str, str]]:
    """Cut an explanation into pieces for the two voices.

    'Нужно «went», а не «go».' -> [('Нужно', ru), ('went', en), (', а не', ru), ('go.', en)...]
    Words in «» belong to the studied language (the prompt asks the model to quote them),
    unless they are written in the explanation language's alphabet (a quoted translation).
    """
    study_script = LANGUAGES.get(study, {}).get("script")
    explain_script = LANGUAGES.get(explain, {}).get("script")
    if study == explain or not study_script or not explain_script:
        return [(text, explain)]
    different = study_script != explain_script
    pieces: list[tuple[str, str]] = []
    pos = 0
    for match in _QUOTED.finditer(text):
        before = text[pos:match.start()]
        if before:
            pieces += _runs_by_script(before, study, study_script, explain) if different else [(before, explain)]
        inner = next(g for g in match.groups() if g is not None)
        lang = study
        if different and script_of(inner) not in (study_script, None):
            lang = explain
        pieces.append((inner, lang))
        pos = match.end()
    rest = text[pos:]
    if rest:
        pieces += _runs_by_script(rest, study, study_script, explain) if different else [(rest, explain)]

    merged: list[tuple[str, str]] = []
    for piece, lang in pieces:
        if not re.search(r"\w", piece):          # only punctuation: glue to the previous piece
            if merged:
                merged[-1] = (merged[-1][0] + piece, merged[-1][1])
            continue
        if merged and merged[-1][1] == lang:
            merged[-1] = (merged[-1][0] + " " + piece, lang)
        else:
            merged.append((piece, lang))
    return [(" ".join(t.split()), lang) for t, lang in merged if t.strip()]


Utterance = list[tuple[str, str]]   # pieces (text, language) said as one sound


def plan_sentence(
    part: str,
    sentence: str,
    last_part: str | None,
    language: str,
    explain_language: str,
    speak_correction: bool = True,
    speak_explanation: bool = True,
    intro: str | None = None,
) -> list[Utterance]:
    """What to say for one sentence of the reply, and in which voices.

    Shared by the console (speak_stream) and the web server, so both sound the same:
    - conversation: the studied language's voice; a sentence in the explanation
      language is split so that quoted words keep their own pronunciation;
    - correction: an intro in the explanation language, then the corrected sentence;
    - explanation: explanation voice, with the studied words in «» read by the
      studied language's voice, joined into one sound;
    - "New word:" lines are shown, not spoken.
    """
    if part == "new word":
        return []
    if part == "explanation":
        return [split_by_language(sentence, language, explain_language)] if speak_explanation else []
    if part == "correction":
        if not speak_correction:
            return []
        out: list[Utterance] = []
        if last_part != "correction" and intro:
            out.append([(intro, explain_language)])
        out.append([(sentence, language)])
        return out
    if voice_language(sentence, language, explain_language) == explain_language:
        return [split_by_language(sentence, language, explain_language)]
    return [[(sentence, language)]]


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
        self._queue.put([(text, language)])

    def say_utterance(self, pieces: Utterance) -> None:
        self._queue.put(pieces)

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
                if len(item) == 1:
                    self._tts.speak(*item[0])
                else:
                    self._tts.speak_mixed(item)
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

    def voiced(pieces: Utterance) -> Utterance:
        out = []
        for text, lang in pieces:
            if lang in silent:
                continue
            if not tts.can_speak(lang):
                silent.add(lang)
                print(f"\n[no voice for {lang}: this part is shown as text only]")
                continue
            out.append((text, lang))
        return out

    def enqueue(pairs: list[tuple[str, str]]) -> None:
        nonlocal last_part
        if speech is None:
            return
        for part, sentence in pairs:
            for utterance in plan_sentence(
                part, sentence, last_part, language, explain_language,
                speak_correction, speak_explanation, intro,
            ):
                pieces = voiced(utterance)
                if pieces:
                    speech.say_utterance(pieces)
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