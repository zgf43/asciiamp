"""The small file that remembers things for next time."""

from __future__ import annotations

import json
import os
from pathlib import Path


def settings_file() -> Path:
    base = os.environ.get("APPDATA") or Path.home()
    return Path(base, "asciiamp", "settings.json")


def read() -> dict:
    """Everything that was saved. Empty if there is nothing, or it is damaged."""
    try:
        return _load()
    except OSError:
        return {}


def _load() -> dict:
    """As read, but raises OSError if the file is there and cannot be read now."""
    try:
        saved = json.loads(settings_file().read_text("utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def save(name: str, value) -> bool:
    """Save one setting and keep the others. False if that is not possible."""
    file = settings_file()
    new = file.with_name(f"settings-{os.getpid()}.tmp")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        new.write_text(json.dumps({**_load(), name: value}, indent=2), "utf-8")
        new.replace(file)  # at once, so the file is never half written
    except OSError:
        return False
    return True
