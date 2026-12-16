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


def test_config_lists_ten_languages(client):
    data = client.get("/api/config").json()
    assert [l["name"] for l in data["languages"]][-1] == "Indonesian"
    assert len(data["languages"]) == 10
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
    assert {k: lesson["messages"][1][k] for k in ("role", "content")} == {"role": "user", "content": "Yesterday I go to the park"}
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


def test_loading_stages_are_reported_in_order(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "start", "language": "Hindi", "level": "A1",
                      "explain_language": "Russian", "settings": {"speak": False}})
        events = receive_until(ws, "turn_end")
    stages = [e for e in events if e["type"] == "progress"]
    assert [e["stage"] for e in stages] == ["data", "model", "speech", "voices", "memory", "greeting"]
    assert [e["percent"] for e in stages] == sorted(e["percent"] for e in stages)


def test_dictionary_api(client):
    assert client.post("/api/words", json={"language": "Klingon", "word": "x"}).status_code == 400
    r = client.post("/api/words", json={"language": "Spanish", "word": "  la playa ", "explain_language": "Russian"}).json()
    assert r["added"] is True
    assert client.post("/api/words", json={"language": "Spanish", "word": "La Playa"}).json()["added"] is False
    import time
    for _ in range(50):   # the translation is filled in the background
        words = client.get("/api/words", params={"language": "Spanish"}).json()
        if words["words"][0]["translation"]:
            break
        time.sleep(0.05)
    assert words["words"][0]["word"] == "la playa" and words["words"][0]["translation"] == "перевод"
    assert words["counts"]["new"] == 1 and words["words"][0]["status"] == "new"
    assert client.delete(f"/api/words/{r['id']}").json() == {"ok": True}
    assert client.delete(f"/api/words/{r['id']}").status_code == 404
    assert client.post("/api/speak", json={"language": "Spanish", "text": "hola"}).json()["audio"] is None  # no voice here


def test_progress_has_chart_series_and_word_counts(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "start", "language": "English", "level": "A2",
                      "explain_language": "Russian", "settings": {"speak": False}})
        receive_until(ws, "turn_end")
        ws.send_json({"type": "text", "text": "Yesterday I go to the park"})
        events = receive_until(ws, "turn_end")
        assert any(e["type"] == "words" and e["added"] == ["went"] for e in events)
        ws.send_json({"type": "end"})
        receive_until(ws, "bye")
    data = client.get("/api/progress", params={"language": "English"}).json()
    assert data["words"]["total"] == 1
    assert "series" in data


def test_deleting_history_keeps_progress_and_dictionary(client):
    import app.web.server as server
    from app.storage.db import Database

    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "start", "language": "English", "level": "A2",
                      "explain_language": "Russian", "settings": {"speak": False}})
        receive_until(ws, "turn_end")
        ws.send_json({"type": "text", "text": "Yesterday I go to the park"})
        events = receive_until(ws, "turn_end")
        saved = next(e for e in events if e["type"] == "saved")
        assert saved["student"] and saved["tutor"] and 0 < saved["context"] < 1
        # delete one message of the open lesson: gone from the tutor's memory too
        ws.send_json({"type": "forget", "id": saved["tutor"]})
        assert receive_until(ws, "forgotten")[-1]["id"] == saved["tutor"]
        ws.send_json({"type": "fresh"})
        assert receive_until(ws, "fresh")[-1]["context"] == 0
        ws.send_json({"type": "end"})
        receive_until(ws, "bye")

    db = Database(server.DB_PATH)
    db.add_assessment(saved["student"], db.list_sessions(1)[0][0], "B1", 3, True)
    lesson_id = client.get("/api/lessons").json()[0]["id"]
    assert client.delete(f"/api/lessons/{lesson_id}", params={"notes": True}).json()["deleted"] >= 1
    assert client.get("/api/lessons").json() == []                      # the conversation is gone
    progress = client.get("/api/progress", params={"language": "English"}).json()
    assert progress["words"]["total"] == 1                              # the dictionary stays
    assert progress["mistakes"]                                          # mistakes stay
    assert db.rated_answers("English")                                   # ratings stay
    assert db.unrated_student_messages("English", 10) == []
    assert client.post("/api/history/clear", json={"language": "Klingon"}).status_code == 400
    assert client.post("/api/history/clear", json={"notes": False}).json() == {"deleted": 0}


def test_app_settings_validate_values(client, tmp_path, monkeypatch):
    from app import app_settings

    monkeypatch.setattr(app_settings, "PATH", tmp_path / "s.json")
    monkeypatch.setattr(app_settings.load, "__defaults__", (tmp_path / "s.json",))
    monkeypatch.setattr(app_settings.save, "__defaults__", (tmp_path / "s.json",))
    monkeypatch.setattr(app_settings.run_cleanup, "__defaults__", (None, tmp_path / "s.json"))
    data = client.post("/api/app-settings", json={"cleanup_mode": "lessons", "cleanup_value": "5",
                                                   "updates": "sometimes", "evil": 1}).json()
    assert data["cleanup_mode"] == "lessons" and data["cleanup_value"] == 5
    assert data["updates"] == "notify" and "evil" not in data


def test_interface_texts_in_ten_languages(client):
    import json
    import re
    from pathlib import Path

    en = client.get("/i18n/en.json").json()
    html = (Path(__file__).resolve().parents[1] / "app/web/static/index.html").read_text()
    used = set(re.findall(r'''\bt\("([a-zA-Z0-9_.]+)"''', html)) | set(re.findall(r'data-i18n(?:-[a-z-]+)?="([a-zA-Z0-9_.]+)"', html))
    used = {k for k in used if not k.endswith(".")}             # "level." + lv: built at run time
    assert used <= set(en), used - set(en)                       # every text of the page exists in English
    for code in ["zh", "hi", "es", "ar", "fr", "bn", "pt", "ru", "id"]:
        texts = client.get(f"/i18n/{code}.json").json()
        assert set(texts) == set(en), code                       # and in every other language
        for key, value in texts.items():
            assert set(re.findall(r"\{\w+\}", value)) == set(re.findall(r"\{\w+\}", en[key])), (code, key)
    assert client.get("/i18n/xx.json").status_code == 404
    assert client.get("/i18n/..%2Fserver.json").status_code == 404
    assert {l["code"] for l in client.get("/api/config").json()["languages"]} == {
        "en", "zh", "hi", "es", "ar", "fr", "bn", "pt", "ru", "id"}


def test_add_word_command_in_a_live_lesson(client):
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "start", "language": "English", "level": "A2",
                      "explain_language": "Russian", "settings": {"speak": False}})
        receive_until(ws, "turn_end")
        ws.send_json({"type": "text", "text": "Добавь bench в словарь"})
        events = receive_until(ws, "turn_end")
        start = next(e for e in events if e["type"] == "turn_start")
        assert start["command"] is True and start["question"] is False
        assert "".join(e["text"] for e in events if e["type"] == "chunk") == "Добавил «bench» в словарь."
        assert any(e["type"] == "words" and e["added"] == ["bench"] for e in events)
        ws.send_json({"type": "end"})
        receive_until(ws, "bye")
    words = client.get("/api/words", params={"language": "English"}).json()["words"]
    assert words[0]["word"] == "bench"
