"""Piper that returns WAV bytes (for the browser) instead of playing the sound."""
import io
import wave

import numpy as np

from app.speech.piper_tts import PiperTTS


class PiperWav(PiperTTS):
    def synth_wav(self, text: str, language: str) -> bytes | None:
        """WAV bytes, or None if this language has no Piper voice file or nothing to say.

        Raises TTSError if the voice exists but cannot be loaded.
        """
        path = self._model_path(language)
        if path is None:
            return None
        voice = self._load(language, path)
        chunks = list(voice.synthesize(text))
        if not chunks:
            return None
        audio = np.concatenate([c.audio_int16_array for c in chunks])
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(chunks[0].sample_rate)
            wav.writeframes(audio.tobytes())
        return buffer.getvalue()