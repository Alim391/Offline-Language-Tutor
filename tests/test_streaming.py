from app.speech.base import BaseTTS, TTSError
from app.speech.streaming import SentenceSplitter, speak_stream


def split_all(text, step=3):
    s = SentenceSplitter()
    out = []
    for i in range(0, len(text), step):
        out += s.feed(text[i:i + step])
    out += s.flush()
    return out


REPLY = (
    "¡Qué bien! ¿Qué compraste en el mercado?\n\n"
    "Correction: Ayer fui al mercado.\n"
    "Explanation: «Ayer» — прошедшее время. Нужно «fui».\n\n"
    "¿Y después qué hiciste?"
)


def test_parts_and_sentences():
    assert split_all(REPLY) == [
        ("talk", "¡Qué bien!"),
        ("talk", "¿Qué compraste en el mercado?"),
        ("correction", "Ayer fui al mercado."),
        ("explanation", "«Ayer» — прошедшее время."),
        ("explanation", "Нужно «fui»."),
        ("talk", "¿Y después qué hiciste?"),
    ]


def test_same_result_for_any_chunk_size():
    assert split_all(REPLY, 1) == split_all(REPLY, 7) == split_all(REPLY, 1000)


def test_bold_labels_and_markup():
    out = split_all("Nice!\n\n**Correction:** I am 25.\n**Explanation:** Нужно *am*.")
    assert out == [
        ("talk", "Nice!"),
        ("correction", "I am 25."),
        ("explanation", "Нужно am."),
    ]


def test_no_correction():
    assert split_all("Great sentence! Do you drink it with sugar?") == [
        ("talk", "Great sentence!"),
        ("talk", "Do you drink it with sugar?"),
    ]


class FakeTTS(BaseTTS):
    def __init__(self, fail=False):
        self.spoken = []
        self.fail = fail

    def speak(self, text, language):
        if self.fail:
            raise TTSError("boom")
        self.spoken.append((language, text))


def test_speak_stream_picks_voice_language(capsys):
    tts = FakeTTS()
    chunks = [REPLY[i:i + 5] for i in range(0, len(REPLY), 5)]
    assert speak_stream(chunks, tts, "Spanish", "russian") is tts
    assert tts.spoken[0] == ("Spanish", "¡Qué bien!")
    assert ("Spanish", "Ayer fui al mercado.") in tts.spoken
    assert ("Russian", "Нужно") in tts.spoken and ("Spanish", "fui.") in tts.spoken
    assert tts.spoken[-1] == ("Spanish", "¿Y después qué hiciste?")
    assert "Correction:" in capsys.readouterr().out


def test_switches_can_turn_parts_off():
    tts = FakeTTS()
    speak_stream([REPLY], tts, "Spanish", "Russian", speak_correction=False, speak_explanation=False)
    assert [t for _, t in tts.spoken] == [
        "¡Qué bien!", "¿Qué compraste en el mercado?", "¿Y después qué hiciste?"
    ]


def test_voice_error_disables_tts(capsys):
    assert speak_stream(["Hello! Hi."], FakeTTS(fail=True), "English", "Russian") is None
    assert "voice disabled" in capsys.readouterr().out


def test_no_tts_just_prints(capsys):
    assert speak_stream(["Hello!"], None, "English", "Russian") is None
    assert "Hello!" in capsys.readouterr().out


CORRECTION_FIRST = (
    "Correction: Ayer fui al mercado.\n"
    "Explanation: «Ayer» — прошедшее время. Нужно «fui».\n\n"
    "¡Qué bien! ¿Qué compraste?"
)
INTROS = {"Russian": "Правильно будет сказать:"}


def test_correction_first_then_question_with_intro():
    tts = FakeTTS()
    chunks = [CORRECTION_FIRST[i:i + 4] for i in range(0, len(CORRECTION_FIRST), 4)]
    speak_stream(chunks, tts, "Spanish", "Russian", correction_intros=INTROS)
    assert tts.spoken == [
        ("Russian", "Правильно будет сказать:"),
        ("Spanish", "Ayer fui al mercado."),
        ("Spanish", "Ayer"),                      # the quoted word in its own voice
        ("Russian", "— прошедшее время."),
        ("Russian", "Нужно"),
        ("Spanish", "fui."),
        ("Spanish", "¡Qué bien!"),
        ("Spanish", "¿Qué compraste?"),
    ]


def test_intro_only_once_per_block_and_not_without_correction():
    tts = FakeTTS()
    speak_stream(["Correction: One. Two.\nExplanation: Три."], tts, "English", "Russian",
                 correction_intros=INTROS)
    assert [t for _, t in tts.spoken].count("Правильно будет сказать:") == 1
    tts2 = FakeTTS()
    speak_stream(["Nice! Where do you live?"], tts2, "English", "Russian", correction_intros=INTROS)
    assert all(t != "Правильно будет сказать:" for _, t in tts2.spoken)


def test_unknown_explain_language_has_no_intro():
    tts = FakeTTS()
    speak_stream(["Correction: Hola.\nExplanation: x."], tts, "Spanish", "French", correction_intros=INTROS)
    assert tts.spoken[0] == ("Spanish", "Hola.")

def test_new_word_line_is_shown_but_not_spoken(capsys):
    tts = FakeTTS()
    speak_stream(["Nice!\n\nNew word: hospital — больница"], tts, "English", "Russian")
    assert tts.spoken == [("English", "Nice!")]
    assert "New word: hospital" in capsys.readouterr().out


def test_explanation_is_one_utterance_for_a_mixed_engine():
    class MixedTTS(FakeTTS):
        def speak_mixed(self, pieces):
            self.spoken.append(("mixed", tuple(pieces)))

    tts = MixedTTS()
    speak_stream(["Correction: I went.\nExplanation: Нужно «went», а не «go»."], tts, "English", "Russian")
    assert ("mixed", (("Нужно", "Russian"), ("went", "English"), (", а не", "Russian"), ("go.", "English"))) in tts.spoken
