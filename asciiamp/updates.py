"""Finds a newer version of the app on GitHub, and puts it in place of this one.

A running program cannot be overwritten, but it can be renamed. So the new one is
saved and tried beside it, and they change places when the app has closed.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .downloads import receive
from .process import Cancelled, Task

LATEST = "https://api.github.com/repos/zgf43/asciiamp/releases/latest"
FILES = "https://github.com/zgf43/asciiamp/releases/download/"
PLAYER = "asciiamp.exe"
VISUALIZER = "asciiamp-visualizer.exe"


@dataclass
class Release:
    program: str
    version: str
    hash: str
    megabytes: int


def packaged() -> bool:
    """False when it runs with Python, where there is no program to replace."""
    return getattr(sys, "frozen", False)


def _beside(ending: str) -> Path:
    return Path(sys.executable).with_suffix(ending)


def _open(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "asciiamp"})
    return urllib.request.urlopen(request, timeout=15)


def _numbers(version: str) -> list[int]:
    return [int(part) for part in version.split(".")]


def newer(program: str) -> Release | None:
    """The latest release of the program, if it is newer than this. Raises whatever goes wrong."""
    with _open(LATEST) as reply:
        latest = json.load(reply)
    version = latest["tag_name"].removeprefix("v")
    if _numbers(version) <= _numbers(__version__):
        return None
    asset = next(a for a in latest["assets"] if a["name"] == program)
    kind, _, digest = asset["digest"].partition(":")
    if kind != "sha256":
        raise ValueError("the release has no checksum")
    return Release(program, version, digest, round(asset["size"] / 1e6))


class Update:
    """Fetches a release and tries it, from the moment this is created."""

    def __init__(self, release: Release) -> None:
        self.message = "Starting..."
        self.program: Path | None = None  # the new version, once it is ready
        self._release = release
        self._task = Task()
        threading.Thread(target=self._run, name="update", daemon=True).start()

    def cancel(self) -> None:
        self._task.cancel()

    def _report(self, text: str) -> None:
        self.message = text

    def _run(self) -> None:
        new, version = _beside(".update.exe"), self._release.version
        try:
            with _open(f"{FILES}v{version}/{self._release.program}") as reply:
                receive(reply, new, self._release.hash, self._task, self._report, version)
            self.message = "Checking that it runs on this PC"
            _start_fresh()
            said: list[str] = []
            code, _ = self._task.run([str(new), "--version"], said.append)
            if code or said != [f"asciiamp {version}"]:
                raise ValueError("the new version does not run on this PC")
            self.program = new
        except Cancelled:
            pass
        except Exception as exc:
            self.message = f"Not updated: {exc}"
        if self.program is None:
            _remove(new)


def _start_fresh() -> None:
    # Otherwise the new program would use the unpacked files of this one.
    os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"


def install(program: Path) -> None:
    """Change places with the new program and start it, in a window of its own.

    Raises OSError if that fails; this version is then back in its place.
    """
    here, old = Path(sys.executable), _beside(".exe.old")
    os.replace(here, old)
    try:
        os.replace(program, here)
        _start_fresh()
        # This window may close together with this program.
        subprocess.Popen([str(here)], creationflags=subprocess.CREATE_NEW_CONSOLE)
    except OSError:
        os.replace(old, here)
        raise


def _remove(file: Path) -> bool:
    try:
        file.unlink(missing_ok=True)
    except OSError:
        return False
    return True


def tidy() -> None:
    """Remove what an update left behind. The old version may still be closing."""
    _remove(_beside(".update.exe"))
    _remove(_beside(".update.new"))
    for _ in range(20):
        if _remove(_beside(".exe.old")):
            return
        time.sleep(0.5)
