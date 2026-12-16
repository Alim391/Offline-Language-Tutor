import re
from typing import Iterator

from app.core.evaluator import CONTEXT_CHARS, Evaluator, Job
from app.core.parsing import Correction, parse_correction
from app.core.progress import is_progress_question, progress_note
from app.core.vocabulary import learn_from_exchange, translate_missing
from app.config import ADD_WORD_REPLIES, LANGUAGES, LANGUAGE_CODES, language_prompt_name
from app.core.commands import parse_add_word
from app.core import vocabulary
from app.speech.streaming import script_of
from app.llm.base import BaseLLM
from app.prompts import EXAMPLES, START_MESSAGE, build_system_prompt
from app.storage.db import Database

# How much of the running conversation is sent to the model, in characters.
# Older messages stay in self.messages but are left out of the request, so a long
# lesson cannot overflow the model's context window and silently lose its beginning.
MAX_HISTORY_CHARS = 9000

# When the conversation fills this share of MAX_HISTORY_CHARS, its older part is
# summarized into a short note (in the background) instead of being silently dropped.
COMPRESS_AT = 0.8
COMPRESS_SYSTEM = (
    "Summarize this part of a language lesson for the tutor's memory in 2 to 3 plain "
    "sentences in English: the topics, facts the student shared and the mistakes they made. "
    "No lists, no markdown, do not invent anything."
)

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
        self._base_system = system_prompt
        self._earlier: list[str] = []          # summaries of compressed parts of this lesson
        self._db_ids: dict[int, int] = {}      # id(message dict) -> message id in the database
        self._pending_compression: tuple | None = None
        self._compressing = False
        self.messages: list[dict] = [{"role": "system", "content": system_prompt}]
        self.messages += EXAMPLES.get(language, [])
        self._fixed = len(self.messages)  # system prompt + examples are always sent
        self.last_correction: Correction | None = None
        self.last_reply = ""
        self.last_was_question = False
        self._spoken_code: str | None = None
        self.last_words: dict = {"added": [], "reviewed": []}
        self.last_ids: dict = {"student": None, "tutor": None}
        self.last_was_command = False
        # the word "this" points to in "add this to my dictionary": the last word the
        # tutor introduced or the student asked about
        self.word_in_focus: tuple[str, str] | None = None   # (word, translation)

    # ---- memory of this lesson ---------------------------------------------------------

    def _history_chars(self) -> int:
        return sum(len(m["content"]) for m in self.messages[self._fixed:]) + sum(map(len, self._earlier))

    def context_usage(self) -> float:
        """How full the lesson memory is, 0..1 (what the page shows as a percentage)."""
        return min(1.0, self._history_chars() / self.max_history_chars)

    def _set_system(self) -> None:
        content = self._base_system
        if self._earlier:
            content += "\n\nEARLIER IN THIS LESSON (summary):\n" + "\n".join(self._earlier)
        self.messages[0] = {"role": "system", "content": content}

    def fresh_start(self) -> None:
        """"Start with a clean slate": the tutor forgets this conversation (it stays in
        the history and in the progress), and the lesson goes on."""
        self.messages = self.messages[: self._fixed]
        self._earlier = []
        self._pending_compression = None
        self._set_system()

    def forget_message(self, message_id: int) -> bool:
        """Delete one message: from the database and from what the tutor sees."""
        for message in self.messages[self._fixed:]:
            if self._db_ids.get(id(message)) == message_id:
                self.messages.remove(message)
                break
        return self.db.delete_message(message_id)

    def _maybe_compress(self) -> None:
        """Too much conversation for the model: summarize the older half in the background."""
        if self.evaluator is None or self._compressing or self.context_usage() < COMPRESS_AT:
            return
        history = self.messages[self._fixed:]
        old, used = [], 0
        for message in history[:-2]:                 # the newest exchange always stays
            old.append(message)
            used += len(message["content"])
            if used >= self._history_chars() / 2 and message["role"] == "assistant":
                break
        if not old:
            return
        text = "\n".join(f"{'Student' if m['role'] == 'user' else 'Tutor'}: {m['content']}" for m in old)
        self._compressing = True
        llm = self.llm

        def task(_db) -> None:
            try:
                summary = " ".join("".join(llm.stream([
                    {"role": "system", "content": COMPRESS_SYSTEM},
                    {"role": "user", "content": text[-6000:]},
                ])).split())
                if summary:
                    self._pending_compression = (old, summary)
            finally:
                self._compressing = False

        self.evaluator.submit_task(task)

    def _apply_compression(self) -> None:
        pending, self._pending_compression = self._pending_compression, None
        if pending is None:
            return
        old, summary = pending
        ids = {id(m) for m in old}
        self.messages = self.messages[: self._fixed] + [
            m for m in self.messages[self._fixed:] if id(m) not in ids
        ]
        self._earlier.append(summary)
        self._set_system()

    def start(self) -> Iterator[str]:
        """The tutor speaks first. The service message is not saved to the database."""
        yield from self._exchange(START_MESSAGE, student_text=None)

    def reply(self, user_text: str, spoken_code: str | None = None) -> Iterator[str]:
        """Answer the student. Yields the reply in chunks as the model produces them.

        spoken_code: the language speech recognition heard ("ru"), if it was speech.
        """
        self._spoken_code = spoken_code
        yield from self._exchange(user_text, student_text=user_text)

    def is_command(self, text: str) -> bool:
        """"Add this to my dictionary" (in any of the ten languages)."""
        return parse_add_word(text)[0]

    def _add_word_command(self, text: str) -> Iterator[str]:
        """Handle "add ... to my dictionary" at once, without asking the model.
        Not a conversation turn: not rated, not corrected, not in the tutor's memory."""
        _is, word = parse_add_word(text)
        replies = ADD_WORD_REPLIES.get(self.explain_language, ADD_WORD_REPLIES["English"])
        translation = ""
        if word is None and self.word_in_focus is not None:
            word, translation = self.word_in_focus
        self.last_words = {"added": [], "reviewed": []}
        if word is None:
            examples = {"Chinese": "海滩", "Hindi": "समुद्र", "Arabic": "شاطئ", "Bengali": "সমুদ্র",
                        "Russian": "пляж", "Spanish": "playa", "French": "plage", "Portuguese": "praia",
                        "Indonesian": "pantai"}
            reply = replies["which"].format(example=examples.get(self.language, "beach"))
        elif vocabulary.add_word(self.db, self.language, word, translation, "", "", "manual"):
            reply = replies["added"].format(w=word)
            self.last_words["added"] = [word]
            if not translation and self.evaluator is not None:
                llm, language, target = self.llm, self.language, self.explain_language
                self.evaluator.submit_task(lambda db: vocabulary.translate_missing(db, llm, language, target))
        else:
            reply = replies["exists"].format(w=word)
        self.last_reply = reply
        student_id = self.db.add_message(self.session_id, "user", text)
        tutor_id = self.db.add_message(self.session_id, "assistant", reply)
        self.last_ids = {"student": student_id, "tutor": tutor_id}
        yield reply

    def _remember_focus(self, student_text: str | None, reply: str, question: bool) -> None:
        new = vocabulary.parse_new_word(reply)
        if new is not None:
            self.word_in_focus = new
            return
        if question and student_text:
            quoted = re.search(r"[«\"“'„]([^«»\"“”'„]{1,40})[»\"”'“]", student_text)
            if quoted:
                self.word_in_focus = (quoted.group(1).strip(), "")
                return
            study = LANGUAGES.get(self.language, {}).get("script")
            words = [w.strip(".,!?¿¡;:") for w in student_text.split()]
            foreign = [w for w in words if w and script_of(w) == study]
            if foreign and script_of(student_text) != study:
                self.word_in_focus = (" ".join(foreign[:3]), "")

    def is_question(self, text: str, spoken_code: str | None = None) -> bool:
        """True if the student used the explanation language: a question ("what does
        'home' mean?"), not an attempt to speak the studied language. Such a message is
        never corrected and never counted as a mistake."""
        if self.explain_language == self.language:
            return False
        if spoken_code is not None:
            return spoken_code == LANGUAGE_CODES.get(self.explain_language)
        study = LANGUAGES.get(self.language, {}).get("script")
        explain = LANGUAGES.get(self.explain_language, {}).get("script")
        return bool(study and explain and study != explain and script_of(text) == explain)

    def _question_note(self) -> str:
        language = language_prompt_name(self.language)
        explain = language_prompt_name(self.explain_language)
        return (
            f"NOTE: the student's next message is written in {explain}. It is a question or a "
            f"request for help, not an attempt to speak {language}. Do NOT write a Correction "
            f"or an Explanation block and do not translate their message. Answer briefly in "
            f"{explain}, give the {language} word or phrase in «», then invite them to continue "
            f"in {language}. If they asked about a word, end with one empty line and the line "
            f"New word: <the word in {language}> — <translation in {explain}>."
        )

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
        self.last_was_command = student_text is not None and self.is_command(student_text)
        if self.last_was_command:
            self.last_correction = None
            self.last_was_question = False
            yield from self._add_word_command(student_text)
            return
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
        self._apply_compression()
        previous_tutor = next(
            (m["content"] for m in reversed(self.messages) if m["role"] == "assistant"), ""
        )
        user_message = {"role": "user", "content": user_content}
        self.messages.append(user_message)
        question = student_text is not None and self.is_question(student_text, self._spoken_code)
        self._spoken_code = None
        self.last_was_question = question
        notes = []
        if asking:
            notes.append(progress_note(self.db, self.language, self.level, self.explain_language))
        if question:
            notes.append(self._question_note())
        note = "\n\n".join(notes)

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
        tutor_message = {"role": "assistant", "content": reply}
        self.messages.append(tutor_message)

        message_id = None
        if student_text is not None:
            message_id = self.db.add_message(self.session_id, "user", student_text)
            self._db_ids[id(user_message)] = message_id
        tutor_id = self.db.add_message(self.session_id, "assistant", reply)
        self._db_ids[id(tutor_message)] = tutor_id
        self.last_ids = {"student": message_id, "tutor": tutor_id}

        had_mistake = False
        if student_text is not None and not question:   # a question is never a mistake
            correction = parse_correction(reply, student_text)
            if correction:
                had_mistake = True
                self.last_correction = correction
                self.db.add_mistake(
                    self.session_id, student_text, correction.corrected, correction.explanation
                )

        try:
            self.last_words = learn_from_exchange(
                self.db, self.language, student_text, reply, self.last_correction
            )
        except Exception:
            self.last_words = {"added": [], "reviewed": []}   # the dictionary must never break a lesson
        if self.last_words["added"] and self.evaluator is not None:
            llm, language, target = self.llm, self.language, self.explain_language
            self.evaluator.submit_task(lambda db: translate_missing(db, llm, language, target))

        self._remember_focus(student_text, reply, question)
        self._maybe_compress()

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