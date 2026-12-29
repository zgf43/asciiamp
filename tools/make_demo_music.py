"""Writes a few short, original demo tunes (plus deliberately bad files).

Usage: python tools/make_demo_music.py [folder]
"""

from __future__ import annotations

import sys
from pathlib import Path

import mutagen
import numpy as np
import soundfile as sf
from mutagen.id3 import TIT2, TPE1


def note(midi: float, seconds: float, rate: int, bright: float) -> np.ndarray:
    t = np.arange(int(seconds * rate)) / rate
    freq = 440 * 2 ** ((midi - 69) / 12)
    wave = sum(bright**k * np.sin(2 * np.pi * freq * (k + 1) * t) for k in range(6))
    return wave * np.exp(-3.5 * t / seconds) * np.minimum(1, t * 200)


def tune(seconds: float, rate: int, root: int, beat: float, seed: int) -> np.ndarray:
    """A small looped arrangement: kick, bass, arpeggio and hi-hat, in stereo."""
    rng = np.random.default_rng(seed)
    total = int(seconds * rate)
    out = np.zeros((total + rate * 2, 2))

    def add(at: float, sound: np.ndarray, left: float, right: float) -> None:
        start = int(at * rate)
        out[start : start + len(sound), 0] += sound * left
        out[start : start + len(sound), 1] += sound * right

    chords = [(0, 3, 7, 10), (-4, 0, 3, 7), (-7, -4, 0, 5), (-2, 2, 5, 8)]
    t = np.arange(int(0.25 * rate)) / rate
    kick = np.sin(2 * np.pi * (45 * t + 6 * (1 - np.exp(-30 * t)))) * np.exp(-14 * t)
    for step in range(int(seconds / (beat / 2))):
        at = step * beat / 2
        chord = chords[(step // 8) % 4]
        if step % 2 == 0:
            add(at, kick, 0.55, 0.55)
            add(at, note(root - 24 + chord[0], beat, rate, 0.4), 0.22, 0.22)
        pan = rng.uniform(0.2, 0.8)
        pitch = root + chord[rng.integers(4)] + 12 * rng.integers(2)
        add(at, note(pitch, beat * 1.5, rate, 0.55), 0.2 * pan, 0.2 * (1 - pan))
        hat = rng.normal(size=int(0.04 * rate)) * np.linspace(1, 0, int(0.04 * rate))
        add(at, hat, 0.05, 0.05)
    out = out[:total]
    fade = int(0.5 * rate)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None]
    return (out / np.abs(out).max() * 0.7).astype(np.float32)


def tag(path: Path, title: str, artist: str) -> None:
    info = mutagen.File(path, easy=True)
    if info.tags is None:
        info.add_tags()
    if path.suffix == ".wav":
        info.tags.add(TIT2(encoding=3, text=title))
        info.tags.add(TPE1(encoding=3, text=artist))
    else:
        info["title"], info["artist"] = title, artist
    info.save()


def build(folder: Path, seconds: float = 30.0) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    songs = [
        ("01.mp3", 44100, 57, 0.50, "Neon Backspace", "The Carriage Returns"),
        ("02.flac", 48000, 60, 0.42, "Tilde Pool", "Escape Sequence"),
        ("03.ogg", 44100, 55, 0.60, "Slow Cursor", "The Carriage Returns"),
        ("04.wav", 22050, 62, 0.36, "Pipe Dream", "Null & Void"),
    ]
    for seed, (name, rate, root, beat, title, artist) in enumerate(songs):
        path = folder / name
        # libsndfile's OGG encoder can overflow the stack on one huge write.
        audio = tune(seconds, rate, root, beat, seed)
        with sf.SoundFile(path, "w", rate, 2) as out:
            for at in range(0, len(audio), 4096):
                out.write(audio[at : at + 4096])
        tag(path, title, artist)

    # No tags, and only one channel.
    mono = tune(min(seconds, 12.0), 44100, 64, 0.45, 9).mean(axis=1)
    sf.write(folder / "05 untagged mono.wav", mono, 44100)

    # Files that must not crash the player.
    (folder / "06 broken.mp3").write_bytes(b"this is not music " * 500)
    (folder / "07 empty.flac").write_bytes(b"")
    whole = (folder / "02.flac").read_bytes()
    (folder / "08 cut short.flac").write_bytes(whole[: len(whole) // 3])


if __name__ == "__main__":
    target = Path(sys.argv[1] if len(sys.argv) > 1 else "demo_music")
    build(target)
    print(f"Demo music written to {target.resolve()}")
