"""Quiet background rating of the student's answers.

Each answer is rated on the CEFR scale by the local model, without telling the
model which level the student chose (so the choice cannot influence the rating).
Nothing is printed or spoken; the ratings only go to the database.

The worker pauses while the tutor is generating a reply (hold/release), so the
conversation stays fast. A job that fails is simply left unrated and is picked up
again at the next start.
"""
import itertools
import queue
import re
import threading
import time
from dataclasses import dataclass

from app.config import language_prompt_name
from app.llm.base import BaseLLM
from app.storage.db import Database

LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]
CONTEXT_CHARS = 200
BACKFILL_LIMIT = 30   # old unrated answers picked up per start

RATING_SYSTEM = """You are an examiner of {language} using the CEFR scale.
You will see one message from a language learner (it may come from speech recognition: ignore capitalization and punctuation).
Rate the CEFR level that this message demonstrates, judging vocabulary range, grammar complexity and correctness. Mistakes lower the rating.
A1: single words and memorised phrases.
A2: simple sentences about familiar things, basic tenses, many errors.
B1: connected sentences, opinions and reasons, common grammar mostly correct.
B2: clear detailed speech, wider vocabulary, complex sentences, few errors.
C1: fluent, precise, flexible, idiomatic.
C2: near-native control.
Reply with exactly one of: A1, A2, B1, B2, C1, C2, or NONE if the message is only a greeting, a single word, not written in {language}, or cannot be rated. No explanation."""


@dataclass(frozen=True)
class Job:
    message_id: int
    session_id: int
    language: str
    text: str
    context: str
    had_mistake: bool


def parse_level(answer: str) -> tuple[str | None, int | None]:
    """"B1." -> ("B1", 3); "NONE" or anything unclear -> (None, None)."""
    match = re.search(r"\b(A1|A2|B1|B2|C1|C2)\b", answer.upper())
    if match is None:
        return None, None
    return match.group(1), LEVELS.index(match.group(1)) + 1


class Evaluator:
    def __init__(self, llm: BaseLLM, db_path: str) -> None:
        self.llm = llm
        self.db_path = db_path
        self._queue: queue.PriorityQueue = queue.PriorityQueue()
        self._counter = itertools.count()
        self._cond = threading.Condition()
        self._pending = 0
        self._may_run = threading.Event()
        self._may_run.set()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    # ---- used by the session ----------------------------------------------------

    def submit(self, job: Job, backfill: bool = False) -> None:
        with self._cond:
            self._pending += 1
        # live answers (priority 0) go before old ones (priority 1)
        self._queue.put((1 if backfill else 0, next(self._counter), job))

    def submit_task(self, task) -> None:
        """Run task(db) in the background, after the ratings, and only while the tutor
        is not generating (used for the notes about earlier lessons)."""
        with self._cond:
            self._pending += 1
        self._queue.put((2, next(self._counter), task))

    def backfill(self, db: Database, language: str, limit: int = BACKFILL_LIMIT) -> int:
        """Queue old answers that were never rated (older lessons, interrupted runs)."""
        rows = db.unrated_student_messages(language, limit)
        for message_id, session_id, text, had_mistake, context in rows:
            self.submit(
                Job(message_id, session_id, language, text, context[-CONTEXT_CHARS:], had_mistake),
                backfill=True,
            )
        return len(rows)

    def hold(self) -> None:
        """Do not start new ratings (the tutor is generating a reply)."""
        self._may_run.clear()

    def release(self) -> None:
        self._may_run.set()

    @property
    def pending(self) -> int:
        with self._cond:
            return self._pending

    def drain(self, timeout: float) -> bool:
        """Wait until every queued rating is done. Returns False on timeout."""
        self._may_run.set()
        deadline = time.monotonic() + timeout
        with self._cond:
            while self._pending > 0:
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._cond.wait(left)
        return True

    # ---- worker ---------------------------------------------------------------------

    def _run(self) -> None:
        db = Database(self.db_path)  # SQLite connections belong to one thread
        while True:
            _priority, _n, job = self._queue.get()
            self._may_run.wait()
            try:
                if callable(job):
                    job(db)
                else:
                    self._rate(db, job)
            except Exception:
                pass  # left unrated, tried again at the next start
            finally:
                with self._cond:
                    self._pending -= 1
                    self._cond.notify_all()

    def _rate(self, db: Database, job: Job) -> None:
        user = f"Message to rate:\n{job.text}"
        if job.context.strip():
            user = f"For context, the tutor had just said: {job.context.strip()}\n\n" + user
        messages = [
            {"role": "system", "content": RATING_SYSTEM.format(language=language_prompt_name(job.language))},
            {"role": "user", "content": user},
        ]
        answer = "".join(self.llm.stream(messages))
        level, level_num = parse_level(answer)
        db.add_assessment(job.message_id, job.session_id, level, level_num, job.had_mistake)


def wait_for_ratings(evaluator: Evaluator | None, timeout: float = 15.0, say=print) -> None:
    """At exit: give the background rating a few seconds to finish."""
    if evaluator is None or evaluator.pending == 0:
        return
    say("Saving ratings of your answers...")
    try:
        evaluator.drain(timeout)
    except KeyboardInterrupt:
        pass