"""Offline neural voices with Piper (pip install piper-tts)."""
from pathlib import Path

from app.speech.base import BaseTTS, TTSError

PROJECT_ROOT = Path(__file__).resolve().parents[2]

TARGET_RMS = 2600        # every piece is brought to this loudness (int16 scale)
GAP_SECONDS = 0.06       # pause between pieces of a mixed sentence


def _level(audio, target: float = TARGET_RMS):
    """Same loudness for every voice, so a switch of voice is not heard as a jump."""
    import numpy as np

    if audio.size == 0:
        return audio
    rms = float(np.sqrt(np.mean(audio.astype(np.float64) ** 2)))
    if rms < 1:
        return audio
    gain = min(target / rms, 4.0)
    return np.clip(audio.astype(np.float64) * gain, -32768, 32767).astype(np.int16)


def _resample(audio, rate: int, target: int):
    import numpy as np

    if rate == target or audio.size == 0:
        return audio
    n = int(round(audio.size * target / rate))
    x = np.linspace(0, audio.size - 1, n)
    return np.interp(x, np.arange(audio.size), audio.astype(np.float64)).astype(np.int16)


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
        self.speed = 1.0   # 0.5 = twice as slow, 2 = twice as fast; the pitch stays natural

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
                from piper_tts import PiperVoice  # the current package name
            except ImportError:
                from piper import PiperVoice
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

    def synth(self, text: str, language: str):
        """(int16 audio, sample rate) with the Piper voice; raises TTSError."""
        import numpy as np

        path = self._model_path(language)
        if path is None:
            raise TTSError(f"No Piper voice file for {language}.")
        voice = self._load(language, path)
        try:
            chunks = list(voice.synthesize(text, **self._speed_config()))
        except Exception as e:
            raise TTSError(f"Piper could not speak: {e}") from e
        if not chunks:
            return np.zeros(0, dtype=np.int16), 22050
        return np.concatenate([c.audio_int16_array for c in chunks]), chunks[0].sample_rate

    def _speed_config(self) -> dict:
        """Piper changes the tempo itself (length_scale), so a slow voice is not lower."""
        if abs(self.speed - 1.0) < 1e-6:
            return {}
        try:
            try:
                from piper_tts import SynthesisConfig
            except ImportError:
                from piper import SynthesisConfig
        except ImportError:
            return {}
        return {"syn_config": SynthesisConfig(length_scale=1.0 / max(0.25, min(self.speed, 4.0)))}

    def synth_mixed(self, pieces: list[tuple[str, str]]):
        """One sound for a sentence in two languages: each piece in its own voice,
        same loudness, same sample rate, short even pauses. Pieces without a Piper
        voice are skipped. Returns (int16 audio, sample rate)."""
        import numpy as np

        parts, rate = [], None
        for text, language in pieces:
            if self._model_path(language) is None:
                continue
            audio, sr = self.synth(text, language)
            if audio.size == 0:
                continue
            rate = rate or sr
            if parts:
                parts.append(np.zeros(int(rate * GAP_SECONDS), dtype=np.int16))
            parts.append(_level(_resample(audio, sr, rate)))
        if not parts:
            return np.zeros(0, dtype=np.int16), 22050
        return np.concatenate(parts), rate

    def speak_mixed(self, pieces: list[tuple[str, str]]) -> None:
        if all(self._model_path(language) is not None for _t, language in pieces):
            import sounddevice as sd

            audio, rate = self.synth_mixed(pieces)
            if audio.size:
                try:
                    sd.play(audio, rate)
                    sd.wait()
                except Exception as e:
                    raise TTSError(f"Piper could not speak: {e}") from e
            return
        super().speak_mixed(pieces)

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

        import sounddevice as sd

        audio, rate = self.synth(text, language)
        if audio.size == 0:
            return  # punctuation only, nothing to say
        try:
            sd.play(_level(audio), rate)
            sd.wait()
        except Exception as e:
            raise TTSError(f"Piper could not speak: {e}") from e

    def stop(self) -> None:
        try:
            import sounddevice as sd

            sd.stop()
        except Exception:
            pass