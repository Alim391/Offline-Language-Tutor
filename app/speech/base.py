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


class STTError(Exception):
    """Speech input failed (no microphone, no sound, model problem, ...)."""


class BaseSTT(ABC):
    """Common interface for any speech-to-text engine: faster-whisper, whisper.cpp, ..."""

    @abstractmethod
    def transcribe(self, audio: "np.ndarray", language: str) -> str:
        """Turn mono float32 audio (16 kHz) into text. `language` is e.g. "Spanish"."""