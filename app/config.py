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
VOICE_EXIT_PHRASES = {"stop", "exit", "bye", "goodbye", "salir", "adiós", "adios", "стоп", "выход", "пока"}