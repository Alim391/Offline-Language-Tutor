from app.core.memory import (
    build_memory_block,
    format_history,
    prepare_memory,
    summarize_pending,
)
from app.core.session import TutorSession
from app.llm.base import BaseLLM, LLMError
from app.storage.db import Database


class FakeLLM(BaseLLM):
    def __init__(self, answer="Talked about cinema. Student likes football."):
        self.answer = answer
        self.calls: list[list[dict]] = []

    def stream(self, messages):
        self.calls.append(list(messages))
        yield self.answer


class BrokenLLM(BaseLLM):
    def stream(self, messages):
        raise LLMError("Ollama is not running")
        yield  # pragma: no cover


def make_lesson(db, language="Spanish", exchanges=2, level="A2"):
    sid = db.create_session(language, level, "Russian")
    db.add_message(sid, "assistant", "¡Hola! ¿Cómo estás?")
    for i in range(exchanges):
        db.add_message(sid, "user", f"Student line {i}")
        db.add_message(sid, "assistant", f"Tutor line {i}")
    return sid


def test_old_database_gets_summary_column(tmp_path):
    import sqlite3

    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript(
        "CREATE TABLE sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, language TEXT NOT NULL, "
        "level TEXT NOT NULL, explain_language TEXT NOT NULL, started_at TEXT NOT NULL);"
        "INSERT INTO sessions (language, level, explain_language, started_at) "
        "VALUES ('Spanish', 'A2', 'Russian', '2026-11-27T10:00:00+00:00');"
    )
    conn.commit()
    conn.close()
    db = Database(str(path))  # must migrate without losing the row
    assert db.list_sessions(5)[0][2] == "Spanish"
    db.set_summary(1, "ok")
    assert db.list_sessions(5)[0][5] == "ok"


def test_empty_memory_says_nothing_recorded(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    block = build_memory_block(db, "Spanish")
    assert "nothing recorded yet" in block


def test_pending_lessons_are_summarized_once(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    real = make_lesson(db)
    short = db.create_session("Spanish", "A2", "Russian")
    db.add_message(short, "assistant", "Hola")  # only a greeting
    llm = FakeLLM()
    assert summarize_pending(db, llm, "Spanish") == 1
    assert len(llm.calls) == 1
    assert "Student line 0" in llm.calls[0][1]["content"]
    assert summarize_pending(db, llm, "Spanish") == 0  # nothing left, no second call
    assert len(llm.calls) == 1
    assert db.recent_summaries("Spanish", 3)[0][0] == real


def test_other_language_is_not_touched(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    make_lesson(db, language="English")
    llm = FakeLLM()
    assert summarize_pending(db, llm, "Spanish") == 0
    assert llm.calls == []


def test_summary_failure_is_not_fatal(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    make_lesson(db)
    messages = []
    assert summarize_pending(db, BrokenLLM(), "Spanish", messages.append) == 0
    assert any("could not update" in m for m in messages)
    assert db.pending_summaries("Spanish")  # will be retried next time


def test_memory_block_has_notes_mistakes_and_tail(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    sid = make_lesson(db)
    db.add_mistake(sid, "Yo soy ir", "Yo fui", "x")
    prepare_memory(db, FakeLLM("Talked about cinema."), "Spanish", None)
    block = build_memory_block(db, "Spanish")
    assert "Talked about cinema." in block
    assert '"Yo soy ir" -> "Yo fui"' in block
    assert "Student: Student line 1" in block
    assert "Never invent lessons" in block


def test_session_puts_memory_into_system_prompt(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    llm = FakeLLM("Hola!")
    session = TutorSession(llm, db, "Spanish", "A2", "Russian", memory="MEMORY BLOCK")
    "".join(session.start())
    assert llm.calls[0][0]["role"] == "system"
    assert llm.calls[0][0]["content"].endswith("MEMORY BLOCK")


def test_long_history_is_trimmed_but_keeps_newest(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    llm = FakeLLM("a" * 50)
    session = TutorSession(llm, db, "Spanish", "A2", "Russian", max_history_chars=300)
    for i in range(20):
        "".join(session.reply(f"message number {i}"))
    sent = llm.calls[-1]
    fixed = session._fixed
    assert sent[: fixed] == session.messages[: fixed]          # system + examples always sent
    assert sent[-1] == {"role": "user", "content": "message number 19"}
    assert sent[fixed]["role"] == "user"                        # never starts with the tutor
    assert len(sent) < len(session.messages)                    # old messages were left out
    assert len(session.messages) == fixed + 40                  # but nothing was deleted


def test_format_history(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    assert format_history(db) == "No lessons saved yet."
    make_lesson(db)
    text = format_history(db)
    assert "Spanish A2" in text and "5 messages" in text