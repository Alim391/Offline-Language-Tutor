"""Downloads everything the tutor needs to work offline. Called by install.sh / install.ps1.

    python -m app.setup_assets              # all steps
    python -m app.setup_assets --model qwen2.5:7b
    python -m app.setup_assets --skip-llm --skip-whisper   # only the voices

1. Picks a language model that fits this computer's memory and saves it to settings.local.json.
2. Downloads it with `ollama pull`.
3. Downloads the Piper voices into models/piper/.
4. Downloads the Whisper speech-recognition model, so the first lesson works without internet.
Files that are already there are not downloaded again.
"""
import argparse
import ctypes
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import httpx

from app.config import LANGUAGES, LOCAL_SETTINGS_PATH, PROJECT_ROOT

PIPER_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main"
OLLAMA_URL = "http://127.0.0.1:11434"

# (minimum RAM in GB, model). The first one that fits is used.
MODEL_BY_RAM = [
    (15, "qwen2.5:14b"),   # 16 GB and more: best corrections
    (10, "qwen2.5:7b"),    # 12 GB
    (0, "qwen2.5:3b"),     # 8 GB: works, but makes more mistakes
]


def say(text: str) -> None:
    print(f"  {text}", flush=True)


def ram_gb() -> float | None:
    try:
        if sys.platform == "darwin":
            out = subprocess.run(["sysctl", "-n", "hw.memsize"], capture_output=True, text=True)
            return int(out.stdout.strip()) / 1024**3
        if sys.platform == "win32":
            class MemoryStatus(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = MemoryStatus()
            status.dwLength = ctypes.sizeof(MemoryStatus)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            return status.ullTotalPhys / 1024**3
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemTotal:"):
                    return int(line.split()[1]) / 1024**2
    except Exception:
        return None
    return None


def pick_model(ram: float | None) -> str:
    if ram is None:
        return "qwen2.5:7b"
    for minimum, model in MODEL_BY_RAM:
        if ram >= minimum:
            return model
    return MODEL_BY_RAM[-1][1]


def save_local_settings(**values) -> None:
    try:
        data = json.loads(LOCAL_SETTINGS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data.update(values)
    LOCAL_SETTINGS_PATH.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def find_ollama() -> str | None:
    exe = shutil.which("ollama")
    if exe:
        return exe
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe",
        Path("/usr/local/bin/ollama"),
        Path("/Applications/Ollama.app/Contents/Resources/ollama"),
    ]
    return next((str(p) for p in candidates if p.exists()), None)


def ollama_running() -> bool:
    try:
        return httpx.get(OLLAMA_URL + "/api/tags", timeout=1.5).status_code == 200
    except Exception:
        return False


def ensure_ollama_running(exe: str) -> bool:
    if ollama_running():
        return True
    say("Запускаю Ollama…")
    if sys.platform == "darwin" and Path("/Applications/Ollama.app").exists():
        subprocess.Popen(["open", "-g", "-a", "Ollama"])
    else:
        flags = {"creationflags": 0x08000000} if sys.platform == "win32" else {"start_new_session": True}
        subprocess.Popen([exe, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **flags)
    for _ in range(60):
        if ollama_running():
            return True
        time.sleep(0.5)
    return False


def step_llm(model: str | None) -> bool:
    ram = ram_gb()
    chosen = model or pick_model(ram)
    if ram is not None and not model:
        say(f"Память компьютера: {ram:.0f} ГБ, выбрана модель {chosen}.")
    save_local_settings(model=chosen)
    exe = find_ollama()
    if exe is None:
        say("Ollama не найдена. Установите её с https://ollama.com и запустите установщик снова.")
        return False
    if not ensure_ollama_running(exe):
        say("Ollama не отвечает. Откройте приложение Ollama и запустите установщик снова.")
        return False
    say(f"Скачиваю модель {chosen} (несколько гигабайт, это самый долгий шаг)…")
    result = subprocess.run([exe, "pull", chosen])
    if result.returncode != 0:
        say(f"Не удалось скачать модель. Позже можно выполнить: ollama pull {chosen}")
        return False
    return True


def voice_url(name: str, suffix: str) -> str:
    """'fa_IR-gyro-medium' -> .../fa/fa_IR/gyro/medium/fa_IR-gyro-medium.onnx"""
    locale, rest = name.split("-", 1)
    speaker, quality = rest.rsplit("-", 1)
    family = locale.split("_")[0]
    return f"{PIPER_BASE}/{family}/{locale}/{speaker}/{quality}/{name}{suffix}"


def download(url: str, target: Path) -> None:
    tmp = target.with_suffix(target.suffix + ".part")
    with httpx.stream("GET", url, follow_redirects=True, timeout=60) as response:
        response.raise_for_status()
        total = int(response.headers.get("content-length", 0))
        done = 0
        with open(tmp, "wb") as f:
            for chunk in response.iter_bytes(1 << 16):
                f.write(chunk)
                done += len(chunk)
                if total:
                    print(f"\r    {target.name}: {done * 100 // total}%", end="", flush=True)
    if total:
        print()
    tmp.replace(target)


def step_voices() -> bool:
    folder = PROJECT_ROOT / "models" / "piper"
    folder.mkdir(parents=True, exist_ok=True)
    ok = True
    for language, info in LANGUAGES.items():
        name = info["piper"]
        if not name:
            say(f"{language}: голоса Piper для этого языка нет, будет только текст.")
            continue
        for suffix in (".onnx", ".onnx.json"):
            target = folder / f"{name}{suffix}"
            if target.exists() and target.stat().st_size > 0:
                continue
            try:
                download(voice_url(name, suffix), target)
            except Exception as e:
                say(f"{language}: не удалось скачать голос ({e}).")
                ok = False
                break
    return ok


def step_whisper() -> bool:
    from app.config import WHISPER_MODEL

    say(f"Скачиваю модель распознавания речи Whisper ({WHISPER_MODEL})…")
    try:
        from faster_whisper import WhisperModel

        WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    except Exception as e:
        say(f"Не удалось подготовить Whisper: {e}")
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--model", help="use this Ollama model instead of choosing by memory")
    parser.add_argument("--skip-llm", action="store_true")
    parser.add_argument("--skip-voices", action="store_true")
    parser.add_argument("--skip-whisper", action="store_true")
    args = parser.parse_args()
    os.chdir(PROJECT_ROOT)

    results = []
    if not args.skip_llm:
        print("Языковая модель")
        results.append(step_llm(args.model or os.environ.get("TUTOR_MODEL")))
    if not args.skip_voices:
        print("Голоса")
        results.append(step_voices())
    if not args.skip_whisper:
        print("Распознавание речи")
        results.append(step_whisper())
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
