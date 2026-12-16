"""A canned tutor for trying the interface without Ollama: TUTOR_FAKE_LLM=1.

It streams short replies slowly, like a real model, and corrects every second
message so the Correction/Explanation blocks can be seen and heard.
"""
import itertools
import time
from typing import Iterator

from app.llm.base import BaseLLM

REPLIES = [
    "Hi! Nice to see you again. What did you do yesterday?",
    "Correction: Yesterday I went to the park.\n"
    "Explanation: «Yesterday» — прошедшее время, поэтому нужно «went», а не «go».\n\n"
    "Sounds lovely! Who did you go with?",
    "That's great. Do you often spend time outside?\n\nNew word: outside — на улице",
    "Correction: I like walking in the evening.\n"
    "Explanation: После «like» глагол обычно идёт с -ing или с «to».\n\n"
    "Me too! Where do you usually walk?",
]


class FakeTutorLLM(BaseLLM):
    def __init__(self, delay: float = 0.03) -> None:
        self.delay = delay
        self._replies = itertools.cycle(REPLIES)

    def stream(self, messages: list[dict]) -> Iterator[str]:
        system = messages[0]["content"] if messages else ""
        if "examiner" in system:
            yield "B1"
            return
        if "bilingual dictionary" in system:
            yield "перевод"
            return
        if "private notes" in system:
            yield "Talked about the weekend and walks in the park."
            return
        text = next(self._replies)
        for i in range(0, len(text), 4):
            time.sleep(self.delay)
            yield text[i : i + 4]
