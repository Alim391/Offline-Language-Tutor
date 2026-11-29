from app.speech.base import BaseSTT, STTError


class FasterWhisperSTT(BaseSTT):
    """Offline speech recognition with faster-whisper (CPU, int8)."""

    def __init__(self, model_size: str, language_codes: dict[str, str]) -> None:
        self.model_size = model_size
        self.language_codes = language_codes
        self._model = None

    def load(self) -> None:
        """Load the model now (the first run downloads it, so internet is needed once)."""
        if self._model is not None:
            return
        try:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
        except Exception as e:
            raise STTError(f"Cannot load the Whisper model '{self.model_size}': {e}") from e

    def transcribe(self, audio, language: str) -> str:
        code = self.language_codes.get(language)
        if code is None:
            raise STTError(f"No language code for {language}. Add it to LANGUAGE_CODES in config.py.")
        self.load()
        try:
            segments, _info = self._model.transcribe(
                audio,
                language=code,           # fixed: automatic detection fails on a learner's accent
                vad_filter=True,         # skip silence, avoids made-up text on pauses
                beam_size=5,
                condition_on_previous_text=False,
            )
            return " ".join(segment.text.strip() for segment in segments).strip()
        except Exception as e:
            raise STTError(f"Speech recognition failed: {e}") from e