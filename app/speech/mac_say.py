import subprocess
import sys

from app.speech.base import BaseTTS, TTSError


class MacSayTTS(BaseTTS):
    """Offline speech through the built-in macOS `say` command."""

    def __init__(self, voices: dict[str, str]) -> None:
        self.voices = voices
        self.speed = 1.0

    def can_speak(self, language: str) -> bool:
        return sys.platform == "darwin" and language in self.voices

    def speak(self, text: str, language: str) -> None:
        voice = self.voices.get(language)
        if voice is None:
            raise TTSError(f"No voice configured for {language}. Add it to VOICES in config.py.")
        try:
            # The text goes through stdin, so it can never be mistaken for a command option.
            result = subprocess.run(
                ["say", "-v", voice, "-r", str(int(175 * self.speed)), "-f", "-"],
                input=text,
                text=True,
                capture_output=True,
            )
        except FileNotFoundError as e:
            raise TTSError("The `say` command exists only on macOS.") from e
        if result.returncode != 0:
            raise TTSError(
                f"`say` failed for voice '{voice}': {result.stderr.strip()} "
                "(check the exact name with `say -v '?'`)"
            )