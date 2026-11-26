from abc import ABC, abstractmethod
from typing import Iterator


class LLMError(Exception):
    """Ошибка, когда модель не смогла ответить (нет связи, нет модели и т.д.)."""


class BaseLLM(ABC):
    """Общий интерфейс для любого движка: Ollama, llama.cpp и т.д."""

    @abstractmethod
    def stream(self, messages: list[dict]) -> Iterator[str]:
        """Принимает историю диалога и отдаёт ответ по кусочкам текста."""