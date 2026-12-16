import shutil
from pathlib import Path

import pytest

from app import updater


def test_versions_and_notes():
    assert updater.is_newer("1.10.0", "1.9.3") and not updater.is_newer("1.1.0", "1.1.0")
    log = "# Changelog\n\n## 1.3.0 — x\n\n- B\n- C\n\n## 1.2.0\n\n- A\n\n## 1.1.0\n\n- old\n"
    assert updater.notes_since(log, "1.1.0") == [
        {"version": "1.3.0", "items": ["B", "C"]}, {"version": "1.2.0", "items": ["A"]}]


@pytest.fixture()
def fake_install(tmp_path, monkeypatch):
    """A copy of the app (the "installed" one) and a newer copy (the "GitHub" one)."""
    root = Path(__file__).resolve().parents[1]
    installed, remote = tmp_path / "installed", tmp_path / "remote"
    for target in (installed, remote):
        target.mkdir()
        (target / "app").mkdir()
        (target / "app" / "x.py").write_text("old = 1\n")
    (installed / "VERSION").write_text("1.1.0\n")
    (installed / "data").mkdir()
    (installed / "data" / "tutor.db").write_text("my lessons")
    (installed / "settings.local.json").write_text('{"model": "mine"}')
    (remote / "VERSION").write_text("1.2.0\n")
    (remote / "CHANGELOG.md").write_text("## 1.2.0\n\n- Faster\n")
    (remote / "app" / "x.py").write_text("new = 2\n")
    (remote / "settings.local.json").write_text('{"model": "THEIRS"}')
    monkeypatch.setenv("TUTOR_UPDATE_SOURCE", str(remote))
    monkeypatch.setattr(updater, "PROJECT_ROOT", installed)
    monkeypatch.setattr(updater, "STAGE", installed / "data" / "update")
    monkeypatch.setattr(updater.current_version, "__defaults__", (installed,))
    monkeypatch.setattr(updater, "_install_requirements", lambda log: None)
    monkeypatch.setattr(updater.subprocess, "run", lambda *a, **k: None)
    return installed


def test_check_stage_and_apply_keep_the_student_data(fake_install):
    info = updater.check()
    assert info["available"] and info["latest"] == "1.2.0" and info["notes"][0]["items"] == ["Faster"]
    assert updater.stage() == "1.2.0" and updater.staged_version() == "1.2.0"
    assert (fake_install / "app" / "x.py").read_text() == "old = 1\n"     # nothing changes before restart
    assert updater.apply_staged(log=lambda *_: None) == "1.2.0"
    assert (fake_install / "app" / "x.py").read_text() == "new = 2\n"
    assert (fake_install / "VERSION").read_text().strip() == "1.2.0"
    assert (fake_install / "data" / "tutor.db").read_text() == "my lessons"
    assert "mine" in (fake_install / "settings.local.json").read_text()
    assert updater.staged_version() is None and updater.apply_staged() is None


def test_offline_check_raises(monkeypatch):
    monkeypatch.delenv("TUTOR_UPDATE_SOURCE", raising=False)
    monkeypatch.setattr(updater, "RAW", "http://127.0.0.1:9/")
    with pytest.raises(updater.UpdateError):
        updater.check(timeout=0.5)
