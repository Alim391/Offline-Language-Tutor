import threading
import time
from unittest.mock import patch

from app.core.evaluator import Evaluator, Job, parse_level
from app.core.parsing import Correction
from app.core.progress import (
    MIN_ANSWERS,
    build_report,
    compute_progress,
    is_progress_question,
    level_label,
    progress_note,
)
from app.core.session import TutorSession
from app.llm.base import BaseLLM
from app.storage.db import Database


class ScriptedLLM(BaseLLM):
    """Rates messages by the word RATE_B2 / RATE_A1 inside them; chats normally otherwise."""

    def __init__(self, chat_answer="Hola!"):
        self.calls = []
        self.chat_answer = chat_answer
        self.lock = threading.Lock()

    def stream(self, messages):
        with self.lock:
            self.calls.append(messages)
        if "examiner" in messages[0]["content"]:
            text = messages[-1]["content"]
            if "RATE_B2" in text:
                yield "B2."
            elif "RATE_NONE" in text:
                yield "NONE"
            elif "RATE_JUNK" in text:
                yield "I think it is good"
            else:
                yield "A1"
        else:
            yield self.chat_answer


def student_answer(db, sid, text, rating_hint="", mistake=False):
    mid = db.add_message(sid, "user", text + rating_hint)
    return mid


def test_parse_level():
    assert parse_level("B2.") == ("B2", 4)
    assert parse_level("  c1 ") == ("C1", 5)
    assert parse_level("NONE") == (None, None)
    assert parse_level("it is fine") == (None, None)


def test_level_label_and_questions():
    assert level_label(3.4) == "B1" and level_label(0.2) == "A1" and level_label(9) == "C2"
    assert is_progress_question("Какой у меня уровень?")
    assert is_progress_question("What is my level now?")
    assert is_progress_question("¿Cuál es mi nivel?")
    assert not is_progress_question("Yo voy al mercado")


def rows(levels, mistakes=None, session=1):
    mistakes = mistakes or [False] * len(levels)
    return [(session, "2026-12-01", lv, m) for lv, m in zip(levels, mistakes)]


def test_progress_needs_enough_answers():
    assert compute_progress(rows([2] * (MIN_ANSWERS - 1))) is None


def test_progress_improvement_and_mistake_rate():
    data = rows([2, 2, 2, 3, 3, 3, 4, 4, 4], [True, True, True, True, False, False, False, False, False])
    p = compute_progress(data)
    assert p.window == 4
    assert round(p.baseline, 2) == 2.25 and round(p.current, 2) == 3.75
    assert p.change > 1.4
    assert p.mistakes_before == 1.0 and p.mistakes_now == 0.0


