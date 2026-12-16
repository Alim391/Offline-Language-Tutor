import difflib
import re

from app.speech.base import BaseSTT, STTError

# A mumbled or unknown word makes Whisper guess. These limits keep a bad guess from
# turning into a long, looping, made-up text (which used to make the lesson hang):
MAX_TOKENS = 120            # per segment; a 30-second phrase needs far fewer
MIN_AVG_LOGPROB = -1.2      # below this Whisper is mostly guessing
MAX_NO_SPEECH = 0.75        # "this was not speech"
MAX_COMPRESSION = 2.4       # a text that compresses this well is repeating itself


def _collapse_repeats(text: str, at_least: int = 3) -> str:
    """'a b c a b c a b c' -> 'a b c': a looping guess keeps only one round.
    Two copies are left alone: a learner may really say "very very"."""
    words = text.split()
    for size in range(1, 7):
        i = 0
        out: list[str] = []
        while i < len(words):
            chunk = words[i:i + size]
            j, copies = i + size, 1
            while len(chunk) == size and words[j:j + size] == chunk:
                j += size
                copies += 1
            out.extend(chunk if copies >= at_least else words[i:j])
            i = j
        words = out
    return " ".join(words)

# The language being studied gets this head start when Whisper decides which of the two
# lesson languages was spoken: a phrase is taken as the explanation language only when
# Whisper is clearly more sure of it.
STUDY_LANGUAGE_BOOST = 1.5


class FasterWhisperSTT(BaseSTT):
    """Offline speech recognition with faster-whisper (CPU, int8).

    Two things matter for a language learner:
    - The student may switch to the explanation language ("how do I say ...?").
      If Whisper were told "this is Spanish", it would translate that question into
      Spanish. So it chooses between the two lesson languages, and only these two.
    - Whisper tends to quietly fix grammar mistakes, and then the tutor has nothing
      to correct. An example sentence with typical learner mistakes is given as the
      "previous text" (initial_prompt), which makes Whisper write what was really said.
    """

    def __init__(
        self,
        model_size: str,
        language_codes: dict[str, str],
        keep_mistakes_prompts: dict[str, str] | None = None,
    ) -> None:
        self.model_size = model_size
        self.language_codes = language_codes
        self.keep_mistakes_prompts = keep_mistakes_prompts or {}
        self._model = None
        self.last_language: str | None = None   # code of the language heard last time
        self.last_unclear = False               # True: something was said, but not understood

    def load(self) -> None:
        """Load the model now (the first run downloads it, so internet is needed once)."""
        if self._model is not None:
            return
        try:
            from faster_whisper import WhisperModel

            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
        except Exception as e:
            raise STTError(f"Cannot load the Whisper model '{self.model_size}': {e}") from e

    def detect(self, audio, language: str, other: str | None = None) -> str:
        """Which of the two lesson languages was spoken. Only these two are possible:
        an accent must not turn English into Dutch. The studied language wins close calls."""
        study = self.language_codes[language]
        second = self.language_codes.get(other) if other else None
        if second is None or second == study:
            return study
        try:
            _lang, _prob, all_probs = self._model.detect_language(audio, vad_filter=True)
        except Exception:
            return study
        probs = dict(all_probs)
        return second if probs.get(second, 0.0) > probs.get(study, 0.0) * STUDY_LANGUAGE_BOOST else study

    def transcribe(self, audio, language: str, other_language: str | None = None) -> str:
        """Speech to text. other_language: the second language the student may speak
        (the explanation language); without it, the studied language is assumed."""
        code = self.language_codes.get(language)
        if code is None:
            raise STTError(f"No language code for {language}. Add it to LANGUAGE_CODES in config.py.")
        self.load()
        try:
            spoken = self.detect(audio, language, other_language)
            self.last_language = spoken
            self.last_unclear = False
            prompt = self.keep_mistakes_prompts.get(language) if spoken == code else None
            segments, _info = self._model.transcribe(
                audio,
                language=spoken,
                vad_filter=True,         # skip silence, avoids made-up text on pauses
                beam_size=5,
                condition_on_previous_text=False,
                initial_prompt=prompt,
                max_new_tokens=MAX_TOKENS,
                repetition_penalty=1.1,
                compression_ratio_threshold=MAX_COMPRESSION,
            )
            kept, heard_something = [], False
            for segment in segments:
                heard_something = True
                if segment.no_speech_prob > MAX_NO_SPEECH and segment.avg_logprob < -0.8:
                    continue
                if segment.avg_logprob < MIN_AVG_LOGPROB or segment.compression_ratio > MAX_COMPRESSION:
                    continue
                kept.append(segment.text.strip())
            text = _collapse_repeats(" ".join(kept).strip())
            if prompt and text and difflib.SequenceMatcher(
                a=re.sub(r"\W", "", text.lower()), b=re.sub(r"\W", "", prompt.lower())
            ).ratio() > 0.8:
                text = ""                # Whisper echoed its example instead of listening
            self.last_unclear = heard_something and not text
            return text
        except Exception as e:
            raise STTError(f"Speech recognition failed: {e}") from e
