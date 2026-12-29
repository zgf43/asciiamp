"""The little bit of Windows COM needed to talk to system components."""

from __future__ import annotations

import ctypes
import uuid

_NOT_INITIALISED = -2147221008  # CO_E_NOTINITIALIZED


def guid(text: str):
    return (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID(text).bytes_le)


def call(pointer, slot: int, types: tuple = (), *args) -> int:
    """Call a method by its position in the object's method table."""
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))
    method = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *types)
    return method(table.contents[slot])(pointer, *args)


def release(pointer) -> None:
    if pointer:
        call(pointer, 2)


def create(class_id: str, interface_id: str) -> ctypes.c_void_p:
    """Create a system object. Raises OSError if that is not possible."""
    ole = ctypes.OleDLL("ole32")
    pointer = ctypes.c_void_p()
    args = (guid(class_id), None, 1, guid(interface_id), ctypes.byref(pointer))
    try:
        ole.CoCreateInstance(*args)
    except OSError as exc:
        if exc.winerror != _NOT_INITIALISED:
            raise
        ole.CoInitializeEx(None, 2)
        ole.CoCreateInstance(*args)
    return pointer


def take_string(pointer, slot: int, types: tuple = (), *args) -> str | None:
    """Call a method whose last parameter returns a string we have to free."""
    text = ctypes.c_wchar_p()
    if call(pointer, slot, (*types, ctypes.c_void_p), *args, ctypes.addressof(text)):
        return None
    value = text.value
    ctypes.OleDLL("ole32").CoTaskMemFree(text)
    return value


def window_minimized() -> bool:
    """Whether the window that shows this program is minimized."""
    user, kernel = ctypes.windll.user32, ctypes.windll.kernel32
    kernel.GetConsoleWindow.restype = user.GetAncestor.restype = ctypes.c_void_p
    user.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    user.IsIconic.argtypes = [ctypes.c_void_p]
    # Windows Terminal owns an invisible console window; 3 is GA_ROOTOWNER.
    return bool(user.IsIconic(user.GetAncestor(kernel.GetConsoleWindow(), 3)))


def clipboard_text() -> str:
    """The text on the Windows clipboard, or an empty string."""
    user, kernel = ctypes.WinDLL("user32"), ctypes.WinDLL("kernel32")
    user.GetClipboardData.restype = ctypes.c_void_p
    kernel.GlobalLock.argtypes = kernel.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel.GlobalLock.restype = ctypes.c_void_p
    if not user.OpenClipboard(None):
        return ""
    try:
        handle = user.GetClipboardData(13)  # CF_UNICODETEXT
        address = kernel.GlobalLock(handle) if handle else None
        if not address:
            return ""
        text = ctypes.wstring_at(address)
        kernel.GlobalUnlock(handle)
        return text
    finally:
        user.CloseClipboard()