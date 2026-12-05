from typing import Iterator

import ollama

from app.llm.base import BaseLLM, LLMError


class OllamaLLM(BaseLLM):
    def __init__(self, model: str, temperature: float = 0.3, num_ctx: int = 8192) -> None:
        self.model = model
        self.temperature = temperature
        self.num_ctx = num_ctx  # context window in tokens; the default of Ollama can be small

    def stream(self, messages: list[dict]) -> Iterator[str]:
        try:
            chunks = ollama.chat(
                model=self.model,
                messages=messages,
                stream=True,
                options={"temperature": self.temperature, "num_ctx": self.num_ctx},
            )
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