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
    try:
        return write_json(settings_file(), {**_load(), name: value})
    except OSError:
        return False


def write_json(file: Path, data: dict) -> bool:
    """Replace a file at once, so that it is never half written."""
    new = file.with_name(f"{file.stem}-{os.getpid()}.tmp")
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        new.write_text(json.dumps(data, indent=2), "utf-8")
        new.replace(file)
    except OSError:
        return False
    return True
