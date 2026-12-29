"""Choosing the music folder, and remembering it for next time."""

from __future__ import annotations

import ctypes
from pathlib import Path

from . import com, settings

_DIALOG = "DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7"  # CLSID_FileOpenDialog
_IDIALOG = "D57C7288-D4AD-4768-BE02-9D969532D960"  # IID_IFileOpenDialog
_ISHELLITEM = "43826D1E-E718-42EE-BC55-A1E261C37BFE"
_PICK_FOLDERS = 0x20 | 0x40  # FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM
_FILE_PATH = -2147123200  # SIGDN_FILESYSPATH

DIALOG_TITLE = "Choose your music folder"


def remembered_folder() -> Path | None:
    try:
        folder = Path(settings.read()["folder"])
        return folder if folder.is_dir() else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def remember_folder(folder: Path) -> None:
    # If it cannot be saved, that is not worth bothering the user about.
    settings.save("folder", str(folder.resolve()))


def choose_folder(start: Path | None = None, owner: int | None = None) -> Path | None:
    """Show the Windows folder dialog. Returns None if the user cancels."""
    dialog = com.create(_DIALOG, _IDIALOG)
    item, result = ctypes.c_void_p(), ctypes.c_void_p()
    try:
        com.call(dialog, 9, (ctypes.c_uint,), _PICK_FOLDERS)  # SetOptions
        com.call(dialog, 17, (ctypes.c_wchar_p,), DIALOG_TITLE)  # SetTitle
        start = start or Path.home() / "Music"
        if start.is_dir():
            ctypes.windll.shell32.SHCreateItemFromParsingName(
                ctypes.c_wchar_p(str(start)), None, com.guid(_ISHELLITEM),
                ctypes.byref(item),
            )
            if item:
                com.call(dialog, 12, (ctypes.c_void_p,), item)  # SetFolder
        if com.call(dialog, 3, (ctypes.c_void_p,), owner) != 0:  # Show
            return None
        if com.call(dialog, 20, (ctypes.c_void_p,), ctypes.addressof(result)) != 0:
            return None
        path = com.take_string(result, 5, (ctypes.c_int,), _FILE_PATH)
        return Path(path) if path else None
    finally:
        for pointer in (result, item, dialog):
            com.release(pointer)


def front_window() -> int | None:
    """The window the user is looking at, so the dialog opens on top of it."""
    get = ctypes.windll.user32.GetForegroundWindow
    get.restype = ctypes.c_void_p
    return get()


def show_message(text: str) -> None:
    show = ctypes.windll.user32.MessageBoxW
    show.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint]
    show(front_window(), text, "asciiamp", 0x40)
