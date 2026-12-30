"""The desktop shortcut, leaving the terminal and stopping when the app is closed."""
import asyncio
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

pytest.importorskip("fastapi")
ROOT = Path(__file__).resolve().parents[1]


def wait(condition, seconds=60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.2)
    return False


@pytest.fixture()
def installed(tmp_path):
    """A copy of the program with its own home folder, port and a short idle time."""
    root, home = tmp_path / "Offline Tutor's copy", tmp_path / "home"
    shutil.copytree(ROOT / "app", root / "app", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(ROOT / "assets", root / "assets")
    shutil.copy(ROOT / "VERSION", root)
    (home / "Desktop").mkdir(parents=True)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    (root / "settings.local.json").write_text(json.dumps({"port": port}))
    env = dict(os.environ, HOME=str(home), TUTOR_FAKE_LLM="1", TUTOR_IDLE_SECONDS="6",
               HF_HUB_OFFLINE="1", BROWSER="true", PYTHONUTF8="1")
    env.pop("TERM_PROGRAM", None)
    url = f"http://127.0.0.1:{port}"
    yield SimpleNamespace(root=root, home=home, env=env, url=url)
    try:
        httpx.post(url + "/api/shutdown", timeout=2)
        time.sleep(1)
    except httpx.HTTPError:
        pass


def is_up(url):
    try:
        return httpx.get(url + "/api/config", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


def is_down(url):
    try:   # not an HTTP request: that would count as using the app
        socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=1).close()
        return False
    except OSError:
        return True


@pytest.mark.skipif(sys.platform == "win32", reason="needs a pseudo-terminal")
def test_start_from_a_terminal(installed):
    import pty

    master, slave = pty.openpty()
    p = subprocess.Popen([sys.executable, "-m", "app.launcher"], cwd=installed.root, env=installed.env,
                         stdin=slave, stdout=slave, stderr=slave, start_new_session=True)
    os.close(slave)
    assert p.wait(timeout=90) == 0          # the terminal is free...
    os.close(master)                        # ...its window closes...
    assert is_up(installed.url)             # ...and the app goes on working
    name = "Offline Tutor.app" if sys.platform == "darwin" else "offline-tutor.desktop"
    assert (installed.home / "Desktop" / name).exists()
    assert wait(lambda: is_down(installed.url), 40)   # no page was opened: it stops by itself


@pytest.mark.skipif(sys.platform == "win32", reason="the shortcut is a .lnk there")
def test_shortcut_starts_the_app_and_does_not_come_back_when_deleted(installed):
    run = [sys.executable, "-m", "app.shortcut"]
    subprocess.run(run, cwd=installed.root, env=installed.env, check=True)
    subprocess.run(run, cwd=installed.root, env=installed.env, check=True)   # replacing is fine
    if sys.platform == "darwin":
        link = installed.home / "Desktop" / "Offline Tutor.app"
        # the desktop has a link to the app, and the link is deleted below while bash starts
        assert link.is_symlink()
        command, cwd = [str(link.resolve() / "Contents" / "MacOS" / "OfflineTutor")], None
    else:
        link = installed.home / "Desktop" / "offline-tutor.desktop"
        lines = dict(x.split("=", 1) for x in link.read_text(encoding="utf-8").splitlines() if "=" in x)
        assert os.access(link, os.X_OK) and lines["Terminal"] == "false"
        command, cwd = ["sh", "-c", lines["Exec"]], lines["Path"]
    p = subprocess.Popen(command, cwd=cwd, env=installed.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    link.unlink()
    log = installed.root / "data" / "launcher.log"
    assert wait(lambda: is_up(installed.url)), log.read_text() if log.exists() else "no log"
    assert not link.is_symlink() and not link.exists()
    httpx.post(installed.url + "/api/shutdown")
    p.wait(timeout=30)


def test_detached_start_and_idle_stop(installed):
    code = "from app.launcher import spawn_detached; spawn_detached()"
    subprocess.run([sys.executable, "-c", code], cwd=installed.root, env=installed.env, check=True, timeout=60)
    assert wait(lambda: is_up(installed.url))
    assert wait(lambda: is_down(installed.url), 40)


def test_an_open_page_keeps_the_server(installed):
    from websockets.sync.client import connect

    p = subprocess.Popen([sys.executable, "-m", "app.launcher", "--foreground"], cwd=installed.root,
                         env=installed.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert wait(lambda: is_up(installed.url))
    with connect(installed.url.replace("http", "ws") + "/ws/presence"):
        time.sleep(12)   # twice the idle time
        assert p.poll() is None
    assert p.wait(timeout=40) == 0


def test_a_lesson_or_a_download_keeps_the_server(monkeypatch):
    import app.web.server as server

    async def run():
        fake = SimpleNamespace(should_exit=False)
        monkeypatch.setitem(server._state, "active", True)
        task = asyncio.create_task(server.stop_when_closed(fake, limit=0.1))
        await asyncio.sleep(0.4)
        assert not fake.should_exit
        monkeypatch.setitem(server._state, "active", False)
        await asyncio.wait_for(task, 2)
        assert fake.should_exit

    asyncio.run(run())


def test_failed_shortcut_does_not_stop_the_app(monkeypatch, tmp_path):
    from app import shortcut

    def refuse():
        raise PermissionError("no access to the desktop")

    monkeypatch.setattr(shortcut, "MARKER", tmp_path / "marker")
    monkeypatch.setattr(shortcut, "create", refuse)
    messages = []
    shortcut.create_once(messages.append)
    assert "no access" in messages[0] and not shortcut.MARKER.exists()
