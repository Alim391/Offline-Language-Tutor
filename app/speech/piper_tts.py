"""Offline neural voices with Piper (pip install piper-tts)."""
from pathlib import Path

from app.speech.base import BaseTTS, TTSError

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class PiperTTS(BaseTTS):
    """Speaks with a Piper voice per language.

    If a language has no Piper voice (or Piper is not installed), the optional
    fallback voice (for example macOS `say`) is used instead.
    """

    def __init__(self, models: dict[str, str], fallback: BaseTTS | None = None) -> None:
        self.models = models
        self.fallback = fallback
        self._voices: dict[str, object] = {}
        self._noted_fallback = False

    def _model_path(self, language: str) -> Path | None:
        raw = self.models.get(language)
        if raw is None:
            return None
        path = Path(raw)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path if path.exists() else None

    def _load(self, language: str, path: Path):
        if language in self._voices:
            return self._voices[language]
        try:
            try:
                from piper import PiperVoice
            except ImportError:
                from piper_tts import PiperVoice  # newer package name
        except ImportError as e:
            raise TTSError("Piper is not installed. Run: pip install piper-tts") from e
        try:
            voice = PiperVoice.load(str(path))
        except Exception as e:
            raise TTSError(f"Cannot load the Piper voice {path.name}: {e}") from e
        self._voices[language] = voice
        return voice

    def can_speak(self, language: str) -> bool:
        if self._model_path(language) is not None:
            return True
        return self.fallback is not None and self.fallback.can_speak(language)

    def warm_up(self, languages: list[str]) -> None:
        """Load voices now, so the first sentence is not delayed."""
        for language in languages:
            path = self._model_path(language)
            if path is not None:
                try:
                    self._load(language, path)
                except TTSError:
                    pass

    def speak(self, text: str, language: str) -> None:
        path = self._model_path(language)
        try:
            if path is None:
                raise TTSError(
                    f"No Piper voice file for {language}. Check PIPER_VOICES in config.py "
                    "and that the .onnx file was downloaded."
                )
            voice = self._load(language, path)
        except TTSError as e:
            if self.fallback is None:
                raise
            if not self._noted_fallback:
                print(f"\n[Piper unavailable for {language} ({e}); using the system voice]")
                self._noted_fallback = True
            self.fallback.speak(text, language)
            return

        import numpy as np
        import sounddevice as sd

        try:
            chunks = list(voice.synthesize(text))
            if not chunks:
                return  # punctuation only, nothing to say
            audio = np.concatenate([c.audio_int16_array for c in chunks])
            sd.play(audio, chunks[0].sample_rate)
            sd.wait()
        except Exception as e:
            raise TTSError(f"Piper could not speak: {e}") from e

    def stop(self) -> None:
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass