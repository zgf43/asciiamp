"""Hears what this computer is playing, for the standalone visualizer.

Windows lets a program read back what goes to the sound output ("loopback").
That works for every app and never touches the microphone. Only the last moment
is kept, in memory. PortAudio cannot do this, so it talks to Windows directly.
"""

from __future__ import annotations

import ctypes
import struct
import threading
import time

import numpy as np

from . import com
from .devices import default_output, default_output_id

RATE = 48000  # Windows converts whatever the output uses to this
KEEP = 1 << 15  # frames; more than any picture asks for, however late
MOST_LATE = 500  # ms
CHECK_SECONDS = 1  # how often to look for another output
QUIET_SECONDS = 1  # silence for this long means that the music has stopped
QUIET = 1e-4  # about -80 dB
# Windows hands over the sound after the volume of each app. Quiet listening
# should still give a lively picture, so it is brought back to a usual level.
LEVEL = 0.7
SOFTEST = 0.002  # sound below this stays quiet, so that noise is not blown up
FORGET_SECONDS = 10  # until the loudest moment counts half
STALE_SECONDS = 0.1  # Windows sends nothing at all while nothing plays

_AUDIO_CLIENT = "1CB9AD4C-DBFA-4C32-B178-C2F568A703B2"  # IID_IAudioClient
_CAPTURE_CLIENT = "C8ADBD64-E71E-48A0-A4DE-185C395CD317"  # IID_IAudioCaptureClient
# WAVEFORMATEX: 32-bit float, stereo
_FORMAT = struct.pack("<HHIIHHH", 3, 2, RATE, RATE * 8, 8, 32, 0)
_FLAGS = 0x00020000 | 0x80000000 | 0x08000000  # loopback, convert, in good quality
_SILENT = 2  # AUDCLNT_BUFFERFLAGS_SILENT
_POINTER = ctypes.c_void_p


def _check(result: int) -> None:
    if result < 0:
        raise OSError(f"Windows sound error {result & 0xFFFFFFFF:#x}")


class Loopback:
    """The sound going to the default output. Raises OSError if that is impossible."""

    def __init__(self) -> None:
        self._client, self._capture = _POINTER(), _POINTER()
        device = default_output()
        if device is None:
            raise OSError("no sound output")
        try:
            # IMMDevice::Activate
            types = (_POINTER, ctypes.c_uint, _POINTER, _POINTER)
            _check(com.call(device, 3, types, com.guid(_AUDIO_CLIENT), 1, None,
                            ctypes.addressof(self._client)))  # fmt: skip
            # Initialize: shared, with room for one second
            types = (ctypes.c_int, ctypes.c_uint, ctypes.c_int64, ctypes.c_int64,
                     ctypes.c_char_p, _POINTER)  # fmt: skip
            _check(com.call(self._client, 3, types, 0, _FLAGS, 10_000_000, 0, _FORMAT, None))
            # GetService, then Start
            _check(com.call(self._client, 14, (_POINTER, _POINTER),
                            com.guid(_CAPTURE_CLIENT), ctypes.addressof(self._capture)))  # fmt: skip
            _check(com.call(self._client, 10))
        except OSError:
            self.close()
            raise
        finally:
            com.release(device)

    def read(self) -> list[np.ndarray]:
        """Everything that was played since the last call, as mono blocks."""
        blocks = []
        data, frames, flags = _POINTER(), ctypes.c_uint(), ctypes.c_uint()
        types = (_POINTER,) * 5
        where = [ctypes.addressof(x) for x in (data, frames, flags)]
        while True:
            _check(com.call(self._capture, 3, types, *where, None, None))  # GetBuffer
            count = frames.value
            if not count:
                return blocks
            if flags.value & _SILENT:
                blocks.append(np.zeros(count, np.float32))
            else:
                raw = (ctypes.c_float * (count * 2)).from_address(data.value)
                blocks.append(np.frombuffer(raw, np.float32).reshape(-1, 2).mean(axis=1))
            _check(com.call(self._capture, 4, (ctypes.c_uint,), count))  # ReleaseBuffer

    def close(self) -> None:
        for pointer in (self._capture, self._client):
            com.release(pointer)
            pointer.value = None


