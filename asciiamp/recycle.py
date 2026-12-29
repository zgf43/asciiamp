"""Moves files to the Windows Recycle Bin, and never deletes them for good."""

from __future__ import annotations

import ctypes
import os
import threading
from pathlib import Path

from . import com

_FILE_OPERATION = "3AD05575-8857-4850-9277-11B85BDB8E09"  # CLSID_FileOperation
_IFILE_OPERATION = "947AAB5F-0A5C-4C13-B4D6-4BF7836FC9F8"
_ISHELLITEM = "43826D1E-E718-42EE-BC55-A1E261C37BFE"
# Allow undo, recycle on delete, and no windows: we ask and explain ourselves.
_FLAGS = 0x40 | 0x80000 | 0x4 | 0x10 | 0x400
_TO_THE_BIN = 0x80  # TSF_DELETE_RECYCLE_IF_POSSIBLE
_ABORT = -2147467260  # E_ABORT

_POINTER = ctypes.c_void_p


def _method(function, *types, result=ctypes.c_long):
    return ctypes.WINFUNCTYPE(result, _POINTER, *types)(function)


def _query(this, _interface, out) -> int:
    out[0] = this
    return 0


def _before_delete(_this, flags, _item) -> int:
    """Windows asks before each file. Without a Recycle Bin (USB sticks, network
    drives, bin turned off) it would delete for good, so then we say no."""
    return 0 if flags & _TO_THE_BIN else _ABORT


def _ignore(count: int):
    return _method(lambda *_: 0, *[_POINTER] * count)


# An IFileOperationProgressSink, as a COM method table. Only one method matters.
_METHODS = [
    _method(_query, _POINTER, ctypes.POINTER(_POINTER)),
    _method(lambda _: 1, result=ctypes.c_ulong),  # AddRef; this object is never freed
    _method(lambda _: 1, result=ctypes.c_ulong),  # Release
    *map(_ignore, (0, 1, 3, 5, 4, 6, 4, 6)),  # start, finish, rename, move, copy
    _method(_before_delete, ctypes.c_uint, _POINTER),
    *map(_ignore, (4, 3, 7, 2, 0, 0, 0)),  # deleted, new, progress, timer
]
_TABLE = (_POINTER * len(_METHODS))(*[ctypes.cast(m, _POINTER) for m in _METHODS])
_SINK = (_POINTER * 1)(ctypes.addressof(_TABLE))


def recycle(path: Path) -> None:
    """Move a file to the Recycle Bin. Raises OSError, and leaves the file alone,
    if that is not possible. A file that is already gone is fine."""
    path = Path(os.path.abspath(path))
    if not path.exists():
        return
    # In a thread of its own, because Windows wants a certain COM mode for this.
    thread = threading.Thread(target=_recycle, args=(path,), name="recycle")
    thread.start()
    thread.join()
    if path.exists():
        raise OSError("it is in use, protected, or this drive has no Recycle Bin")


def _recycle(path: Path) -> None:
    ole = ctypes.OleDLL("ole32")
    operation, item = _POINTER(), _POINTER()
    try:
        ole.CoInitializeEx(None, 2)
        operation = com.create(_FILE_OPERATION, _IFILE_OPERATION)
        com.call(operation, 5, (ctypes.c_uint,), _FLAGS)  # SetOperationFlags
        ctypes.OleDLL("shell32").SHCreateItemFromParsingName(
            ctypes.c_wchar_p(str(path)), None, com.guid(_ISHELLITEM), ctypes.byref(item)
        )
        sink = ctypes.addressof(_SINK)
        if com.call(operation, 18, (_POINTER, _POINTER), item, sink) == 0:  # DeleteItem
            com.call(operation, 21)  # PerformOperations
    except OSError:
        pass  # the caller sees that the file is still there
    finally:
        for pointer in (item, operation):
            com.release(pointer)
        ole.CoUninitialize()
