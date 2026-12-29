"""Runs another program in the background, in a way that can always be stopped.

yt-dlp starts helpers of its own (ffmpeg, Deno). A Windows "job" holds them all
together: ending the job ends every one of them, and Windows does that by itself
if the player is closed or crashes.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import tempfile
import threading
from collections.abc import Callable
from ctypes import wintypes

_KILL_ON_CLOSE = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
_EXTENDED_LIMITS = 9  # JobObjectExtendedLimitInformation


class Cancelled(Exception):
    """The task was cancelled while it was running."""


class _Limits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION"""

    _fields_ = [
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", wintypes.DWORD),
        ("min_working_set", ctypes.c_size_t),
        ("max_working_set", ctypes.c_size_t),
        ("active_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority", wintypes.DWORD),
        ("scheduling", wintypes.DWORD),
        ("io_counters", ctypes.c_uint64 * 6),
        ("memory", ctypes.c_size_t * 4),
    ]


class _Job:
    def __init__(self, process: subprocess.Popen) -> None:
        self._process = process
        self._handle = None
        if sys.platform != "win32":
            return
        self._kernel = ctypes.WinDLL("kernel32")
        self._kernel.CreateJobObjectW.restype = wintypes.HANDLE
        self._handle = wintypes.HANDLE(self._kernel.CreateJobObjectW(None, None))
        limits = _Limits(flags=_KILL_ON_CLOSE)
        self._kernel.SetInformationJobObject(
            self._handle, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        self._kernel.AssignProcessToJobObject(
            self._handle, wintypes.HANDLE(int(process._handle))
        )

    def end(self) -> None:
        """Stop whatever is still running."""
        if self._handle:
            self._kernel.CloseHandle(self._handle)
            self._handle = None
        if self._process.poll() is None:
            self._process.kill()


class Task:
    """Something that runs in a thread and can be cancelled from another one."""

    def __init__(self) -> None:
        self.cancelled = False
        self._job: _Job | None = None
        self._lock = threading.Lock()

    def cancel(self) -> None:
        with self._lock:
            self.cancelled = True
            if self._job is not None:
                self._job.end()

    def check(self) -> None:
        if self.cancelled:
            raise Cancelled

    def run(
        self, command: list[str], on_line: Callable[[str], None]
    ) -> tuple[int, str]:
        """Run a program, passing on each line it prints.

        Returns its exit code and what it wrote to the error output.
        """
        flags = 0
        if sys.platform == "win32":
            # Below normal, so that music and picture always go first.
            flags = (
                subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS
            )
        with tempfile.TemporaryFile() as errors:
            with self._lock:
                self.check()
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=errors,
                    creationflags=flags,
                )
                self._job = _Job(process)
            try:
                with process.stdout:
                    for line in process.stdout:
                        on_line(line.decode("utf-8", "replace").rstrip("\r\n"))
                code = process.wait()
            finally:
                with self._lock:
                    self._job.end()
                    self._job = None
                process.wait()
            self.check()
            errors.seek(0)
            return code, errors.read().decode("utf-8", "replace")
