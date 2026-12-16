from datetime import datetime, timedelta, timezone

from app.core import vocabulary as v
from app.core.parsing import Correction, parse_correction, spoken_text
from app.core.session import TutorSession
from app.llm.base import BaseLLM
from app.storage.db import Database


def test_words_from_a_correction():
    assert v.correction_words("Yesterday I go to the park", "Yesterday I went to the park.", "English") == [("went", "go")]
    assert v.correction_words("I like play football", "I like to play football", "English") == [("to play", "")]
    assert v.correction_words("मेरी भाई डॉक्टर है।", "मेरा भाई डॉक्टर है।", "Hindi") == [("मेरा", "मेरी")]
    # Chinese has no spaces: characters are compared
    assert v.correction_words("我吃饭在家。", "我在家吃饭。", "Chinese")
    # a whole rewrite is not one word to learn
    assert v.correction_words("I very like it", "Honestly, I really love this one a lot", "English") == []


def test_new_word_line():
    assert v.parse_new_word("Great!\n\nNew word: hospital — больница") == ("hospital", "больница")
    assert v.parse_new_word("**New word:** la playa - пляж") == ("la playa", "пляж")
    assert v.parse_new_word("No words here") is None
    reply = "Correction: I went.\nExplanation: Нужно «went».\n\nNice!\n\nNew word: park — парк"
    assert parse_correction(reply, "I go").explanation == "Нужно «went»."
    assert "New word" not in spoken_text(reply)


def test_reviews_move_a_word_to_learned(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    v.add_word(db, "English", "went", "пошёл", source="manual")
    assert [w["word"] for w in v.due_words(db, "English")] == ["went"]
    for n in range(v.LEARNED_AFTER):
        assert v.record_use(db, "English", "Yesterday I went home", []) == ["went"]
        db.update_word(db.find_word("English", "went")[0],
                       due_at=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    word = db.list_words("English")[0]
    assert word["successes"] == v.LEARNED_AFTER and v.status(word["successes"]) == "learned"
    assert v.counts(db, "English")["learned"] == 1
    # "wented" is not the word "went"
    assert v.record_use(db, "English", "I wented", []) == []


def test_correct_use_pushes_the_next_review_into_the_future(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    v.add_word(db, "Spanish", "fui", source="manual")
    v.record_use(db, "Spanish", "Ayer fui al cine", [])
    due = datetime.fromisoformat(db.list_words("Spanish")[0]["due_at"])
    assert due > datetime.now(timezone.utc) + timedelta(hours=20)
    assert v.due_words(db, "Spanish") == []


def test_words_block_goes_into_the_prompt(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    assert v.words_block(db, "English") == ""
    v.add_word(db, "English", "went", "пошёл", note="go", source="correction")
    block = v.words_block(db, "English")
    assert "WORDS TO REVIEW" in block and "- went (пошёл, the student said «go» instead)" in block


def test_missing_translations_are_filled_in(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    v.add_word(db, "English", "home", source="correction")
    v.add_word(db, "English", "me", "меня", source="tutor")
    llm = ScriptedLLM(["«Дом»."])
    assert v.translate_missing(db, llm, "English", "Russian") == 1
    words = {w["word"]: w["translation"] for w in db.list_words("English")}
    assert words == {"home": "Дом", "me": "меня"}
    assert "into Russian" in llm.calls[0][0]["content"]


class ScriptedLLM(BaseLLM):
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def stream(self, messages):
        self.calls.append(messages)
        yield self.replies.pop(0)


def test_session_fills_the_dictionary_and_uses_it_next_time(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    llm = ScriptedLLM([
        "Correction: Yesterday I went to the park.\nExplanation: Нужно «went».\n\nNice!",
        "Great!\n\nNew word: bench — скамейка",
        "Good!",
    ])
    session = TutorSession(llm, db, "English", "A2", "Russian")
    "".join(session.reply("Yesterday I go to the park"))
    assert session.last_words["added"] == ["went"]
    "".join(session.reply("I sat on a chair"))
    assert session.last_words["added"] == ["bench"]
    "".join(session.reply("Then I went home"))
    assert session.last_words["reviewed"] == ["went"]

    from app.core.memory import lesson_memory
    memory = lesson_memory(db, "English")
    assert "bench (скамейка)" in memory           # due: comes back in the next lesson
    assert "went" not in memory.split("WORDS TO REVIEW")[1]   # just reviewed: not due yet


def test_a_question_in_the_explanation_language_is_not_corrected(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    llm = ScriptedLLM([
        "Correction: What does home mean?\nExplanation: x.\n\n«Home» — это дом.\n\nNew word: home — дом",
        "Correction: I go home.\nExplanation: y.\n\nGood!",
    ])
    session = TutorSession(llm, db, "English", "A2", "Russian")
    assert session.is_question("Что значит home?") and not session.is_question("What is home?")
    assert session.is_question("what is home", spoken_code="ru")
    "".join(session.reply("Что значит home?"))
    assert session.last_was_question and session.last_correction is None
    assert "NOTE: the student's next message is written in Russian" in llm.calls[0][-2]["content"]
    assert db.conn.execute("SELECT COUNT(*) FROM mistakes").fetchone()[0] == 0
    word = db.list_words("English")[0]
    assert (word["word"], word["translation"]) == ("home", "дом")
    # a phrase in English is still corrected
    "".join(session.reply("I goes home"))
    assert session.last_correction is not None
