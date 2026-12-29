"""Damaged files, and sound outputs that come and go (simulated)."""

import sys
import time

import numpy as np
import pytest
import soundfile as sf

from asciiamp import engine as engine_module
from asciiamp.devices import default_output_id
from asciiamp.engine import AudioDeviceError, AudioEngine
from asciiamp.library import scan
from asciiamp.player import Player

# ---------------------------------------------------------------- damage


@pytest.mark.parametrize("suffix, least", [(".flac", 0.8), (".ogg", 0.8), (".wav", 0.95)])
def test_playback_continues_after_a_damaged_part(engine, tmp_path, suffix, least):
    rng = np.random.default_rng(1)
    path = tmp_path / f"damaged{suffix}"
    with sf.SoundFile(path, "w", 44100, 2) as out:
        for _ in range(220):  # about 20 seconds
            out.write(rng.normal(0, 0.1, (4096, 2)))
    data = bytearray(path.read_bytes())
    start, size = len(data) // 3, len(data) // 20
    data[start : start + size] = rng.integers(0, 256, size, np.uint8).tobytes()
    path.write_bytes(data)

    engine.load(path)
    engine.play()
    audio = engine.pull_to_end()
    assert len(audio) / 44100 > least * engine.duration
    assert np.abs(audio).max() <= 1
    engine.seek(engine.duration * 0.8)  # the file still works afterwards
    assert engine.pull(8192).any()


def test_a_file_that_is_cut_short_ends_soon(engine, music):
    engine.load(music / "08 cut short.flac")
    engine.play()
    start = time.monotonic()
    audio = engine.pull_to_end()
    assert time.monotonic() - start < 2
    assert len(audio) / engine.samplerate < engine.duration


# --------------------------------------------------------------- devices


class FakeStream:
    latency = 0.1

    def __init__(self):
        self.active = True
        self.time = 0.0

    def start(self):
        pass

    def close(self):
        self.active = False


class FakeCard:
    """Stands in for Windows, PortAudio and the sound card."""

    def __init__(self, monkeypatch):
        self.default = "speakers"
        self.available = True
        self.opened = []
        self.refreshes = 0
        monkeypatch.setattr(engine_module, "default_output_id", lambda: self.default)
        monkeypatch.setattr(engine_module.sd, "_terminate", self._refresh)
        monkeypatch.setattr(engine_module.sd, "_initialize", lambda: None)
        monkeypatch.setattr(AudioEngine, "_new_stream", lambda _: self._open())

    def _refresh(self):
        self.refreshes += 1

    def _open(self):
        if not self.available:
            raise RuntimeError("no device")
        self.opened.append(self.default)
        return FakeStream()


@pytest.fixture
def card(monkeypatch):
    return FakeCard(monkeypatch)


@pytest.fixture
def player(card, music):
    engine = AudioEngine()
    player = Player(scan(music)[0], engine)
    player.play_index(1)
    yield player
    engine.close()


def play_for(player, seconds):
    """What the sound card would do."""
    engine = player.engine
    out = np.empty((512, 2), np.float32)
    for _ in range(int(seconds * engine.samplerate / 512)):
        while len(engine._chunks) < 2 and not engine._decoded_all:
            time.sleep(0.001)
        engine.render(out)
        engine._last_callback = time.monotonic()


def test_nothing_happens_while_the_output_is_fine(player, card):
    play_for(player, 1)
    for _ in range(5):
        player.tick()
        player.engine._next_device_check = 0
    assert card.opened == ["speakers"] and card.refreshes == 0 and not player.message


def test_a_new_default_output_is_followed(player, card):
    play_for(player, 3)
    before = player.engine.position
    card.default = "headphones"
    player.engine._next_device_check = 0
    player.tick()
    assert card.opened == ["speakers", "headphones"] and card.refreshes == 1
    assert player.engine.playing
    assert player.engine.position == pytest.approx(before, abs=0.01)
    assert "new sound output" in player.message


@pytest.mark.parametrize("symptom", ["stopped", "silent"])
def test_an_unplugged_output_is_replaced(player, card, symptom):
    play_for(player, 2)
    if symptom == "stopped":
        player.engine._stream.active = False
    else:
        player.engine._last_callback -= 5
    card.default = "monitor"
    player.tick()
    assert card.opened[-1] == "monitor" and player.engine.playing


def test_no_output_left_pauses_and_space_tries_again(player, card):
    play_for(player, 2)
    before = player.engine.position
    card.available, card.default = False, None
    player.engine._stream.active = False
    player.tick()
    assert not player.engine.playing and "Press space" in player.message
    assert player.loaded.path.name == "02.flac"
    player.toggle()
    assert not player.engine.playing  # still nothing there
    card.available, card.default = True, "speakers"
    player.toggle()
    assert player.engine.playing
    assert player.engine.position == pytest.approx(before, abs=0.01)


def test_starting_without_any_output(card, music):
    card.available, card.default = False, None
    engine = AudioEngine()
    engine.load(music / "01.mp3")
    with pytest.raises(AudioDeviceError):
        engine.play()
    assert not engine.playing
    engine.close()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_asking_windows_for_the_default_output_is_stable():
    assert len({default_output_id() for _ in range(20)}) == 1
