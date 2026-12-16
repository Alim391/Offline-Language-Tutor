"""Memory between runs: summaries of past lessons and a block for the system prompt.

Flow at the start of a run:
1. summarize_pending(): lessons that have no summary yet are summarized by the local model.
   Doing it at the next start (not at exit) means nothing is lost if the program was
   closed with Ctrl+C or crashed.
2. build_memory_block(): the summaries, recent mistakes and the end of the last lesson
   are put into one text block that is appended to the system prompt.
"""
import re
from typing import Callable

from app.llm.base import BaseLLM, LLMError
from app.storage.db import Database

MIN_MESSAGES_TO_SUMMARIZE = 4   # two exchanges; shorter lessons are skipped
MAX_SUMMARIES_PER_START = 3     # each one takes a few seconds on the local model
MEMORY_LESSONS = 3              # how many past lesson notes go into the prompt
MEMORY_MISTAKES = 5
MEMORY_TAIL_MESSAGES = 6
TAIL_CHARS = 300                # each message of the previous lesson is cut to this
TRANSCRIPT_CHARS = 6000         # the end of a long lesson is what gets summarized

SUMMARY_SYSTEM = (
    "You write short private notes about language lessons for the tutor's memory. "
    "Reply with 2 to 4 plain sentences in English, at most 70 words, no lists, no markdown. "
    "Mention: the topics that were discussed, personal facts the student shared "
    "(name, job, hobbies, family, plans), the kinds of mistakes the student made, and what "
    "to practise next. Do not invent anything that is not in the transcript."
)


def _transcript_text(rows: list[tuple[str, str]]) -> str:
    lines = [
        f"{'Student' if role == 'user' else 'Tutor'}: {content.strip()}" for role, content in rows
    ]
    return "\n".join(lines)[-TRANSCRIPT_CHARS:]


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def summarize_session(llm: BaseLLM, language: str, level: str, rows: list[tuple[str, str]]) -> str:
    messages = [
        {"role": "system", "content": SUMMARY_SYSTEM},
        {
            "role": "user",
            "content": (
                f"Lesson in {language}, student level {level}.\n\n"
                f"Transcript:\n{_transcript_text(rows)}\n\nWrite the note."
            ),
        },
    ]
    return _clean("".join(llm.stream(messages)))


def summarize_pending(
    db: Database, llm: BaseLLM, language: str, on_progress: Callable[[str], None] | None = None
) -> int:
    """Summarize earlier lessons that have no note yet. Returns how many were summarized."""
    say = on_progress or (lambda text: None)
    pending = db.pending_summaries(language)

    todo = []
    for session_id, level, count in pending:
        if count < MIN_MESSAGES_TO_SUMMARIZE:
            db.set_summary(session_id, "")  # too short, do not look at it again
        else:
            todo.append((session_id, level))

    done = 0
    for index, (session_id, level) in enumerate(todo[:MAX_SUMMARIES_PER_START], start=1):
        say(f"Updating notes about earlier lessons ({index}/{min(len(todo), MAX_SUMMARIES_PER_START)})...")
        try:
            summary = summarize_session(llm, language, level, db.get_transcript(session_id))
        except LLMError as e:
            say(f"(could not update the notes: {e})")
            break
        if summary:
            db.set_summary(session_id, summary)
            done += 1
    return done


def _shorten(text: str, limit: int) -> str:
    text = _clean(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def build_memory_block(db: Database, language: str) -> str:
    """The text appended to the system prompt. Always returns a block, even when empty."""
    lessons = db.recent_summaries(language, MEMORY_LESSONS)
    mistakes = db.recent_mistakes(language, MEMORY_MISTAKES)
    tail = db.last_messages(language, MEMORY_TAIL_MESSAGES)

    if not (lessons or mistakes or tail):
        return (
            "MEMORY OF EARLIER LESSONS: nothing recorded yet. If the student asks about "
            "earlier lessons, say that this is your first lesson together and you have no notes."
        )

    parts = [
        "MEMORY OF EARLIER LESSONS (private notes: use them naturally and only when relevant, "
        "never read them out as a list):"
    ]
    for _id, started_at, level, summary in lessons:
        parts.append(f"- {started_at[:10]} (level {level}): {summary}")
    if mistakes:
        parts.append("Recent mistakes of the student (what they wrote -> correct form):")
        parts += [f'- "{_shorten(o, 120)}" -> "{_shorten(c, 120)}"' for o, c in mistakes]
    if tail:
        parts.append("The end of the previous lesson:")
        for role, content in tail:
            parts.append(f"{'Student' if role == 'user' else 'Tutor'}: {_shorten(content, TAIL_CHARS)}")
    parts.append(
        "If the student asks about earlier lessons, answer only from these notes. If something "
        "is not in the notes, say that you do not remember it. Never invent lessons. "
        "In your first message of this lesson you may briefly mention one thing from the "
        "previous lesson."
    )
    return "\n".join(parts)


def lesson_memory(db: Database, language: str) -> str:
    """Everything the tutor should know at the start: past lessons and words to review."""
    from app.core.vocabulary import words_block

    parts = [build_memory_block(db, language), words_block(db, language)]
    return "\n\n".join(p for p in parts if p)


def prepare_memory(
    db: Database, llm: BaseLLM, language: str, on_progress: Callable[[str], None] | None = print
) -> str:
    """Summarize what is pending, then build the block for the system prompt."""
    summarize_pending(db, llm, language, on_progress)
    return lesson_memory(db, language)


def format_history(db: Database, limit: int = 10) -> str:
    """Plain list of recent lessons for the /history command (no model involved)."""
    rows = db.list_sessions(limit)
    if not rows:
        return "No lessons saved yet."
    lines = []
    for session_id, started_at, language, level, count, summary in rows:
        note = f" - {summary}" if summary else ""
        lines.append(f"#{session_id} {started_at[:16].replace('T', ' ')} {language} {level}, {count} messages{note}")
    return "\n".join(lines)