import ollama

from app.llm.ollama_client import OllamaLLM


def fake_chat(calls, reject_think=False):
    def chat(**kwargs):
        calls.append(kwargs)
        if reject_think and "think" in kwargs:
            raise ollama.ResponseError('"qwen2.5:14b" does not support thinking', 400)
        return iter([{"message": {"content": "Ho"}}, {"message": {"content": "la"}}])
    return chat


def make(model, calls, **kw):
    llm = OllamaLLM(model)
    llm._ollama = type("C", (), {"chat": staticmethod(fake_chat(calls, **kw))})()
    return llm


def test_thinking_is_off_and_model_stays_loaded():
    calls = []
    assert "".join(make("gemma4:12b", calls).stream([])) == "Hola"
    assert calls[0]["think"] is False and calls[0]["keep_alive"] == "1h"
    assert calls[0]["options"]["num_predict"] == 400            # a looping reply is cut


def test_model_without_thinking_support_still_works():
    calls = []
    llm = make("qwen2.5:14b", calls, reject_think=True)
    assert "".join(llm.stream([])) == "Hola"
    assert "think" not in calls[-1]
    "".join(llm.stream([]))
    assert "think" not in calls[-1]          # remembered, no second failed request


def test_a_stuck_model_becomes_a_clear_error():
    import httpx
    import pytest

    from app.llm.base import LLMError

    def chat(**kwargs):
        raise httpx.ReadTimeout("no data")

    llm = OllamaLLM("qwen2.5:14b")
    llm._ollama = type("C", (), {"chat": staticmethod(chat)})()
    with pytest.raises(LLMError, match="did not answer in time"):
        "".join(llm.stream([]))
