import os
from typing import Iterator

import httpx
import ollama

from app.llm.base import BaseLLM, LLMError

# Keep the model in memory between replies; Ollama unloads it after 5 idle minutes
# by default, and loading a 14B model again takes several seconds.
KEEP_ALIVE = "1h"

# A reply never needs more than this many tokens; a model that starts looping on a
# strange input is stopped here instead of talking for minutes.
MAX_REPLY_TOKENS = 400
# No new text from the model for this long = it is stuck (the first reply after
# loading a big model from disk can take a while, hence the generous value).
READ_TIMEOUT = 180.0


def _client() -> ollama.Client:
    timeout = httpx.Timeout(connect=10.0, read=READ_TIMEOUT, write=30.0, pool=10.0)
    return ollama.Client(host=os.environ.get("OLLAMA_HOST"), timeout=timeout)


class OllamaLLM(BaseLLM):
    def __init__(
        self, model: str, temperature: float = 0.3, num_ctx: int = 8192, think: bool = False
    ) -> None:
        self.model = model
        self.temperature = temperature
        self.num_ctx = num_ctx  # context window in tokens; the default of Ollama can be small
        # Models like Gemma 4 and Qwen3 "think" silently before answering. A tutor does
        # not need it and it makes every reply many seconds slower, so it is off.
        self.think = think
        self._send_think = True   # turned off for models that reject the option
        self._ollama = _client()

    def _chat(self, messages: list[dict]):
        kwargs = {
            "model": self.model,
            "messages": messages,
            "stream": True,
            "keep_alive": KEEP_ALIVE,
            "options": {"temperature": self.temperature, "num_ctx": self.num_ctx,
                        "num_predict": MAX_REPLY_TOKENS},
        }
        if self._send_think:
            kwargs["think"] = self.think
        return self._ollama.chat(**kwargs)

    def stream(self, messages: list[dict]) -> Iterator[str]:
        try:
            try:
                chunks = iter(self._chat(messages))
                first = next(chunks, None)
            except ollama.ResponseError as e:
                if not self._send_think or "think" not in str(e.error).lower():
                    raise
                self._send_think = False   # e.g. an older model without thinking support
                chunks = iter(self._chat(messages))
                first = next(chunks, None)
            if first is not None:
                yield first["message"]["content"]
            for chunk in chunks:
                yield chunk["message"]["content"]
        except ConnectionError as e:
            raise LLMError(
                "Cannot connect to Ollama. Is it running? "
                "Start the app or run `ollama serve`."
            ) from e
        except ollama.ResponseError as e:
            raise LLMError(
                f"Ollama error: {e.error}. Did you run `ollama pull {self.model}`?"
            ) from e
        except httpx.TimeoutException as e:
            raise LLMError("The model did not answer in time. Please say it again.") from e
        except (httpx.HTTPError, OSError) as e:
            raise LLMError(f"Cannot talk to Ollama: {e}") from e
