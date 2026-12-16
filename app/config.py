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
# Silent "thinking" before each answer (Gemma 4, Qwen3): slower and not needed for a tutor.
LLM_THINK = bool(_LOCAL.get("think", False))
NUM_CTX = 8192

EXIT_COMMANDS = {"/exit", "/bye", "/quit"}

# ---- languages ----------------------------------------------------------------------
# name: the key used everywhere (database, prompts, UI)
#   native  - how the language calls itself (shown in the UI)
#   prompt  - how the language is named for the model (script matters for Chinese/Hindi)
#   code    - Whisper language code
#   bcp47   - browser speech fallback
#   piper   - Piper voice file name in models/piper/ (None: no Piper voice exists)
#   say     - macOS `say` voice (None: no built-in voice)
#   rtl     - written right to left
#   script  - writing system; used to pick the voice for each part of a sentence
LANGUAGES: dict[str, dict] = {
    "English": {
        "native": "English", "prompt": "English", "code": "en", "bcp47": "en-US",
        "piper": "en_US-lessac-medium", "say": "Samantha", "rtl": False, "script": "latin",
    },
    "Chinese": {
        "native": "中文", "prompt": "Mandarin Chinese (simplified characters)", "code": "zh", "bcp47": "zh-CN",
        "piper": "zh_CN-huayan-medium", "say": "Tingting", "rtl": False, "script": "han",
    },
    "Hindi": {
        "native": "हिन्दी", "prompt": "Hindi (Devanagari script)", "code": "hi", "bcp47": "hi-IN",
        "piper": "hi_IN-priyamvada-medium", "say": "Lekha", "rtl": False, "script": "devanagari",
    },
    "Spanish": {
        "native": "Español", "prompt": "Spanish", "code": "es", "bcp47": "es-ES",
        "piper": "es_ES-davefx-medium", "say": "Mónica", "rtl": False, "script": "latin",
    },
    "Arabic": {
        "native": "العربية", "prompt": "Arabic (Modern Standard Arabic)", "code": "ar", "bcp47": "ar-SA",
        "piper": "ar_JO-kareem-medium", "say": "Majed", "rtl": True, "script": "arabic",
    },
    "French": {
        "native": "Français", "prompt": "French", "code": "fr", "bcp47": "fr-FR",
        "piper": "fr_FR-siwis-medium", "say": "Thomas", "rtl": False, "script": "latin",
    },
    "Bengali": {
        "native": "বাংলা", "prompt": "Bengali (Bangla script)", "code": "bn", "bcp47": "bn-BD",
        "piper": "bn_BD-google-medium", "say": None, "rtl": False, "script": "bengali",
    },
    "Portuguese": {
        "native": "Português", "prompt": "Brazilian Portuguese", "code": "pt", "bcp47": "pt-BR",
        "piper": "pt_BR-faber-medium", "say": "Luciana", "rtl": False, "script": "latin",
    },
    "Russian": {
        "native": "Русский", "prompt": "Russian", "code": "ru", "bcp47": "ru-RU",
        "piper": "ru_RU-irina-medium", "say": "Milena", "rtl": False, "script": "cyrillic",
    },
    "Indonesian": {
        "native": "Bahasa Indonesia", "prompt": "Indonesian", "code": "id", "bcp47": "id-ID",
        "piper": "id_ID-news_tts-medium", "say": "Damayanti", "rtl": False, "script": "latin",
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
# Ask Whisper to write down mistakes as they were said instead of quietly fixing them.
STT_KEEP_MISTAKES = True

AUTO_LISTEN = True
SILENCE_SECONDS = 1.2
VOICE_EXIT_PHRASES = {
    "stop", "exit", "bye", "goodbye",
    "停止", "再见",
    "रुको", "अलविदा",
    "salir", "adiós", "adios",
    "توقف", "مع السلامة",
    "arrête", "au revoir",
    "থামো", "বিদায়",
    "parar", "tchau", "adeus",
    "стоп", "выход", "пока",
    "berhenti", "dadah", "sampai jumpa",
}

TTS_ENGINE = "piper"   # "piper" или "say"
SPEAK_CORRECTION = True
SPEAK_EXPLANATION = True
VOICE_SPEEDS = [0.5, 0.75, 1.0, 1.25, 1.5, 2.0]
VOICE_SPEED = float(_LOCAL.get("voice_speed", 1.0))   # 1 = normal; the web app sets it in Settings

# Said before the corrected sentence, in the explanation language.
CORRECTION_INTROS = {
    "English": "Correctly, you should say:",
    "Chinese": "正确的说法是：",
    "Hindi": "सही वाक्य है:",
    "Spanish": "Lo correcto es decir:",
    "Arabic": "الصواب أن تقول:",
    "French": "La forme correcte est :",
    "Bengali": "সঠিক বাক্যটি হলো:",
    "Portuguese": "O correto é dizer:",
    "Russian": "Правильно будет сказать:",
    "Indonesian": "Yang benar adalah:",
}

# What the tutor says to "add this to my dictionary", in the explanation language.
ADD_WORD_REPLIES = {
    "English": {"added": "Added «{w}» to your dictionary.", "exists": "«{w}» is already in your dictionary.",
                "which": "Which word should I add? Say it, for example: add «{example}» to my dictionary."},
    "Chinese": {"added": "已把「{w}」加入你的词典。", "exists": "「{w}」已经在你的词典里了。",
                "which": "要加哪个词？请说出来，例如：把「{example}」加到词典里。"},
    "Hindi": {"added": "«{w}» आपके शब्दकोश में जोड़ दिया।", "exists": "«{w}» पहले से आपके शब्दकोश में है।",
              "which": "कौन-सा शब्द जोड़ूँ? उसे बोलिए, जैसे: «{example}» शब्दकोश में जोड़ो।"},
    "Spanish": {"added": "He añadido «{w}» a tu diccionario.", "exists": "«{w}» ya está en tu diccionario.",
                "which": "¿Qué palabra añado? Dímela, por ejemplo: añade «{example}» al diccionario."},
    "Arabic": {"added": "أضفتُ «{w}» إلى قاموسك.", "exists": "«{w}» موجودة في قاموسك بالفعل.",
               "which": "أي كلمة أضيف؟ قلها، مثلًا: أضف «{example}» إلى القاموس."},
    "French": {"added": "J'ai ajouté « {w} » à votre dictionnaire.", "exists": "« {w} » est déjà dans votre dictionnaire.",
               "which": "Quel mot dois-je ajouter ? Dites-le, par exemple : ajoute « {example} » au dictionnaire."},
    "Bengali": {"added": "«{w}» আপনার অভিধানে যোগ করেছি।", "exists": "«{w}» আগে থেকেই আপনার অভিধানে আছে।",
                "which": "কোন শব্দটি যোগ করব? বলুন, যেমন: «{example}» অভিধানে যোগ করো।"},
    "Portuguese": {"added": "Adicionei «{w}» ao seu dicionário.", "exists": "«{w}» já está no seu dicionário.",
                   "which": "Qual palavra devo adicionar? Diga, por exemplo: adicione «{example}» ao dicionário."},
    "Russian": {"added": "Добавил «{w}» в словарь.", "exists": "«{w}» уже есть в словаре.",
                "which": "Какое слово добавить? Скажите его, например: добавь «{example}» в словарь."},
    "Indonesian": {"added": "«{w}» sudah saya tambahkan ke kamus Anda.", "exists": "«{w}» sudah ada di kamus Anda.",
                   "which": "Kata apa yang perlu saya tambahkan? Ucapkan, misalnya: tambahkan «{example}» ke kamus."},
}

# ---- web app ------------------------------------------------------------------------
HOST = "127.0.0.1"
PORT = int(_LOCAL.get("port", 8000))
