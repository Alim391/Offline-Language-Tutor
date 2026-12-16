"""The web server with the canned tutor (no Ollama, no Whisper, no Piper needed)."""
import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TUTOR_FAKE_LLM", "1")
    import app.web.server as server

    monkeypatch.setattr(server, "DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setattr(server, "_load_stt", lambda: None)
    from app.llm import fake

    monkeypatch.setattr(fake.FakeTutorLLM, "__init__", lambda self, delay=0: (
        setattr(self, "delay", 0), setattr(self, "_replies", iter(fake.REPLIES * 3)))[0])
    with TestClient(server.app) as c:
        yield c


def receive_until(ws, kind):
    events = []
    while True:
        event = ws.receive_json()
        events.append(event)
        if event["type"] == kind:
            return events


def test_config_lists_eight_languages(client):
    data = client.get("/api/config").json()
    assert [l["name"] for l in data["languages"]][-1] == "Uzbek"
    assert len(data["languages"]) == 8
    assert next(l for l in data["languages"] if l["name"] == "Arabic")["rtl"] is True


def test_page_is_served(client):
    html = client.get("/").text
    assert "Offline Tutor" in html and "/api/progress" in html


def test_lesson_over_websocket_then_history_and_progress(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "start", "language": "Spanish", "level": "A2",
                      "explain_language": "Russian", "settings": {"speak": False}})
        events = receive_until(ws, "turn_end")
        assert any(e["type"] == "ready" for e in events)
        greeting = "".join(e["text"] for e in events if e["type"] == "chunk")
        assert greeting.startswith("Hi!")
        assert not any(e["type"] == "speech" for e in events)   # voice switched off

        ws.send_json({"type": "text", "text": "Yesterday I go to the park"})
        events = receive_until(ws, "turn_end")
        assert any(e["type"] == "correction" and e["corrected"] == "Yesterday I went to the park."
                   for e in events)
        ws.send_json({"type": "end"})
        receive_until(ws, "bye")

    lessons = client.get("/api/lessons").json()
    assert lessons[0]["language"] == "Spanish" and lessons[0]["messages"] == 3
    lesson = client.get(f"/api/lessons/{lessons[0]['id']}").json()
    assert lesson["messages"][1] == {"role": "user", "content": "Yesterday I go to the park"}
    progress = client.get("/api/progress", params={"language": "Spanish"}).json()
    assert progress["mistakes"][0]["corrected"] == "Yesterday I went to the park."
    assert progress["ready"] is False and progress["needed"] == 6
    assert client.get("/api/lessons/9999").status_code == 404
    assert client.get("/api/progress", params={"language": "Klingon"}).status_code == 404


def test_second_tab_is_refused(client):
    with client.websocket_connect("/ws") as first:
        first.send_json({"type": "start", "language": "English", "level": "A1",
                         "explain_language": "Russian", "settings": {"speak": False}})
        receive_until(first, "turn_end")
        with client.websocket_connect("/ws") as second:
            event = second.receive_json()
            assert event["type"] == "error" and event.get("fatal")
