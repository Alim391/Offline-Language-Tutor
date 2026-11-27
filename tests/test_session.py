from typing import Iterator

import pytest

from app.core.session import TutorSession
from app.llm.base import BaseLLM, LLMError
from app.storage.db import Database


class FakeLLM(BaseLLM):
    """Returns prepared replies in chunks; an Exception in the list is raised instead."""

    def __init__(self, replies: list) -> None:
        self.replies = list(replies)

    def stream(self, messages: list[dict]) -> Iterator[str]:
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        for i in range(0, len(reply), 5):
            yield reply[i : i + 5]


def make_session(replies: list) -> TutorSession:
    return TutorSession(FakeLLM(replies), Database(":memory:"), "English", "A2", "Russian")


def count(session: TutorSession, table: str) -> int:
    return session.db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_start_saves_only_the_tutor_message():
    session = make_session(["Hello! How are you today?"])
    text = "".join(session.start())

    assert text == "Hello! How are you today?"
    assert session.last_reply == text
    assert count(session, "messages") == 1
    assert session.messages[-1] == {"role": "assistant", "content": text}


def test_reply_saves_both_messages_and_grows_history():
    session = make_session(["Hello!", "Nice to meet you! What do you do?"])
    "".join(session.start())
    size = len(session.messages)

    "".join(session.reply("I am a teacher."))

    assert len(session.messages) == size + 2
    assert count(session, "messages") == 3
    assert session.last_correction is None
    assert count(session, "mistakes") == 0


def test_correction_is_parsed_and_saved():
    reply = "Nice!\n\nCorrection: I'm good.\nExplanation: Нужен глагол to be."
    session = make_session(["Hello!", reply])
    "".join(session.start())

    "".join(session.reply("i goood"))

    assert session.last_correction.corrected == "I'm good."
    row = session.db.conn.execute("SELECT original, corrected FROM mistakes").fetchone()
    assert row == ("i goood", "I'm good.")


def test_llm_error_rolls_back_history_and_saves_nothing():
    session = make_session(["Hello!", LLMError("no connection")])
    "".join(session.start())
    size = len(session.messages)
    saved = count(session, "messages")

    with pytest.raises(LLMError):
        "".join(session.reply("Hi"))

    assert len(session.messages) == size
    assert count(session, "messages") == saved


def test_stopping_iteration_early_drops_the_unanswered_message():
    session = make_session(["Hello!", "A long answer that is never finished."])
    "".join(session.start())
    size = len(session.messages)

    stream = session.reply("Hi")
    next(stream)
    stream.close()

    assert len(session.messages) == size