"""Entry point, for the command line and for the packaged app.

With a folder as argument it plays that folder. Without one, as when the app is
double-clicked, it uses the folder from last time or asks for one.
"""

from __future__ import annotations

import ctypes
import sys
import traceback
from pathlib import Path

from asciiamp import __version__
from asciiamp.folders import (
    choose_folder,
    front_window,
    remember_folder,
    remembered_folder,
    show_message,
)
from asciiamp.library import find_tracks, problem_with


def play(folder: Path) -> tuple[int, Path | None]:
    """Run the player. Returns the exit code and the folder to play next, if any."""
    try:
        # Loading the sound library already talks to the Windows sound system.
        from asciiamp.engine import AudioEngine
        from asciiamp.loudness import Leveler
        from asciiamp.mediakeys import MediaKeys
        from asciiamp.player import Player
        from asciiamp.ui import AsciiAmp
        from asciiamp.updates import install
    except Exception as exc:
        print(f"The sound system could not be started.\n{exc}")
        print("Check that the Windows Audio service is running.")
        return 1, None

    tracks, skipped = find_tracks(folder)
    note = f"{skipped} files in unsupported formats were left out" if skipped else ""
    engine = AudioEngine()
    leveler, keys = Leveler(track.path for track in tracks), MediaKeys()
    try:
        app = AsciiAmp(Player(tracks, engine, leveler), note, folder, keys)
        next_folder = app.run()
    finally:
        engine.close()
        keys.close()
        leveler.close()
    if app.new_program is not None:
        try:
            install(app.new_program)
        except OSError as exc:
            show_message(f"The update could not be installed, so nothing changed.\n\n{exc}")
            return 0, folder
    return app.return_code or 0, next_folder


def run(folder: Path | None) -> int:
    """Play folders until the user quits. None means: ask for one."""
    while True:
        if folder is None:
            folder = choose_folder(owner=front_window())
            if folder is None:
                return 0
        if problem := problem_with(folder):
            show_message(problem)
            folder = None
            continue
        remember_folder(folder)
        code, folder = play(folder)
        if folder is None:
            return code


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--version"]:  # an update asks this, to see whether it runs
        print(f"asciiamp {__version__}")
        return 0
    if len(args) > 1 or args[:1] in (["-h"], ["--help"]):
        print("Usage: asciiamp [music folder]")
        return 0 if args[0] in ("-h", "--help") else 2
    if sys.platform == "win32":
        ctypes.windll.kernel32.SetConsoleTitleW("asciiamp")
    if not args:
        return run(remembered_folder())
    folder = Path(args[0]).expanduser()
    if problem := problem_with(folder):
        print(problem)
        return 2
    return run(folder)


def main_app(start=None) -> int:
    """As main, but keeps the window open after a crash, so it can be read."""
    try:
        code = (start or main)()
    except Exception:
        traceback.print_exc()
        code = 1
    if code:
        input("\nPress Enter to close.")
    return code


if __name__ == "__main__":
    raise SystemExit(main_app() if getattr(sys, "frozen", False) else main())
