from app.core.session import COMPRESS_AT, TutorSession
from app.llm.base import BaseLLM
from app.storage.db import Database


class EchoLLM(BaseLLM):
    def __init__(self):
        self.calls = []

    def stream(self, messages):
        self.calls.append(messages)
        if "Summarize this part" in messages[0]["content"]:
            yield "They talked about football and the park."
        else:
            yield "Nice! " + "x" * 120


class InlineEvaluator:
    """Runs background tasks at once (the real one uses a thread)."""
    def submit(self, job, backfill=False): pass
    def submit_task(self, task): task(None)
    def hold(self): pass
    def release(self): pass
    def drain(self, timeout): return True


def make(chars=1000):
    db = Database(":memory:")
    return TutorSession(EchoLLM(), db, "English", "A2", "Russian", max_history_chars=chars,
                        evaluator=InlineEvaluator())


def test_usage_grows_and_old_part_is_summarized():
    s = make()
    usage = []
    for i in range(8):
        "".join(s.reply(f"message {i} " + "y" * 30))
        usage.append(s.context_usage())
    assert usage[0] < usage[1]
    assert any(u >= COMPRESS_AT for u in usage)
    "".join(s.reply("one more"))
    assert "EARLIER IN THIS LESSON" in s.messages[0]["content"]
    assert "football" in s.messages[0]["content"]
    assert s.context_usage() < COMPRESS_AT + 0.2
    # the database keeps the whole conversation
    assert s.db.conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 18


def test_fresh_start_and_forget():
    s = make(10_000)
    "".join(s.reply("I like football"))
    student, tutor = s.last_ids["student"], s.last_ids["tutor"]
    assert s.forget_message(tutor)
    assert all(m["content"] != s.last_reply for m in s.messages)
    assert s.db.conn.execute("SELECT COUNT(*) FROM messages WHERE id = ?", (tutor,)).fetchone()[0] == 0
    s.fresh_start()
    assert len(s.messages) == s._fixed and s.context_usage() == 0
    "".join(s.reply("Hello again"))
    assert s.llm.calls[-1][-1] == {"role": "user", "content": "Hello again"}
