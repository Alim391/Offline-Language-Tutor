from typing import Iterator

from app.core.parsing import Correction, parse_correction
from app.llm.base import BaseLLM
from app.prompts import EXAMPLES, START_MESSAGE, build_system_prompt
from app.storage.db import Database

# How much of the running conversation is sent to the model, in characters.
# Older messages stay in self.messages but are left out of the request, so a long
# lesson cannot overflow the model's context window and silently lose its beginning.
MAX_HISTORY_CHARS = 9000


class TutorSession:
    """One lesson: keeps the history, talks to the LLM, saves everything to the database.

    It knows nothing about the console or the microphone: the UI layer (text or voice)
    just iterates over the chunks returned by start() / reply() and shows or speaks them.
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
    ) -> None:
        self.llm = llm
        self.db = db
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

    def _context(self) -> list[dict]:
        """System prompt, examples and as many of the newest messages as fit the budget."""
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
        return self.messages[: self._fixed] + kept

    def _exchange(self, user_content: str, student_text: str | None) -> Iterator[str]:
        self.last_correction = None
        self.messages.append({"role": "user", "content": user_content})

        parts: list[str] = []
        try:
            for chunk in self.llm.stream(self._context()):
                parts.append(chunk)
                yield chunk
        except BaseException:
            # LLMError, Ctrl+C, or the caller stopped iterating: drop the unanswered message
            self.messages.pop()
            raise

        reply = "".join(parts)
        self.last_reply = reply
        self.messages.append({"role": "assistant", "content": reply})

        if student_text is not None:
            self.db.add_message(self.session_id, "user", student_text)
        self.db.add_message(self.session_id, "assistant", reply)

        if student_text is not None:
            correction = parse_correction(reply, student_text)
            if correction:
                self.last_correction = correction
                self.db.add_mistake(
                    self.session_id, student_text, correction.corrected, correction.explanation
                )