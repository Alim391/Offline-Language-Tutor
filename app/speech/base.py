from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import numpy as np


class TTSError(Exception):
    """The voice could not speak (missing voice, unsupported system, ...)."""


class BaseTTS(ABC):
    """Common interface for any text-to-speech engine: macOS `say`, Piper, ..."""

    @abstractmethod
    def speak(self, text: str, language: str) -> None:
        """Say the text aloud in the voice for `language`; return when finished."""

    def can_speak(self, language: str) -> bool:
        """False if there is no voice at all for this language (text is shown only)."""
        return True

    def speak_mixed(self, pieces: list[tuple[str, str]]) -> None:
        """Say a sentence made of pieces in different languages: [(text, language), ...].
        Engines that can should join the pieces into one sound without gaps."""
        for text, language in pieces:
            if self.can_speak(language):
                self.speak(text, language)


class STTError(Exception):
    """Speech input failed (no microphone, no sound, model problem, ...)."""


class BaseSTT(ABC):
    """Common interface for any speech-to-text engine: faster-whisper, whisper.cpp, ..."""

    @abstractmethod
    def transcribe(self, audio: "np.ndarray", language: str, other_language: str | None = None) -> str:
        """Turn mono float32 audio (16 kHz) into text. `language` is e.g. "Spanish";
        `other_language` is the second language the student may use (explanations)."""