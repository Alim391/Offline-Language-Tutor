"""What the "Offline Tutor" shortcut runs: starts everything and opens the page.

    python -m app.launcher

1. If the tutor is already running, just opens the page again.
2. Makes sure Ollama is running (starts it if needed).
3. Starts the local web server and opens http://localhost:<port> in the browser.
The "Выключить" button on the page stops the server.
"""
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import httpx

from app.config import HOST, PORT, PROJECT_ROOT

OLLAMA_URL = "http://127.0.0.1:11434/api/tags"


def log(text: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {text}", flush=True)


def is_up(url: str, timeout: float = 1.0) -> bool:
    try:
        return httpx.get(url, timeout=timeout).status_code == 200
    except Exception:
        return False


def tutor_running(port: int) -> bool:
    try:
        data = httpx.get(f"http://{HOST}:{port}/api/config", timeout=1.0).json()
        return "languages" in data
    except Exception:
        return False


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        return s.connect_ex((HOST, port)) != 0


def pick_port(preferred: int) -> int:
    for port in range(preferred, preferred + 20):
        if port_free(port):
            return port
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def start_ollama() -> bool:
    """Start Ollama in the background if it is not running. True when it answers."""
    if os.environ.get("TUTOR_FAKE_LLM") or is_up(OLLAMA_URL):
        return True
    log("Starting Ollama...")
    mac_app = Path("/Applications/Ollama.app")
    try:
        if sys.platform == "darwin" and mac_app.exists():
            subprocess.Popen(["open", "-g", "-a", str(mac_app)])
        else:
            exe = shutil.which("ollama")
            if exe is None and sys.platform == "win32":
                candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe"
                exe = str(candidate) if candidate.exists() else None
            if exe is None:
                log("Ollama is not installed. Run the installer again.")
                return False
            flags = {}
            if sys.platform == "win32":
                flags["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
            else:
                flags["start_new_session"] = True
            subprocess.Popen(
                [exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags
            )
    except OSError as e:
        log(f"Could not start Ollama: {e}")
        return False
    for _ in range(40):
        if is_up(OLLAMA_URL):
            return True
        time.sleep(0.5)
    log("Ollama did not answer in 20 seconds.")
    return False


def open_when_ready(url: str) -> None:
    for _ in range(120):
        if is_up(url + "api/config"):
            webbrowser.open(url)
            return
        time.sleep(0.25)
    log("The server did not start; open the address by hand: " + url)


def _log_to_file_without_console() -> None:
    """Started from a shortcut (pythonw on Windows): there is no console, write a log file."""
    if sys.stdout is not None and sys.stdout.isatty():
        return
    if sys.stdout is not None and sys.platform != "win32":
        return   # the macOS/Linux shortcut already redirects output to data/launcher.log
    log_path = PROJECT_ROOT / "data" / "launcher.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    stream = open(log_path, "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream


def restart_detached() -> None:
    """Start a new launcher that waits for this server to stop (used after an update)."""
    args = [sys.executable, "-m", "app.launcher", "--restart"]
    flags = {}
    if sys.platform == "win32":
        flags["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    else:
        flags["start_new_session"] = True
    log_file = open(PROJECT_ROOT / "data" / "launcher.log", "a", encoding="utf-8")
    subprocess.Popen(args, cwd=PROJECT_ROOT, stdout=log_file, stderr=log_file, **flags)


def main() -> None:
    os.chdir(PROJECT_ROOT)
    _log_to_file_without_console()
    restarting = "--restart" in sys.argv
    if restarting:
        # after "Restart" on the page: wait until the old server has let go of the port;
        # the page reloads itself, so no new browser tab is opened
        for _ in range(60):
            if port_free(PORT):
                break
            time.sleep(0.25)
    elif tutor_running(PORT):
        log("Already running, opening the page.")
        webbrowser.open(f"http://localhost:{PORT}/")
        return

    # A downloaded update is put in place now, before the program is loaded.
    from app.updater import apply_staged

    try:
        version = apply_staged(log)
        if version:
            log(f"Updated to {version}.")
    except Exception as e:
        log(f"Update failed, starting the current version: {e}")

    start_ollama()   # the page shows a clear message if this failed

    from app.web.server import create_server

    port = PORT if port_free(PORT) else pick_port(PORT + 1)
    url = f"http://localhost:{port}/"
    log(f"Offline Tutor: {url}")
    if not restarting:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    create_server(port=port).run()
    log("Stopped.")


if __name__ == "__main__":
    main()
