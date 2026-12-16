import re
import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Correction:
    corrected: str
    explanation: str | None


# "Correction: ..." on one line; tolerates **bold** markers around the label.
_CORRECTION_RE = re.compile(
    r"^[ \t]*\**Correction\**[ \t]*:[ \t]*\**[ \t]*(.+?)[ \t]*$",
    re.IGNORECASE | re.MULTILINE,
)

# "Explanation: ..." until the first blank line, a "New word:" line or the end of the reply.
_EXPLANATION_RE = re.compile(
    r"^[ \t]*\**Explanation\**[ \t]*:[ \t]*\**[ \t]*(.+?)(?=\n[ \t]*\n|\n[ \t*_]*New word|\Z)",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)

# The model sometimes writes "Correction: none" instead of omitting the block.
_NO_MISTAKE_RE = re.compile(
    r"^(none|n/a|no (mistakes?|errors?|corrections?)( needed)?|нет ошибок|-+)\.?$",
    re.IGNORECASE,
)


def _clean(text: str) -> str:
    """Collapse whitespace and strip decorative quotes/asterisks."""
    return " ".join(text.split()).strip(" *_\"'«»")


def _normalize(text: str) -> str:
    """Lowercase and drop punctuation, to compare two sentences loosely.

    Vowel signs of Hindi/Bengali are combining marks, not "word" characters for
    regex, so they are kept explicitly: «मेरा» and «मेरी» must stay different."""
    kept = [
        ch if ch.isalnum() or unicodedata.category(ch).startswith("M") else " "
        for ch in text.lower()
    ]
    return " ".join("".join(kept).split())


def parse_correction(reply: str, original: str) -> Correction | None:
    """Return the correction from the tutor's reply, or None if there is no real one."""
    match = _CORRECTION_RE.search(reply)
    if not match:
        return None

    corrected = _clean(match.group(1))
    if not corrected or _NO_MISTAKE_RE.match(corrected):
        return None
    if _normalize(corrected) == _normalize(original):
        return None  # the "correction" is just the same sentence

    explanation = None
    exp_match = _EXPLANATION_RE.search(reply)
    if exp_match:
        explanation = _clean(exp_match.group(1)) or None

    return Correction(corrected=corrected, explanation=explanation)


# For the voice: everything the tutor says except the Correction/Explanation blocks.
_CORRECTION_LINE_RE = re.compile(
    r"^[ \t]*\**Correction\**[ \t]*:.*$", re.IGNORECASE | re.MULTILINE
)
_EXPLANATION_BLOCK_RE = re.compile(
    r"^[ \t]*\**Explanation\**[ \t]*:.*?(?=\n[ \t]*\n|\Z)",
    re.IGNORECASE | re.MULTILINE | re.DOTALL,
)


_NEW_WORD_LINE_RE = re.compile(r"^[ \t*_]*New word[ \t*_]*:.*$", re.IGNORECASE | re.MULTILINE)


def spoken_text(reply: str) -> str:
    """The part of the reply that should be read aloud (no corrections, no markdown)."""
    text = _NEW_WORD_LINE_RE.sub("", reply)
    text = _EXPLANATION_BLOCK_RE.sub("", text)
    text = _CORRECTION_LINE_RE.sub("", text)
    text = re.sub(r"[*_#`>]+", "", text)
    return " ".join(text.split())