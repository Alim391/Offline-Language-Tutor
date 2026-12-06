from typing import Iterator

from app.core.evaluator import CONTEXT_CHARS, Evaluator, Job
from app.core.parsing import Correction, parse_correction
from app.core.progress import is_progress_question, progress_note
from app.llm.base import BaseLLM
from app.prompts import EXAMPLES, START_MESSAGE, build_system_prompt
from app.storage.db import Database

# How much of the running conversation is sent to the model, in characters.
# Older messages stay in self.messages but are left out of the request, so a long
# lesson cannot overflow the model's context window and silently lose its beginning.
MAX_HISTORY_CHARS = 9000

# When the student asks about their level, wait this long for the latest ratings.
RATING_WAIT_SECONDS = 20.0


class TutorSession:
    """One lesson: keeps the history, talks to the LLM, saves everything to the database.

    It knows nothing about the console or the microphone: the UI layer (text or voice)
    just iterates over the chunks returned by start() / reply() and shows or speaks them.

    If an evaluator is given, every student answer is rated quietly in the background.
    The ratings are never shown or spoken unless the student asks about their level.
    """

    def __init__(
        self,
        llm: BaseLLM,
        db: Database,
        language: str,
        level: str,
        explain_language: str,
        memory: str = "",
        max_history_chars: int = MAX_HISTORY_CHARS,
        evaluator: Evaluator | None = None,
    ) -> None:
        self.llm = llm
        self.db = db
        self.language = language
        self.level = level
        self.explain_language = explain_language
        self.evaluator = evaluator
        self.max_history_chars = max_history_chars
        self.session_id = db.create_session(language, level, explain_language)
        system_prompt = build_system_prompt(language, level, explain_language)
        if memory:
            system_prompt += "\n\n" + memory
        self.messages: list[dict] = [{"role": "system", "content": system_prompt}]
        self.messages += EXAMPLES.get(language, [])
        self._fixed = len(self.messages)  # system prompt + examples are always sent
        self.last_correction: Correction | None = None
        self.last_reply = ""

    def start(self) -> Iterator[str]:
        """The tutor speaks first. The service message is not saved to the database."""
        yield from self._exchange(START_MESSAGE, student_text=None)

    def reply(self, user_text: str) -> Iterator[str]:
        """Answer the student. Yields the reply in chunks as the model produces them."""
        yield from self._exchange(user_text, student_text=user_text)

    def _context(self, extra_system: str = "") -> list[dict]:
        """System prompt, examples and as many of the newest messages as fit the budget.

        extra_system is a one-off system note placed just before the newest message.
        """
        history = self.messages[self._fixed:]
        kept: list[dict] = []
        used = 0
        for message in reversed(history):
            used += len(message["content"])
            if used > self.max_history_chars and kept:
                break
            kept.append(message)
        kept.reverse()
        while len(kept) > 1 and kept[0]["role"] != "user":
            kept.pop(0)  # never start the history with a tutor reply
        if extra_system:
            kept = kept[:-1] + [{"role": "system", "content": extra_system}] + kept[-1:]
        return self.messages[: self._fixed] + kept

    def _exchange(self, user_content: str, student_text: str | None) -> Iterator[str]:
        asking = student_text is not None and is_progress_question(student_text)
        if self.evaluator is not None:
            if asking:
                self.evaluator.drain(RATING_WAIT_SECONDS)  # so the newest answers count
            self.evaluator.hold()  # the rating must not slow the reply down
        try:
            yield from self._run_exchange(user_content, student_text, asking)
        finally:
            if self.evaluator is not None:
                self.evaluator.release()

    def _run_exchange(
        self, user_content: str, student_text: str | None, asking: bool
    ) -> Iterator[str]:
        self.last_correction = None
        previous_tutor = next(
            (m["content"] for m in reversed(self.messages) if m["role"] == "assistant"), ""
        )
        self.messages.append({"role": "user", "content": user_content})
        note = (
            progress_note(self.db, self.language, self.level, self.explain_language)
            if asking
            else ""
        )

        parts: list[str] = []
        try:
            for chunk in self.llm.stream(self._context(note)):
                parts.append(chunk)
                yield chunk
        except BaseException:
            # LLMError, Ctrl+C, or the caller stopped iterating: drop the unanswered message
            self.messages.pop()
            raise

        reply = "".join(parts)
        self.last_reply = reply
        self.messages.append({"role": "assistant", "content": reply})

        message_id = None
        if student_text is not None:
            message_id = self.db.add_message(self.session_id, "user", student_text)
        self.db.add_message(self.session_id, "assistant", reply)

        had_mistake = False
        if student_text is not None:
            correction = parse_correction(reply, student_text)
            if correction:
                had_mistake = True
                self.last_correction = correction
                self.db.add_mistake(
                    self.session_id, student_text, correction.corrected, correction.explanation
                )

        if self.evaluator is not None and message_id is not None:
            self.evaluator.submit(
                Job(
                    message_id,
                    self.session_id,
                    self.language,
                    student_text,
                    previous_tutor[-CONTEXT_CHARS:],
                    had_mistake,
                )
            )