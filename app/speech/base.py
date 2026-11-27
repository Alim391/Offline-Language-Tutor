from abc import ABC, abstractmethod


class TTSError(Exception):
    """The voice could not speak (missing voice, unsupported system, ...)."""


class BaseTTS(ABC):
    """Common interface for any text-to-speech engine: macOS `say`, Piper, ..."""

    @abstractmethod
    def speak(self, text: str, language: str) -> None:
        """Say the text aloud in the voice for `language`; return when finished."""