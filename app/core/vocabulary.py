"""The student's dictionary: words to review, and how they come back into lessons.

Where words come from:
- corrections: the words that differ between what the student said and the corrected
  sentence ("I go" -> "I went": the word "went", with "go" as the note);
- the tutor's "New word: <word> — <translation>" line;
- the student, from the web page (select a word in the chat, or type it).

How they come back: a few words that are due go into the system prompt of the next
lesson, and the tutor weaves them into the conversation. When the student uses a word
correctly, it counts as a successful review and comes back later (1, 3, 7, 14, 30 days).
After LEARNED_AFTER successful reviews the word is "learned".
"""
import difflib
import re
from datetime import datetime, timedelta, timezone

from app.config import language_prompt_name
from app.core.parsing import Correction
from app.llm.base import BaseLLM
from app.storage.db import Database

REVIEW_DAYS = [1, 3, 7, 14, 30, 60]
LEARNED_AFTER = 3
WORDS_PER_LESSON = 6
MAX_PHRASE_TOKENS = 3          # longer differences are rewrites, not a word to learn
NO_SPACES = {"Chinese"}        # written without spaces between words

_NEW_WORD = re.compile(
    r"^[ \t*_>#-]*new word[ \t*_]*:[ \t*_]*(.+?)[ \t]*[—–-]+[ \t]*(.+?)[ \t*_]*$",
    re.IGNORECASE | re.MULTILINE,
)
_EDGE = " \t.,!?;:¡¿。，！？、«»“”\"'()[]—–-…"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def status(successes: int) -> str:
    if successes >= LEARNED_AFTER:
        return "learned"
    return "learning" if successes > 0 else "new"


def _tokens(text: str, language: str) -> list[str]:
    if language in NO_SPACES:
        return [ch for ch in text if not ch.isspace()]
    return text.split()


def _join(tokens: list[str], language: str) -> str:
    return ("" if language in NO_SPACES else " ").join(tokens).strip(_EDGE)


def correction_words(original: str, corrected: str, language: str) -> list[tuple[str, str]]:
    """The words to learn from one correction: [(right form, what was said instead)].

    'I go to the park yesterday' -> 'I went to the park yesterday' gives [('went', 'go')].
    """
    said = [t.strip(_EDGE).lower() for t in _tokens(original, language)]
    right_raw = _tokens(corrected, language)
    right = [t.strip(_EDGE).lower() for t in right_raw]
    out = []
    matcher = difflib.SequenceMatcher(a=said, b=right, autojunk=False)
    if matcher.ratio() < 0.5:
        return []                       # the sentence was rewritten, not one word fixed
    for op, a1, a2, b1, b2 in matcher.get_opcodes():
        if op not in ("replace", "insert") or b2 - b1 > MAX_PHRASE_TOKENS:
            continue
        if (op == "insert" and language not in NO_SPACES and b2 - b1 == 1
                and len(right[b1]) <= 3 and b2 < len(right_raw)):
            b2 += 1                     # "to" alone is useless: keep "to play"
        word = _join(right_raw[b1:b2], language)
        wrong = _join(_tokens(original, language)[a1:a2], language) if op == "replace" else ""
        if word and any(ch.isalpha() for ch in word):
            out.append((word, wrong))
    return out[:2]


def parse_new_word(reply: str) -> tuple[str, str] | None:
    """'New word: hospital — больница' -> ('hospital', 'больница')."""
    match = _NEW_WORD.search(reply)
    if match is None:
        return None
    word, translation = match.group(1).strip(_EDGE), match.group(2).strip(" .*_")
    return (word, translation) if word else None


def add_word(
    db: Database, language: str, word: str, translation: str = "", note: str = "",
    example: str = "", source: str = "manual",
) -> int | None:
    """Add a word that is due right away (it comes up in the next lesson)."""
    word = " ".join(word.split()).strip(_EDGE)
    if not word or len(word) > 80:
        return None
    return db.add_word(language, word, translation.strip(), note.strip(), example.strip(), source, _iso(_now()))


def _contains(text: str, word: str, language: str) -> bool:
    if language in NO_SPACES:
        return word in text
    return re.search(r"(?<!\w)" + re.escape(word.lower()) + r"(?!\w)", text.lower()) is not None


