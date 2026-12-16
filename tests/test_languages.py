from app.config import CORRECTION_INTROS, LANGUAGE_CODES, LANGUAGES, PIPER_VOICES, find_language
from app.core.commands import is_exit_phrase
from app.core.progress import is_progress_question
from app.prompts import EXAMPLES, build_system_prompt
from app.setup_assets import pick_model, voice_url
from app.ui.console import ask_lesson_settings, language_menu

ALL = ["English", "Russian", "Spanish", "French", "Persian", "Tajik", "Arabic", "Uzbek"]


def test_all_eight_languages_are_configured():
    assert list(LANGUAGES) == ALL
    for name in ALL:
        assert LANGUAGE_CODES[name]
        assert name in EXAMPLES and len(EXAMPLES[name]) >= 2
        assert name in CORRECTION_INTROS
    assert "Tajik" not in PIPER_VOICES          # no Piper voice exists for Tajik
    assert PIPER_VOICES["Uzbek"].endswith("uz_UZ-cv30fd02-medium.onnx")


def test_every_example_correction_is_parsed():
    from app.core.parsing import parse_correction

    for name, messages in EXAMPLES.items():
        user, tutor = messages[0]["content"], messages[1]["content"]
        assert parse_correction(tutor, user) is not None, name


def test_find_language_by_number_name_native_and_code():
    assert find_language("5") == "Persian"
    assert find_language("tajik") == "Tajik"
    assert find_language("Oʻzbekcha") == "Uzbek"
    assert find_language("العربية") == "Arabic"
    assert find_language("fr") == "French"
    assert find_language("Klingon") is None and find_language("99") is None


def test_prompt_names_the_script():
    prompt = build_system_prompt("Tajik", "A2", "Russian")
    assert "Tajik (Cyrillic script)" in prompt
    assert "Uzbek (Latin script)" in build_system_prompt("Uzbek", "A1", "Russian")


def test_exit_phrases_in_many_languages():
    for phrase in ["Stop.", "стоп", "Au revoir!", "خداحافظ", "Хайр", "To'xta", "toʻxta", "مع السلامة"]:
        assert is_exit_phrase(phrase), phrase
    assert not is_exit_phrase("I want to stop smoking")


def test_progress_questions_in_new_languages():
    assert is_progress_question("Quel est mon niveau ?")
    assert is_progress_question("سطح من چیست؟")
    assert is_progress_question("Сатҳи ман чӣ хел аст?")
    assert is_progress_question("ما هو مستواي؟")
    assert is_progress_question("Mening darajam qanday?")


def test_console_menu_and_questions():
    menu = language_menu()
    assert "1. English" in menu and "5. فارسی (Persian)" in menu
    answers = iter(["xx", "6", "b1", "", ""])
    said = []
    result = ask_lesson_settings("English", "A2", "Russian", ask=lambda _q: next(answers), say=said.append)
    assert result == ("Tajik", "B1", "Russian")
    assert any("Unknown language" in s for s in said)


def test_voice_urls_and_model_choice():
    assert voice_url("fa_IR-gyro-medium", ".onnx") == (
        "https://huggingface.co/rhasspy/piper-voices/resolve/main/fa/fa_IR/gyro/medium/fa_IR-gyro-medium.onnx"
    )
    assert voice_url("uz_UZ-cv30fd02-medium", ".onnx.json").endswith(
        "uz/uz_UZ/cv30fd02/medium/uz_UZ-cv30fd02-medium.onnx.json"
    )
    assert pick_model(16) == "qwen2.5:14b"
    assert pick_model(12) == "qwen2.5:7b"
    assert pick_model(8) == "qwen2.5:3b"
    assert pick_model(None) == "qwen2.5:7b"
