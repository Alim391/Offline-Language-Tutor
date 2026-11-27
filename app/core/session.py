from typing import Iterator

from app.core.parsing import Correction, parse_correction
from app.llm.base import BaseLLM
from app.prompts import EXAMPLES, START_MESSAGE, build_system_prompt
from app.storage.db import Database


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
    ) -> None:
        self.llm = llm
        self.db = db
        self.session_id = db.create_session(language, level, explain_language)
        self.messages: list[dict] = [
            {"role": "system", "content": build_system_prompt(language, level, explain_language)}
        ]
        self.messages += EXAMPLES.get(language, [])
        self.last_correction: Correction | None = None
        self.last_reply = ""

    def start(self) -> Iterator[str]:
        """The tutor speaks first. The service message is not saved to the database."""
        yield from self._exchange(START_MESSAGE, student_text=None)

    def reply(self, user_text: str) -> Iterator[str]:
        """Answer the student. Yields the reply in chunks as the model produces them."""
        yield from self._exchange(user_text, student_text=user_text)

    def _exchange(self, user_content: str, student_text: str | None) -> Iterator[str]:
        self.last_correction = None
        self.messages.append({"role": "user", "content": user_content})

        parts: list[str] = []
        try:
            for chunk in self.llm.stream(self.messages):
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