class Listener:
    """Stands in for the engine of the player: it feeds the same visualizer.

    There is no thread. The visualizer asks for sound 30 times a second, and
    Windows keeps the sound in between.
    """

    samplerate = RATE

    def __init__(self, source=Loopback, output=default_output_id, clock=time.monotonic) -> None:
        self._open, self._output, self._clock = source, output, clock
        self._source = None
        self._output_id: str | None = None
        # How much later the picture is shown, in ms, for every output. Bluetooth
        # headphones play the sound late, and Windows does not say how late.
        self.delays: dict[str, int] = {}
        self._check_at = float("-inf")
        self._kept = np.zeros(KEEP, np.float32)
        self._loudest = SOFTEST
        self._last_block = self._last_loud = float("-inf")

    @property
    def connected(self) -> bool:
        return self._source is not None

    @property
    def playing(self) -> bool:
        self._listen()
        return self._clock() - self._last_loud < QUIET_SECONDS

    def recent(self, count: int) -> np.ndarray:
        """The `count` samples that are heard right now, at a usual level."""
        self._listen()
        late, waited = self.delay / 1000, self._clock() - self._last_block
        if waited > STALE_SECONDS:
            late -= waited  # nothing new comes in, but the rest is still to be heard
            if late <= 0:
                return np.zeros(count, np.float32)
        end = KEEP - int(late * RATE)
        return self._kept[end - count : end] * (LEVEL / self._loudest)

    @property
    def delay(self) -> int:
        return self.delays.get(self._output_id or "", 0)

    def shift(self, ms: int) -> None:
        """Show the picture later, or earlier again, on the output in use."""
        if self._output_id is not None:
            self.delays[self._output_id] = max(0, min(MOST_LATE, self.delay + ms))

    def close(self) -> None:
        source, self._source = self._source, None
        if source is not None:
            source.close()

    def _listen(self) -> None:
        now = self._clock()
        if now >= self._check_at:
            self._check_at = now + CHECK_SECONDS
            self._follow_output()
        if self._source is None:
            return
        try:
            blocks = self._source.read()
        except OSError:  # unplugged, or taken over by an app; try again soon
            self.close()
            return
        if not blocks:
            return
        new = np.concatenate(blocks)[-KEEP:]
        self._kept = np.concatenate([self._kept[len(new) :], new])
        peak = float(np.abs(new).max())
        faded = self._loudest * 0.5 ** ((now - self._last_block) / FORGET_SECONDS)
        self._loudest = max(peak, faded, SOFTEST)
        self._last_block = now
        if peak > QUIET:
            self._last_loud = now

    def _follow_output(self) -> None:
        output = self._output()
        if self._source is not None and output == self._output_id:
            return
        self.close()
        self._output_id = output
        if output is None:
            return
        try:
            self._source = self._open()
        except OSError:
            pass  # tried again at the next check


class Song:
    """The title and artist that the playing app shares with Windows, if it does."""

    def __init__(self) -> None:
        self.title = self.artist = ""
        self._closed = threading.Event()
        threading.Thread(target=self._run, name="song", daemon=True).start()

    def close(self) -> None:
        self._closed.set()

    def _run(self) -> None:
        try:
            from winrt.runtime import ApartmentType, init_apartment

            init_apartment(ApartmentType.MULTI_THREADED)
            import winrt.windows.foundation  # noqa: F401  (needed by the others)
            import winrt.windows.foundation.collections  # noqa: F401
            from winrt.windows.media.control import (
                GlobalSystemMediaTransportControlsSessionManager as Manager,
                GlobalSystemMediaTransportControlsSessionPlaybackStatus as Status,
            )

            manager = Manager.request_async().get()
        except Exception:  # an unusual Windows; the picture works without
            return
        while not self._closed.wait(CHECK_SECONDS):
            try:
                sessions = [manager.get_current_session(), *manager.get_sessions()]
                playing = (s for s in sessions if s is not None
                           and s.get_playback_info().playback_status == Status.PLAYING)  # fmt: skip
                session = next(playing, None)
                about = session and session.try_get_media_properties_async().get()
                self.title, self.artist = (about.title, about.artist) if about else ("", "")
            except Exception:  # the app was closed at this very moment
                self.title = self.artist = ""
