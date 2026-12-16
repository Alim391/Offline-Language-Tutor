"""Piper that returns WAV bytes (for the browser) instead of playing the sound."""
import io
import wave

from app.speech.piper_tts import PiperTTS, _level


def wav_bytes(audio, rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(audio.tobytes())
    return buffer.getvalue()


class PiperWav(PiperTTS):
    def synth_wav(self, text: str, language: str) -> bytes | None:
        """WAV bytes, or None if this language has no Piper voice file or nothing to say.

        Raises TTSError if the voice exists but cannot be loaded.
        """
        if self._model_path(language) is None:
            return None
        audio, rate = self.synth(text, language)
        return wav_bytes(_level(audio), rate) if audio.size else None

    def synth_mixed_wav(self, pieces: list[tuple[str, str]]) -> bytes | None:
        """One WAV for a sentence made of pieces in two languages (see synth_mixed)."""
        audio, rate = self.synth_mixed(pieces)
        return wav_bytes(audio, rate) if audio.size else None