def test_report_and_note_use_numbers_from_the_database(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    sid = db.create_session("Spanish", "A2", "Russian")
    for level in [1, 1, 2, 2, 3, 3, 4, 4]:
        mid = db.add_message(sid, "user", f"text {level}")
        db.add_assessment(mid, sid, "X", level, level < 3)
    report = build_report(db, "Spanish", "A2")
    assert "Estimated level now" in report and "trend: up" in report
    assert "A2 (for reference only)" in report
    note = progress_note(db, "Spanish", "A2", "Russian")
    assert "Answer in Russian" in note and "Do not invent numbers" in note
    assert "Not enough rated" in build_report(db, "English")


def test_evaluator_rates_in_background_and_marks_unratable(tmp_path):
    path = str(tmp_path / "t.db")
    db = Database(path)
    sid = db.create_session("Spanish", "A2", "Russian")
    ev = Evaluator(ScriptedLLM(), path)
    ids = [db.add_message(sid, "user", t) for t in ["RATE_B2 a", "plain", "RATE_NONE", "RATE_JUNK"]]
    for mid, text in zip(ids, ["RATE_B2 a", "plain", "RATE_NONE", "RATE_JUNK"]):
        ev.submit(Job(mid, sid, "Spanish", text, "", mid == ids[0]))
    assert ev.drain(10)
    got = db.rated_answers("Spanish")
    assert [r[2] for r in got] == [4, 1]            # B2 and A1; NONE and junk are not counted
    assert got[0][3] is True
    assert db.unrated_student_messages("Spanish", 10) == []   # all four are marked as processed


def test_evaluator_prompt_never_contains_the_chosen_level(tmp_path):
    path = str(tmp_path / "t.db")
    db = Database(path)
    sid = db.create_session("Spanish", "C1", "Russian")
    mid = db.add_message(sid, "user", "hola")
    llm = ScriptedLLM()
    ev = Evaluator(llm, path)
    ev.submit(Job(mid, sid, "Spanish", "hola", "¿Cómo estás?", False))
    ev.drain(10)
    system, user = llm.calls[0][0]["content"], llm.calls[0][1]["content"]
    assert "chose" not in system.lower() and "chosen" not in user.lower()
    assert "¿Cómo estás?" in user and "hola" in user


def test_hold_pauses_the_worker(tmp_path):
    path = str(tmp_path / "t.db")
    db = Database(path)
    sid = db.create_session("Spanish", "A2", "Russian")
    mid = db.add_message(sid, "user", "hola")
    ev = Evaluator(ScriptedLLM(), path)
    ev.hold()
    ev.submit(Job(mid, sid, "Spanish", "hola", "", False))
    time.sleep(0.3)
    assert ev.pending == 1 and db.rated_answers("Spanish") == []
    ev.release()
    assert ev.drain(10) and len(db.rated_answers("Spanish")) == 1


def test_backfill_picks_up_old_answers_with_mistake_flag(tmp_path):
    path = str(tmp_path / "t.db")
    db = Database(path)
    sid = db.create_session("Spanish", "A2", "Russian")
    db.add_message(sid, "assistant", "¿Qué hiciste?")
    db.add_message(sid, "user", "Yo soy ir")
    db.add_mistake(sid, "Yo soy ir", "Yo fui", "x")
    db.add_message(sid, "user", "Fui al cine")
    other = db.create_session("English", "A2", "Russian")
    db.add_message(other, "user", "I went")
    ev = Evaluator(ScriptedLLM(), path)
    assert ev.backfill(db, "Spanish") == 2
    ev.drain(10)
    got = db.rated_answers("Spanish")
    assert [r[3] for r in got] == [True, False]
    assert db.rated_answers("English") == []


def test_session_rates_answers_silently_and_answers_progress_questions(tmp_path):
    path = str(tmp_path / "t.db")
    db = Database(path)
    llm = ScriptedLLM("Qué bien!")
    ev = Evaluator(llm, path)
    session = TutorSession(llm, db, "Spanish", "A2", "Russian", evaluator=ev)
    "".join(session.start())
    shown = ["".join(session.reply(f"frase RATE_B2 {i}")) for i in range(7)]
    assert all(s == "Qué bien!" for s in shown)           # nothing about ratings is ever said
    assert all("RATE" not in c["content"] or c["role"] == "user" for c in session.messages)
    ev.drain(10)
    assert len(db.rated_answers("Spanish")) == 7
    # a progress question: the chat model gets a one-off system note with the numbers
    "".join(session.reply("Какой у меня уровень?"))
    sent = llm.calls[-1]
    assert sent[-2]["role"] == "system" and "PROGRESS DATA" in sent[-2]["content"]
    assert "B2" in sent[-2]["content"]
    assert sent[-1] == {"role": "user", "content": "Какой у меня уровень?"}
    assert all("PROGRESS DATA" not in m["content"] for m in session.messages)  # not kept in history
    # ordinary messages get no note
    "".join(session.reply("Hola de nuevo"))
    assert all(m["role"] != "system" or "PROGRESS" not in m["content"] for m in llm.calls[-1])


def test_session_marks_corrected_answers():
    import tempfile, pathlib

    path = str(pathlib.Path(tempfile.mkdtemp()) / "t.db")
    db = Database(path)
    llm = ScriptedLLM("Correction: Fui.\nExplanation: x.\n\nBien!")
    ev = Evaluator(llm, path)
    session = TutorSession(llm, db, "Spanish", "A2", "Russian", evaluator=ev)
    with patch("app.core.session.parse_correction", lambda reply, orig: Correction("Fui.", "x.")):
        "".join(session.reply("Yo soy ir"))
    ev.drain(10)
    assert db.rated_answers("Spanish")[0][3] is True