"""Settings the app changes itself (from the Settings and About panels).

Kept in data/app_settings.json next to the lessons, so a program update never resets
them. (settings.local.json is for the installer: model, port.)
"""
import json
from pathlib import Path

from app.config import PROJECT_ROOT

PATH = PROJECT_ROOT / "data" / "app_settings.json"

DEFAULTS = {
    # automatic cleanup of old conversations; progress, notes and dictionary always stay
    "cleanup_mode": "off",        # "off" | "lessons" | "days"
    "cleanup_value": 30,          # keep this many lessons / days
    # updates: "auto" downloads and installs at the next start, "notify" only tells,
    # "off" never goes online
    "updates": "notify",
    "last_update_check": "",
}

CHOICES = {
    "cleanup_mode": {"off", "lessons", "days"},
    "updates": {"auto", "notify", "off"},
}


def load(path: Path = PATH) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {**DEFAULTS, **{k: v for k, v in data.items() if k in DEFAULTS}}


def save(changes: dict, path: Path = PATH) -> dict:
    data = load(path)
    for key, value in changes.items():
        if key not in DEFAULTS:
            continue
        if key in CHOICES and value not in CHOICES[key]:
            continue
        if key == "cleanup_value":
            try:
                value = max(1, min(int(value), 3650))
            except (TypeError, ValueError):
                continue
        data[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return data


def run_cleanup(db, keep_session: int | None = None, path: Path = PATH) -> int:
    """Apply the automatic cleanup chosen in Settings. Returns how many messages went."""
    settings = load(path)
    mode, value = settings["cleanup_mode"], int(settings["cleanup_value"])
    if mode == "lessons":
        return db.cleanup_old(keep_lessons=value, keep_session=keep_session)
    if mode == "days":
        return db.cleanup_old(keep_days=value, keep_session=keep_session)
    return 0
