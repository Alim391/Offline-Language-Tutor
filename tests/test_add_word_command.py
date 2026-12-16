import pytest

from app.core.commands import parse_add_word
from app.core.session import TutorSession
from app.llm.base import BaseLLM
from app.storage.db import Database

COMMANDS = [
    # (phrase, word or None)
    ("Добавь bench в словарь", "bench"), ("добавь это в словарь", None), ("Запиши это слово в мой словарик, пожалуйста", None),
    ("сохрани в словарь", None), ("в словарь!", None), ("Добавь «скамейка» в словарь", "скамейка"),
    ("Add this to my dictionary", None), ("please add 'bench' to my vocabulary", "bench"), ("save the word bench to my dictionary", "bench"),
    ("put it in my word list", None), ("to the dictionary", None),
    ("Añade esta palabra al diccionario", None), ("agrega playa al diccionario por favor", "playa"), ("guarda esto en mi vocabulario", None),
    ("Ajoute ce mot au dictionnaire", None), ("ajoute plage à mon vocabulaire", "plage"), ("Ajoute l'expression au dictionnaire", None),
    ("Adicione essa palavra ao dicionário", None), ("salva praia no meu vocabulário", "praia"),
    ("tambahkan kata ini ke kamus", None), ("simpan pantai ke kamus saya", "pantai"),
    ("把这个词加到词典里", None), ("请把海滩加入生词本", "海滩"), ("保存到词典", None),
    ("इसे शब्दकोश में जोड़ो", None), ("मेरे शब्दकोश में समुद्र जोड़ो", "समुद्र"), ("यह शब्द मेरी डिक्शनरी में डाल दो", None),
    ("এটা অভিধানে যোগ করো", None), ("সমুদ্র অভিধানে যোগ করো", "সমুদ্র"),
    ("أضف هذه الكلمة إلى القاموس", None), ("أضف شاطئ إلى قاموسي", "شاطئ"), ("احفظ هذا في القاموس", None),
]
NOT_COMMANDS = ["I bought a new dictionary yesterday", "My dictionary is red and big", "I want to go to the park",
                "Мой словарь лежит на столе дома", "Yo uso el diccionario en la escuela todos los días"]


@pytest.mark.parametrize("phrase,word", COMMANDS)
def test_command_in_ten_languages(phrase, word):
    assert parse_add_word(phrase) == (True, word)


@pytest.mark.parametrize("phrase", NOT_COMMANDS)
def test_ordinary_sentences_are_not_commands(phrase):
    assert parse_add_word(phrase)[0] is False


class LLM(BaseLLM):
    def __init__(self, replies):
        self.replies, self.calls = list(replies), []

    def stream(self, messages):
        self.calls.append(messages)
        yield self.replies.pop(0)


def test_add_this_takes_the_word_we_just_talked_about(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    llm = LLM(["«Bench» — это скамейка. Try to use it!\n\nNew word: bench — скамейка"])
    s = TutorSession(llm, db, "English", "A2", "Russian")
    "".join(s.reply("Что значит bench?"))
    calls = len(llm.calls)
    reply = "".join(s.reply("Добавь это в словарь"))
    assert reply == "«bench» уже есть в словаре."               # the New word line had added it already
    assert len(llm.calls) == calls                              # the model was not asked
    db.delete_word(db.find_word("English", "bench")[0])
    reply = "".join(s.reply("добавь это в словарь"))
    assert reply == "Добавил «bench» в словарь." and s.last_words["added"] == ["bench"]
    assert db.list_words("English")[0]["translation"] == "скамейка"
    assert s.last_was_command and s.last_correction is None
    assert db.conn.execute("SELECT COUNT(*) FROM mistakes").fetchone()[0] == 0


def test_named_word_and_unknown_word(tmp_path):
    db = Database(str(tmp_path / "t.db"))
    s = TutorSession(LLM([]), db, "Spanish", "A1", "English")
    assert "".join(s.reply("add playa to my dictionary")) == "Added «playa» to your dictionary."
    assert "Which word should I add?" in "".join(s.reply("add this to my dictionary"))
    assert [w["word"] for w in db.list_words("Spanish")] == ["playa"]
    # the question word is remembered for "add this" even without a New word line
    s2 = TutorSession(LLM(["Es una mesa."]), db, "Spanish", "A1", "Russian")
    "".join(s2.reply("Что значит mesa?"))
    assert s2.word_in_focus == ("mesa", "")
