import numpy as np

from app.speech.base import STTError

SAMPLE_RATE = 16_000  # what Whisper expects
MIN_PEAK = 0.01       # quieter than this is treated as "no sound at all"


def check_audio(audio: np.ndarray) -> None:
    """Raise STTError if nothing audible was recorded (usually: no microphone permission)."""
    if audio.size == 0 or float(np.abs(audio).max()) < MIN_PEAK:
        raise STTError(
            "No sound captured. Check that VS Code/Terminal is allowed to use the microphone "
            "(System Settings -> Privacy & Security -> Microphone) and that the right input "
            "device is selected."
        )


class Recorder:
    """Push-to-talk recording from the default microphone."""

    def record_until_enter(self) -> np.ndarray:
        import sounddevice as sd  # imported here so the rest of the app works without it

        chunks: list[np.ndarray] = []

        def callback(indata, frames, time, status) -> None:
            chunks.append(indata.copy())

        try:
            with sd.InputStream(
                samplerate=SAMPLE_RATE, channels=1, dtype="float32", callback=callback
            ):
                input()  # blocks until the student presses Enter
        except sd.PortAudioError as e:
            raise STTError(f"Cannot open the microphone: {e}") from e

        audio = np.concatenate(chunks).flatten() if chunks else np.zeros(0, dtype="float32")
        check_audio(audio)
        return audio