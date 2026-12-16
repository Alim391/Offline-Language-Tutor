"""Checking for and installing new versions from GitHub.

The only time the app goes online on its own, and only if the student allows it
(Settings -> updates: auto / notify / off). Nothing about the lessons is sent:
it downloads two small text files (VERSION, CHANGELOG.md) and, to update, the
program archive.

An update is first downloaded into data/update/ ("staged") and applied by the
launcher at the next start, before any of the program is loaded, so the running
app is never changed under its feet. Lessons, progress, the dictionary, voices,
models and settings are kept.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import httpx

from app.config import PROJECT_ROOT

REPO = os.environ.get("TUTOR_REPO", "Alim391/Offline-Language-Tutor")
BRANCH = os.environ.get("TUTOR_BRANCH", "main")
RAW = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}/"
ARCHIVE = f"https://github.com/{REPO}/archive/refs/heads/{BRANCH}.zip"
STAGE = PROJECT_ROOT / "data" / "update"
KEEP = {"data", "models", ".venv", "settings.local.json", ".git"}   # never replaced


class UpdateError(Exception):
    pass


def current_version(root: Path = PROJECT_ROOT) -> str:
    try:
        return (root / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def _parse(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3]) or (0,)


def is_newer(latest: str, current: str) -> bool:
    return _parse(latest) > _parse(current)


def notes_since(changelog: str, current: str) -> list[dict]:
    """The changelog sections of versions newer than the current one."""
    out = []
    for match in re.finditer(r"^## +([\d.]+)[^\n]*\n(.*?)(?=^## |\Z)", changelog, re.M | re.S):
        version, body = match.group(1), match.group(2)
        if is_newer(version, current):
            items = [line[2:].strip() for line in body.splitlines() if line.startswith("- ")]
            out.append({"version": version, "items": items})
    return out


def _source() -> str | None:
    """For testing: TUTOR_UPDATE_SOURCE=/path/to/a/copy takes the place of GitHub."""
    return os.environ.get("TUTOR_UPDATE_SOURCE")


def check(timeout: float = 6.0) -> dict:
    """Is there a newer version? Raises UpdateError when offline."""
    current = current_version()
    source = _source()
    try:
        if source:
            latest = (Path(source) / "VERSION").read_text(encoding="utf-8").strip()
            changelog = (Path(source) / "CHANGELOG.md").read_text(encoding="utf-8")
        else:
            latest = httpx.get(RAW + "VERSION", timeout=timeout, follow_redirects=True).raise_for_status().text.strip()
            changelog = httpx.get(RAW + "CHANGELOG.md", timeout=timeout, follow_redirects=True).text
    except Exception as e:
        raise UpdateError(f"Cannot reach the update server: {e}") from e
    available = is_newer(latest, current)
    return {
        "current": current,
        "latest": latest,
        "available": available,
        "notes": notes_since(changelog, current) if available else [],
    }


def staged_version() -> str | None:
    try:
        return json.loads((STAGE / "READY").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return None


def stage(timeout: float = 120.0) -> str:
    """Download the new version into data/update/new. Returns its version."""
    if STAGE.exists():
        shutil.rmtree(STAGE)
    target = STAGE / "new"
    target.mkdir(parents=True)
    source = _source()
    try:
        if source:
            shutil.copytree(source, target, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(*KEEP, "__pycache__"))
        else:
            data = httpx.get(ARCHIVE, timeout=timeout, follow_redirects=True).raise_for_status().content
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                prefix = archive.namelist()[0].split("/")[0] + "/"
                for member in archive.infolist():
                    name = member.filename[len(prefix):]
                    if not name or name.split("/")[0] in KEEP:
                        continue
                    path = (target / name).resolve()
                    if not str(path).startswith(str(target.resolve())):
                        continue   # never write outside the folder
                    if member.is_dir():
                        path.mkdir(parents=True, exist_ok=True)
                    else:
                        path.parent.mkdir(parents=True, exist_ok=True)
                        path.write_bytes(archive.read(member))
    except Exception as e:
        shutil.rmtree(STAGE, ignore_errors=True)
        raise UpdateError(f"Download failed: {e}") from e
    version = current_version(target)
    if not (target / "app").is_dir() or version == "0.0.0":
        shutil.rmtree(STAGE, ignore_errors=True)
        raise UpdateError("The downloaded archive is not Offline Tutor.")
    (STAGE / "READY").write_text(json.dumps({"version": version}), encoding="utf-8")
    return version


def _install_requirements(log) -> None:
    uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
    req = str(PROJECT_ROOT / "requirements.txt")
    if Path(uv).exists():
        cmd = [uv, "pip", "install", "--python", sys.executable, "-r", req]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "-r", req]
    result = subprocess.run(cmd, capture_output=True, text=True)
    log(result.stdout[-2000:] + result.stderr[-2000:])


def apply_staged(log=print) -> str | None:
    """Called by the launcher before the app starts: put the staged files in place,
    install new packages and voices. Returns the new version, or None."""
    version = staged_version()
    if version is None:
        return None
    new = STAGE / "new"
    log(f"Installing version {version}...")
    for item in new.iterdir():
        if item.name in KEEP:
            continue
        dest = PROJECT_ROOT / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dest)
    shutil.rmtree(STAGE, ignore_errors=True)
    try:
        _install_requirements(log)
        subprocess.run([sys.executable, "-m", "app.setup_assets", "--skip-llm", "--skip-whisper"],
                       cwd=PROJECT_ROOT, capture_output=True)
    except Exception as e:   # the files are in place; packages are retried by the installer
        log(f"Could not install packages: {e}")
    return version
