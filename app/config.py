MODEL = "qwen2.5:14b"
TEMPERATURE = 0.2

EXIT_COMMANDS = {"/exit", "/bye", "/quit"}

DEFAULT_LANGUAGE = "English"
DEFAULT_LEVEL = "A2"
DEFAULT_EXPLAIN_LANGUAGE = "Russian"
DB_PATH = "data/tutor.db"

SPEAK_REPLIES = True
VOICES = {
    "English": "Samantha",
    "Spanish": "Mónica",
    "Russian": "Milena",
}

WHISPER_MODEL = "small"
LANGUAGE_CODES = {"English": "en", "Spanish": "es", "Russian": "ru"}
CONFIRM_TRANSCRIPT = True

AUTO_LISTEN = True
SILENCE_SECONDS = 1.2
VOICE_EXIT_PHRASES = {"exit", "bye", "goodbye", "salir", "adiós", "adios", "стоп", "выход", "пока"}

TTS_ENGINE = "piper"   # "piper" или "say"
PIPER_VOICES = {
    "English": "models/piper/en_US-lessac-medium.onnx",
    "Spanish": "models/piper/es_ES-davefx-medium.onnx",
    "Russian": "models/piper/ru_RU-irina-medium.onnx",
}
SPEAK_CORRECTION = True
SPEAK_EXPLANATION = True

CORRECTION_INTROS = {
    "Russian": "Правильно будет сказать:",
    "English": "Correctly, you should say:",
    "Spanish": "Lo correcto es decir:",
}

NUM_CTX = 8192