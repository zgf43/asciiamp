"""Plays through the real sound card, muted, while the computer's Python is busy.

Reports dropouts and whether playback keeps time.
Usage: python tools/stress_playback.py <folder> [seconds]
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from asciiamp.engine import AudioEngine  # noqa: E402


def busy(stop: threading.Event) -> None:
    """Competes with the audio callback for Python time, like a heavy UI."""
    while not stop.is_set():
        sum(i * i for i in range(20000))
        time.sleep(0.002)


def run(folder: Path, seconds: float) -> bool:
    engine = AudioEngine()
    engine.volume = 0.0
    ok = True
    stop = threading.Event()
    for name in ("01.mp3", "02.flac", "03.ogg", "04.wav"):
        engine.load(folder / name)
        engine.play()
        if name == "01.mp3":
            stream = engine._stream
            print(f"output latency {stream.latency * 1000:.0f} ms")
            for _ in range(2):
                threading.Thread(target=busy, args=(stop,), daemon=True).start()
        time.sleep(1.0)
        before, start, first = engine.underruns, time.perf_counter(), engine.position
        time.sleep(seconds)
        played = engine.position - first
        elapsed = time.perf_counter() - start
        drops = engine.underruns - before
        good = drops == 0 and abs(played - elapsed) < 0.1
        ok &= good
        print(
            f"{'ok  ' if good else 'FAIL'} {name:8} {engine.samplerate} Hz  "
            f"played {played:.2f}s in {elapsed:.2f}s  dropouts {drops}"
        )
    # Rapid jumping must not kill the stream.
    for step in range(40):
        engine.seek(step % 20)
        time.sleep(0.02)
    time.sleep(0.3)
    alive = engine._stream.active and engine.position > 0
    print(f"{'ok  ' if alive else 'FAIL'} stream alive after 40 quick seeks")
    stop.set()
    engine.close()
    return ok and alive


if __name__ == "__main__":
    length = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0
    raise SystemExit(0 if run(Path(sys.argv[1]), length) else 1)