def record_use(db: Database, language: str, student_text: str, corrected_words: list[str]) -> list[str]:
    """The student used dictionary words: correct use = a successful review, a use that
    needed a correction starts the word again. Returns the words that were reviewed."""
    reviewed = []
    now = _now()
    for row in db.list_words(language):
        word = row["word"]
        if not _contains(student_text, word, language):
            continue
        if any(word.lower() == w.lower() for w in corrected_words):
            db.update_word(row["id"], successes=0, seen=row["seen"] + 1,
                           last_seen_at=_iso(now), due_at=_iso(now))
            continue
        successes = row["successes"] + 1
        days = REVIEW_DAYS[min(successes - 1, len(REVIEW_DAYS) - 1)]
        db.update_word(row["id"], successes=successes, seen=row["seen"] + 1,
                       last_seen_at=_iso(now), due_at=_iso(now + timedelta(days=days)))
        reviewed.append(word)
    return reviewed


def learn_from_exchange(
    db: Database, language: str, student_text: str | None, reply: str, correction: Correction | None
) -> dict:
    """After each reply: add new words, count reviews. Returns what happened, for the page."""
    added, reviewed = [], []
    corrected_words: list[str] = []
    if student_text is not None and correction is not None:
        for word, wrong in correction_words(student_text, correction.corrected, language):
            corrected_words.append(word)
            # note = what the student said instead; the page shows it as a hint
            if add_word(db, language, word, "", wrong, correction.corrected, "correction"):
                added.append(word)
            elif (found := db.find_word(language, word)) is not None:
                db.update_word(found[0], successes=0, due_at=_iso(_now()))
    new = parse_new_word(reply)
    if new is not None:
        word, translation = new
        if add_word(db, language, word, translation, "", "", "tutor"):
            added.append(word)
    if student_text:
        reviewed = record_use(db, language, student_text, corrected_words)
    return {"added": added, "reviewed": reviewed}


def due_words(db: Database, language: str, limit: int = WORDS_PER_LESSON) -> list[dict]:
    now = _iso(_now())
    words = [w for w in db.list_words(language) if w["due_at"] <= now]
    words.sort(key=lambda w: (w["successes"] >= LEARNED_AFTER, w["due_at"]))
    return words[:limit]


def words_block(db: Database, language: str) -> str:
    """The part of the system prompt that brings due words into the conversation."""
    words = due_words(db, language)
    if not words:
        return ""
    lines = []
    for w in words:
        said = f"the student said «{w['note']}» instead" if w["note"] and w["source"] == "correction" else w["note"]
        extra = ", ".join(x for x in (w["translation"], said) if x)
        lines.append(f"- {w['word']}" + (f" ({extra})" if extra else ""))
    return (
        "WORDS TO REVIEW (from the student's dictionary): use one or two of them naturally "
        "in your replies and ask questions that make the student use them. Do not list them "
        "and do not say they come from a dictionary.\n" + "\n".join(lines)
    )


def counts(db: Database, language: str) -> dict:
    out = {"new": 0, "learning": 0, "learned": 0, "due": 0}
    now = _iso(_now())
    for w in db.list_words(language):
        out[status(w["successes"])] += 1
        if w["due_at"] <= now and w["successes"] < LEARNED_AFTER:
            out["due"] += 1
    out["total"] = out["new"] + out["learning"] + out["learned"]
    return out


TRANSLATE_SYSTEM = (
    "You are a bilingual dictionary. Translate the {source} word or phrase into {target}. "
    "Reply with only the translation, one to four words, the most common meaning, "
    "no explanations, no quotes, no transliteration."
)


def translate(llm: BaseLLM, word: str, language: str, target: str) -> str:
    messages = [
        {"role": "system", "content": TRANSLATE_SYSTEM.format(
            source=language_prompt_name(language), target=language_prompt_name(target))},
        {"role": "user", "content": word},
    ]
    text = " ".join("".join(llm.stream(messages)).split())
    return text.strip(" .\"'«»“”*")[:80]


def translate_missing(db: Database, llm: BaseLLM, language: str, target: str, limit: int = 12) -> int:
    """Give every word without a translation its translation into the explanation
    language ("home" -> "дом"). Runs in the background, between replies."""
    done = 0
    for w in db.list_words(language):
        if done >= limit:
            break
        if w["translation"]:
            continue
        try:
            translation = translate(llm, w["word"], language, target)
        except Exception:
            break   # the model is not available now; tried again next time
        if translation and translation.lower() != w["word"].lower():
            db.update_word(w["id"], translation=translation)
            done += 1
    return done
