"""Checks that every song in a folder opens, seeks and decodes. Read-only, silent.

Usage: python tools/check_library.py <folder>
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from asciiamp.engine import AudioEngine, TrackError, quiet_decoder  # noqa: E402
from asciiamp.library import scan  # noqa: E402


def sound_at(engine: AudioEngine, seconds: float) -> bool:
    """Decode about half a second from here and see whether audio arrives."""
    engine.seek(seconds)
    out = np.empty((2048, 2), np.float32)
    deadline = time.monotonic() + 3
    frames = 0
    while frames < engine.samplerate / 2 and time.monotonic() < deadline:
        if engine.ended:
            break
        if engine._chunks or engine._cur:
            engine.render(out)
            frames += len(out)
        else:
            time.sleep(0.001)
    return frames >= engine.samplerate / 2


def main() -> int:
    start = time.perf_counter()
    tracks, skipped = scan(Path(sys.argv[1]))
    print(f"{len(tracks)} songs, {skipped} unsupported, "
          f"scanned in {time.perf_counter() - start:.2f}s")
    engine = AudioEngine(open_device=False)
    problems, load_times, seek_times = [], [], []
    with quiet_decoder():
        for track in tracks:
            start = time.perf_counter()
            try:
                engine.load(track.path)
            except TrackError as exc:
                problems.append((track.path.name, str(exc)))
                continue
            load_times.append(time.perf_counter() - start)
            engine.play()
            for part in (0.0, 0.5, 0.9):
                start = time.perf_counter()
                if not sound_at(engine, engine.duration * part):
                    problems.append((track.path.name, f"no audio at {part:.0%}"))
                seek_times.append(time.perf_counter() - start)
            if track.duration and abs(track.duration - engine.duration) > 1:
                problems.append((track.path.name, "length differs from its tags"))
    engine.close()
    if load_times:
        print(f"slowest open {max(load_times) * 1000:.0f} ms, "
              f"slowest seek + 0.5 s of audio {max(seek_times) * 1000:.0f} ms")
    print(f"unknown artist:{sum(t.artist == 'Unknown artist' for t in tracks)}")
    print(f"problems: {len(problems)}")
    for name, reason in problems[:10]:
        print(f"  {name}: {reason}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
