"""All settings of the tutor.

Machine-specific values (which LLM fits this computer, the port) are written by the
installer into settings.local.json in the project root and override the defaults here.
"""
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOCAL_SETTINGS_PATH = PROJECT_ROOT / "settings.local.json"


def _load_local() -> dict:
    try:
        return json.loads(LOCAL_SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_LOCAL = _load_local()

MODEL = _LOCAL.get("model", "qwen2.5:14b")
TEMPERATURE = 0.2
NUM_CTX = 8192

EXIT_COMMANDS = {"/exit", "/bye", "/quit"}

# ---- languages ----------------------------------------------------------------------
# name: the key used everywhere (database, prompts, UI)
#   native  - how the language calls itself (shown in the UI)
#   prompt  - how the language is named for the model (script matters for Tajik/Uzbek)
#   code    - Whisper language code
#   bcp47   - browser speech fallback
#   piper   - Piper voice file name in models/piper/ (None: no Piper voice exists)
#   say     - macOS `say` voice (None: no built-in voice)
#   rtl     - written right to left
LANGUAGES: dict[str, dict] = {
    "English": {
        "native": "English", "prompt": "English", "code": "en", "bcp47": "en-US",
        "piper": "en_US-lessac-medium", "say": "Samantha", "rtl": False,
    },
    "Russian": {
        "native": "Русский", "prompt": "Russian", "code": "ru", "bcp47": "ru-RU",
        "piper": "ru_RU-irina-medium", "say": "Milena", "rtl": False,
    },
    "Spanish": {
        "native": "Español", "prompt": "Spanish", "code": "es", "bcp47": "es-ES",
        "piper": "es_ES-davefx-medium", "say": "Mónica", "rtl": False,
    },
    "French": {
        "native": "Français", "prompt": "French", "code": "fr", "bcp47": "fr-FR",
        "piper": "fr_FR-siwis-medium", "say": "Thomas", "rtl": False,
    },
    "Persian": {
        "native": "فارسی", "prompt": "Persian (Farsi, Arabic script)", "code": "fa", "bcp47": "fa-IR",
        "piper": "fa_IR-gyro-medium", "say": None, "rtl": True,
    },
    "Tajik": {
        "native": "Тоҷикӣ", "prompt": "Tajik (Cyrillic script)", "code": "tg", "bcp47": "tg-TJ",
        "piper": None, "say": None, "rtl": False,
    },
    "Arabic": {
        "native": "العربية", "prompt": "Arabic (Modern Standard Arabic)", "code": "ar", "bcp47": "ar-SA",
        "piper": "ar_JO-kareem-medium", "say": "Majed", "rtl": True,
    },
    "Uzbek": {
        "native": "Oʻzbekcha", "prompt": "Uzbek (Latin script)", "code": "uz", "bcp47": "uz-UZ",
        "piper": "uz_UZ-cv30fd02-medium", "say": None, "rtl": False,
    },
}

LEVELS = ["A1", "A2", "B1", "B2", "C1", "C2"]

DEFAULT_LANGUAGE = "English"
DEFAULT_LEVEL = "A2"
DEFAULT_EXPLAIN_LANGUAGE = "Russian"
DB_PATH = str(PROJECT_ROOT / "data" / "tutor.db")

# Derived tables used by the rest of the code.
LANGUAGE_CODES = {name: info["code"] for name, info in LANGUAGES.items()}
VOICES = {name: info["say"] for name, info in LANGUAGES.items() if info["say"]}
PIPER_VOICES = {
    name: f"models/piper/{info['piper']}.onnx" for name, info in LANGUAGES.items() if info["piper"]
}


def find_language(text: str) -> str | None:
    """'spanish', 'Español', 'es' or '3' (position in the list) -> 'Spanish'."""
    value = text.strip().casefold()
    if not value:
        return None
    names = list(LANGUAGES)
    if value.isdigit() and 1 <= int(value) <= len(names):
        return names[int(value) - 1]
    for name, info in LANGUAGES.items():
        if value in (name.casefold(), info["native"].casefold(), info["code"]):
            return name
    return None


def language_prompt_name(name: str) -> str:
    return LANGUAGES.get(name, {}).get("prompt", name)


# ---- speech -------------------------------------------------------------------------
SPEAK_REPLIES = True
WHISPER_MODEL = _LOCAL.get("whisper_model", "small")
CONFIRM_TRANSCRIPT = True

AUTO_LISTEN = True
SILENCE_SECONDS = 1.2
VOICE_EXIT_PHRASES = {
    "stop", "exit", "bye", "goodbye",
    "стоп", "выход", "пока",
    "salir", "adiós", "adios",
    "arrête", "au revoir",
    "خداحافظ",
    "хайр",
    "توقف", "مع السلامة",
    "xayr", "toʻxta", "to'xta",
}

TTS_ENGINE = "piper"   # "piper" или "say"
SPEAK_CORRECTION = True
SPEAK_EXPLANATION = True

# Said before the corrected sentence, in the explanation language.
CORRECTION_INTROS = {
    "Russian": "Правильно будет сказать:",
    "English": "Correctly, you should say:",
    "Spanish": "Lo correcto es decir:",
    "French": "La forme correcte est :",
    "Persian": "درستش این است:",
    "Tajik": "Дурусташ чунин аст:",
    "Arabic": "الصواب أن تقول:",
    "Uzbek": "Toʻgʻrisi bunday:",
}

# ---- web app ------------------------------------------------------------------------
HOST = "127.0.0.1"
PORT = int(_LOCAL.get("port", 8000))
