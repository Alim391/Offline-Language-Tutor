"""The "Offline Tutor" shortcut: on the desktop and in the list of programs.

    python -m app.shortcut            create it (again)

The installer runs this, and so does the launcher at the first start. The launcher makes
the shortcut only once: if the student deletes it later, it does not come back.
"""
import os
import plistlib
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

from app.config import PROJECT_ROOT

NAME = "Offline Tutor"
COMMENT = "Разговорная практика иностранного языка без интернета"
MARKER = PROJECT_ROOT / "data" / "shortcut-created"


def background_python() -> str:
    """pythonw.exe on Windows: it runs without a console window."""
    exe = Path(sys.executable)
    if sys.platform == "win32" and exe.with_name("pythonw.exe").exists():
        return str(exe.with_name("pythonw.exe"))
    return str(exe)


def _macos() -> Path:
    app = Path.home() / "Applications" / f"{NAME}.app"
    shutil.rmtree(app, ignore_errors=True)
    (app / "Contents" / "MacOS").mkdir(parents=True)
    (app / "Contents" / "Resources").mkdir()
    exe = app / "Contents" / "MacOS" / "OfflineTutor"
    exe.write_text(
        "#!/bin/bash\n"
        'export PATH="/usr/local/bin:/opt/homebrew/bin:$PATH"\n'
        f"cd {shlex.quote(str(PROJECT_ROOT))} && mkdir -p data && "
        f"exec {shlex.quote(sys.executable)} -m app.launcher >> data/launcher.log 2>&1\n",
        encoding="utf-8",
    )
    exe.chmod(0o755)
    with open(app / "Contents" / "Info.plist", "wb") as f:
        plistlib.dump({
            "CFBundleName": NAME, "CFBundleDisplayName": NAME,
            "CFBundleIdentifier": "io.github.alim391.offlinetutor",
            "CFBundleExecutable": "OfflineTutor", "CFBundleIconFile": "AppIcon",
            "CFBundlePackageType": "APPL", "CFBundleShortVersionString": "1.0",
            "LSUIElement": True,
        }, f)
    icon = PROJECT_ROOT / "assets" / "AppIcon.icns"
    if icon.exists():
        shutil.copyfile(icon, app / "Contents" / "Resources" / "AppIcon.icns")
    link = Path.home() / "Desktop" / f"{NAME}.app"
    if link.is_symlink():
        link.unlink()
    if not link.exists():
        link.symlink_to(app)
    return link


def _windows() -> Path:
    script = (
        "$ErrorActionPreference='Stop';"
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
        "$desktop=[Environment]::GetFolderPath('Desktop');"
        "$shell=New-Object -ComObject WScript.Shell;"
        "foreach($d in @([Environment]::GetFolderPath('Programs'),$desktop)){"
        "$s=$shell.CreateShortcut((Join-Path $d ($env:OT_NAME+'.lnk')));"
        "$s.TargetPath=$env:OT_EXE;$s.Arguments='-m app.launcher';"
        "$s.WorkingDirectory=$env:OT_DIR;$s.IconLocation=$env:OT_ICON;"
        "$s.Description=$env:OT_COMMENT;$s.Save()};"
        "Write-Output $desktop"
    )
    env = dict(os.environ, OT_NAME=NAME, OT_EXE=background_python(), OT_DIR=str(PROJECT_ROOT),
               OT_ICON=str(PROJECT_ROOT / "assets" / "icon.ico"), OT_COMMENT=COMMENT)
    out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env,
                         check=True, stdin=subprocess.DEVNULL, capture_output=True,
                         creationflags=subprocess.CREATE_NO_WINDOW).stdout
    return Path(out.decode("utf-8", "replace").strip()) / f"{NAME}.lnk"


def _linux() -> Path:
    def quote(s: str) -> str:   # the rules of the Exec key
        for c in '\\"`$':
            s = s.replace(c, "\\" + c)
        return '"' + s.replace("\\", "\\\\").replace("%", "%%") + '"'

    text = (
        "[Desktop Entry]\nType=Application\n"
        f"Name={NAME}\nComment={COMMENT}\n"
        f"Exec={quote(sys.executable)} -m app.launcher\nPath={PROJECT_ROOT}\n"
        f"Icon={PROJECT_ROOT / 'assets' / 'icon.svg'}\n"
        "Terminal=false\nCategories=Education;Languages;\n"
    )
    menu = Path.home() / ".local" / "share" / "applications"
    menu.mkdir(parents=True, exist_ok=True)
    desktop = Path.home() / "Desktop"
    if shutil.which("xdg-user-dir"):   # the folder has a translated name on many systems
        found = subprocess.run(["xdg-user-dir", "DESKTOP"], capture_output=True, text=True).stdout.strip()
        if found and Path(found) != Path.home():
            desktop = Path(found)
    created = menu
    for folder in (menu, desktop):
        if not folder.is_dir():
            continue
        file = folder / "offline-tutor.desktop"
        file.write_text(text, encoding="utf-8")
        file.chmod(0o755)
        created = file
    if created.parent == desktop and shutil.which("gio"):   # GNOME: allow launching
        subprocess.run(["gio", "set", str(created), "metadata::trusted", "true"], capture_output=True)
    return created


def create() -> Path:
    """Create or replace the shortcut. Returns where it is."""
    path = {"darwin": _macos, "win32": _windows}.get(sys.platform, _linux)()
    MARKER.parent.mkdir(parents=True, exist_ok=True)
    MARKER.write_text(str(path), encoding="utf-8")
    return path


def create_once(log=print) -> None:
    """At the start of the app. A failure never stops the app; the next start tries again."""
    if MARKER.exists():
        return
    try:
        log(f"Shortcut created: {create()}")
    except Exception as e:
        log(f"Could not create the shortcut: {e}")


if __name__ == "__main__":
    try:
        create()
    except Exception as e:
        sys.exit(f"Could not create the shortcut: {e}")
