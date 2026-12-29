"""Measures how loud songs are, so that all of them can play equally loud.

The measure is the usual one for music (ITU-R BS.1770, in LUFS): the average
power, with the ear's sensitivity applied and quiet passages left out. A song is
measured once; the result is remembered until its file changes.
"""

from __future__ import annotations

import json
import os
import statistics
import threading
import time
from collections import deque
from collections.abc import Callable, Iterable
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf

TARGET = -14.0  # LUFS, the same as the big streaming services
MAX_GAIN = 4.0  # nearly silent recordings are not blown up beyond this
FIRST_GUESS = 0.6  # for a song that is not measured yet, when none is
SAVE_EVERY = 10  # songs


@lru_cache(8)
def _ear(count: int, rate: int) -> np.ndarray:
    """How strongly each frequency of a block counts (the standard's K filter)."""
    z = np.exp(-2j * np.pi * np.fft.rfftfreq(count))

    def power(b, a):
        return np.abs((b[0] + b[1] * z + b[2] * z**2) / (a[0] + a[1] * z + a[2] * z**2)) ** 2

    k, q = np.tan(np.pi * 1681.974450955533 / rate), 0.7071752369554196
    high = 10 ** (3.999843853973347 / 20)
    band = high**0.4996667741545416
    shelf = power(
        (high + band * k / q + k * k, 2 * (k * k - high), high - band * k / q + k * k),
        (1 + k / q + k * k, 2 * (k * k - 1), 1 - k / q + k * k),
    )
    k, q = np.tan(np.pi * 38.13547087602444 / rate), 0.5003270373238773
    bottom = 1 + k / q + k * k
    cut = power((1, -2, 1), (1, 2 * (k * k - 1) / bottom, (1 - k / q + k * k) / bottom))
    return shelf * cut


def _lufs(power: np.ndarray) -> np.ndarray:
    return -0.691 + 10 * np.log10(power + 1e-12)


def measure(path: Path, check: Callable[[], bool] = lambda: True) -> tuple[float, float] | None:
    """Loudness in LUFS and the highest peak. None if `check` said to stop. Of a
    damaged file, only the part before the damage is measured."""
    powers, peak = [], 0.0
    with sf.SoundFile(str(path)) as file:
        count = max(16, int(file.samplerate * 0.4))
        ear = _ear(count, file.samplerate)
        while True:
            start = time.perf_counter()
            if not check():
                return None
            try:
                data = np.nan_to_num(file.read(count * 5, dtype="float32", always_2d=True))
            except sf.SoundFileError:
                if not powers:
                    raise
                break
            if len(data):
                peak = max(peak, float(np.abs(data).max()))
            blocks = len(data) // count
            if not blocks:
                break
            shaped = data[: blocks * count, :2].reshape(blocks, count, -1)
            spectrum = np.abs(np.fft.rfft(shaped, axis=1)) ** 2 * ear[None, :, None]
            power = 2 * spectrum.sum(axis=(1, 2)) / count**2
            # The player plays mono files on both sides.
            powers.append(power * (2 if data.shape[1] == 1 else 1))
            time.sleep(min(0.05, time.perf_counter() - start))  # music goes first
    power = np.concatenate(powers) if powers else np.zeros(0)
    power = power[_lufs(power) > -70]
    if not len(power):
        return -100.0, peak
    power = power[_lufs(power) > _lufs(power.mean()) - 10]
    return float(_lufs(power.mean())), peak


def gain_for(loudness: float, peak: float) -> float:
    """What to multiply a song by. Never so much that its peaks would distort."""
    if loudness <= -70:
        return 1.0
    return min(10 ** ((TARGET - loudness) / 20), MAX_GAIN, 1 / max(peak, 0.01))


class Leveler:
    """Measures songs in the background and knows their gains."""

    def __init__(self, paths: Iterable[Path] = (), file: Path | None = None) -> None:
        base = os.environ.get("LOCALAPPDATA") or Path.home()
        self._file = file or Path(base, "asciiamp", "loudness.json")
        self._saved = self._read()
        self._gains: dict[Path, float] = {}
        self._waiting = deque(paths)
        self._urgent: Path | None = None
        self._dropped: set[Path] = set()
        self._reading = threading.Lock()  # held while a song's file is open
        self._wake = threading.Event()
        self._closing = False
        self._thread = threading.Thread(target=self._work, name="loudness", daemon=True)
        self._thread.start()

    def gain(self, path: Path) -> float | None:
        """None while the song has not been measured."""
        if path in self._gains:
            return self._gains[path]
        try:
            size, changed, loudness, peak = self._saved[str(path)]
            info = path.stat()
            if (size, changed) != (info.st_size, info.st_mtime_ns):
                return None
            self._gains[path] = gain = gain_for(float(loudness), float(peak))
        except (KeyError, OSError, TypeError, ValueError):
            return None
        return gain

    def guess(self) -> float:
        """For a song that is still being measured: like the others."""
        gains = list(self._gains.values())
        return statistics.median(gains) if gains else FIRST_GUESS

    def hurry(self, path: Path) -> None:
        """Measure this one next; also for songs that are new."""
        self._dropped.discard(path)
        self._urgent = path
        self._wake.set()

    def drop(self, path: Path) -> None:
        """Let go of a file, because it is about to be deleted."""
        self._dropped.add(path)
        with self._reading:
            pass

    def close(self) -> None:
        self._closing = True
        self._wake.set()
        self._thread.join(3)

    def _work(self) -> None:
        unsaved = 0
        while not self._closing:
            path, self._urgent = self._urgent, None
            if path is None and self._waiting:
                path = self._waiting.popleft()
            if path is not None:
                unsaved += self._learn(path)
            if unsaved and (unsaved >= SAVE_EVERY or path is None):
                self._save()
                unsaved = 0
            if path is None:
                self._wake.wait(1)
                self._wake.clear()
        if unsaved:
            self._save()

    def _learn(self, path: Path) -> bool:
        if self.gain(path) is not None:
            return False
        with self._reading:
            interrupted = False

            def go_on() -> bool:
                nonlocal interrupted
                waits = self._urgent is not None and self._urgent != path
                interrupted = waits and path not in self._dropped
                return not (self._closing or waits or path in self._dropped)

            try:
                info = path.stat()
                found = measure(path, go_on)
            except Exception:  # a broken file; `guess` is used if it plays at all
                return False
        if found is None:
            if interrupted:
                self._waiting.append(path)
            return False
        self._saved[str(path)] = [info.st_size, info.st_mtime_ns, *found]
        self._gains[path] = gain_for(*found)
        return True

    def _read(self) -> dict:
        try:
            saved = json.loads(self._file.read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return saved if isinstance(saved, dict) else {}

    def _save(self) -> None:
        new = self._file.with_name(f"loudness-{os.getpid()}.tmp")
        try:
            self._file.parent.mkdir(parents=True, exist_ok=True)
            new.write_text(json.dumps(self._saved), "utf-8")
            new.replace(self._file)
        except OSError:
            pass  # they are measured again next time
