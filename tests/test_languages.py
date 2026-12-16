from app.config import CORRECTION_INTROS, LANGUAGE_CODES, LANGUAGES, PIPER_VOICES, find_language
from app.core.commands import is_exit_phrase
from app.core.progress import is_progress_question
from app.prompts import EXAMPLES, build_system_prompt
from app.setup_assets import pick_model, voice_url
from app.ui.console import ask_lesson_settings, language_menu

ALL = ["English", "Chinese", "Hindi", "Spanish", "Arabic", "French", "Bengali",
       "Portuguese", "Russian", "Indonesian"]


def test_ten_most_spoken_languages_are_configured():
    assert list(LANGUAGES) == ALL
    for name in ALL:
        assert LANGUAGE_CODES[name]
        assert name in EXAMPLES and len(EXAMPLES[name]) >= 2
        assert name in CORRECTION_INTROS
        assert name in PIPER_VOICES                # every one of them has a voice
    assert PIPER_VOICES["Chinese"].endswith("zh_CN-huayan-medium.onnx")


def test_every_example_correction_is_parsed():
    from app.core.parsing import parse_correction

    for name, messages in EXAMPLES.items():
        user, tutor = messages[0]["content"], messages[1]["content"]
        assert parse_correction(tutor, user) is not None, name


def test_find_language_by_number_name_native_and_code():
    assert find_language("2") == "Chinese"
    assert find_language("hindi") == "Hindi"
    assert find_language("Bahasa Indonesia") == "Indonesian"
    assert find_language("العربية") == "Arabic"
    assert find_language("বাংলা") == "Bengali"
    assert find_language("pt") == "Portuguese"
    assert find_language("Tajik") is None and find_language("99") is None


def test_prompt_names_the_script():
    assert "Hindi (Devanagari script)" in build_system_prompt("Hindi", "A2", "Russian")
    assert "Mandarin Chinese" in build_system_prompt("Chinese", "A1", "Russian")


def test_exit_phrases_in_many_languages():
    for phrase in ["Stop.", "стоп", "Au revoir!", "再见", "अलविदा", "Tchau!", "sampai jumpa", "مع السلامة", "বিদায়"]:
        assert is_exit_phrase(phrase), phrase
    assert not is_exit_phrase("I want to stop smoking")


def test_progress_questions_in_new_languages():
    assert is_progress_question("Quel est mon niveau ?")
    assert is_progress_question("我的水平怎么样？")
    assert is_progress_question("मेरा स्तर क्या है?")
    assert is_progress_question("Qual é o meu nível?")
    assert is_progress_question("Berapa level saya?")
    assert is_progress_question("আমার স্তর কেমন?")


def test_console_menu_and_questions():
    menu = language_menu()
    assert "1. English" in menu and "2. 中文 (Chinese)" in menu
    answers = iter(["xx", "3", "b1", "", ""])
    said = []
    result = ask_lesson_settings("English", "A2", "Russian", ask=lambda _q: next(answers), say=said.append)
    assert result == ("Hindi", "B1", "Russian")
    assert any("Unknown language" in s for s in said)


def test_voice_urls_and_model_choice():
    assert voice_url("fa_IR-gyro-medium", ".onnx") == (
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/fa/fa_IR/gyro/medium/fa_IR-gyro-medium.onnx"
    )
    assert voice_url("zh_CN-huayan-medium", ".onnx.json").endswith(
        "zh/zh_CN/huayan/medium/zh_CN-huayan-medium.onnx.json"
    )
    assert pick_model(16) == "qwen2.5:14b"
    assert pick_model(12) == "qwen2.5:7b"
    assert pick_model(8) == "qwen2.5:3b"
    assert pick_model(None) == "qwen2.5:7b"


def test_voice_follows_the_alphabet_of_the_sentence():
    from app.speech.streaming import script_of, voice_language

    assert script_of("¿Qué tal?") == "latin" and script_of("Привет!") == "cyrillic"
    assert script_of("سلام") == "arabic" and script_of("123 !") is None
    assert voice_language("Это значит «привет».", "Spanish", "Russian") == "Russian"
    assert voice_language("¡Hola! ¿Qué tal?", "Spanish", "Russian") == "Spanish"
    assert voice_language("Hello there", "Spanish", "English") == "Spanish"   # same alphabet
    assert voice_language("这是什么？", "Chinese", "Russian") == "Chinese"


def test_prompt_does_not_correct_another_language():
    prompt = build_system_prompt("Spanish", "A2", "Russian")
    assert "never add a Correction block for it" in prompt
