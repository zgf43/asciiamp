import subprocess
import sys
import threading
from pathlib import Path

import mutagen
import numpy as np
import pytest
import soundfile as sf

from asciiamp.engine import TrackError, to_stereo
from asciiamp.library import scan

RATE = 44100


@pytest.fixture
def ramp(tmp_path):
    """A file whose sample values say exactly which frame they came from."""
    path = tmp_path / "ramp.wav"
    values = np.arange(RATE * 4) / (RATE * 4)
    sf.write(path, np.column_stack([values, values]), RATE, subtype="FLOAT")
    return path


@pytest.mark.parametrize("name", ["01.mp3", "02.flac", "03.ogg", "04.wav"])
def test_every_format_plays_to_its_end(engine, music, name):
    engine.load(music / name)
    assert engine.duration == pytest.approx(6.0, abs=0.1)
    engine.play()
    audio = engine.pull_to_end()
    assert np.abs(audio).max() > 0.1
    assert engine.position == pytest.approx(engine.duration, abs=0.1)
    assert engine.underruns == 0


def test_opus_is_listed_with_tags_plays_and_seeks(engine, tmp_path):
    path = tmp_path / "song.opus"
    tone = 0.5 * np.sin(2 * np.pi * 440 * np.arange(48000 * 3) / 48000)
    with sf.SoundFile(path, "w", 48000, 2, format="OGG", subtype="OPUS") as out:
        for at in range(0, len(tone), 4096):
            out.write(np.column_stack([tone, tone])[at : at + 4096])
    info = mutagen.File(path, easy=True)
    info["title"], info["artist"] = "Opus Title", "Opus Artist"
    info.save()

    (track,), skipped = scan(tmp_path)
    assert (track.title, track.artist, skipped) == ("Opus Title", "Opus Artist", 0)
    engine.load(path)
    assert engine.duration == pytest.approx(3.0, abs=0.05)
    engine.play()
    engine.pull(4096)
    engine.seek(2.0)
    assert np.abs(engine.pull(8192)).max() > 0.1
    engine.pull_to_end()
    assert engine.position == pytest.approx(engine.duration, abs=0.05)


def test_audio_is_unbroken_and_in_order(engine, ramp):
    engine.volume = 1.0
    engine.load(ramp)
    engine.play()
    audio = engine.pull(RATE * 3)[:, 0]
    expected = np.arange(RATE * 3) / (RATE * 4)
    np.testing.assert_allclose(audio[512:], expected[512:], atol=1e-6)


def test_seek_lands_on_the_right_frame(engine, ramp):
    engine.volume = 1.0
    engine.load(ramp)
    engine.play()
    engine.pull(RATE)
    engine.seek(3.0)
    audio = engine.pull(2048)[:, 0]
    assert audio[1024] == pytest.approx((3 * RATE + 1024) / (RATE * 4), abs=1e-6)
    assert engine.position == pytest.approx(3.0 + 2048 / RATE, abs=1e-3)


@pytest.mark.parametrize("name", ["01.mp3", "02.flac", "03.ogg", "04.wav"])
def test_seek_works_in_every_format(engine, music, name):
    engine.load(music / name)
    engine.play()
    engine.pull(4096)
    engine.seek(5.0)
    assert np.abs(engine.pull(8192)).max() > 0.01
    engine.pull_to_end()
    assert engine.position == pytest.approx(engine.duration, abs=0.1)


def test_seek_is_clamped_to_the_track(engine, ramp):
    engine.load(ramp)
    engine.seek(-10)
    assert engine.position == 0
    engine.seek(999)
    engine.play()
    engine.pull_to_end()


def test_pause_keeps_the_place_and_is_silent(engine, ramp):
    engine.volume = 1.0
    engine.load(ramp)
    engine.play()
    engine.pull(RATE)
    engine.pause()
    engine.pull(1024)  # fades out
    where = engine.position
    assert not engine.pull(RATE).any()
    assert engine.position == where
    engine.play()
    assert engine.pull(2048)[1024:].any()


def test_volume_changes_without_a_jump(engine, tmp_path):
    path = tmp_path / "flat.wav"
    sf.write(path, np.full((RATE, 2), 0.5), RATE, subtype="FLOAT")
    engine.volume = 1.0
    engine.load(path)
    engine.play()
    engine.pull(4096)
    engine.volume = 0.0
    fade = engine.pull(512)[:, 0]
    assert np.abs(np.diff(fade)).max() < 0.01
    assert not engine.pull(512).any()


@pytest.mark.parametrize("name", ["06 broken.mp3", "07 empty.flac", "missing.mp3"])
def test_bad_files_raise_and_keep_the_old_track(engine, music, name):
    engine.load(music / "04.wav")
    with pytest.raises(TrackError):
        engine.load(music / name)
    engine.play()
    assert engine.pull(8192).any()


def test_file_cut_short_just_ends(engine, music):
    engine.load(music / "08 cut short.flac")
    engine.play()
    engine.pull_to_end()


def test_decoder_warnings_stay_off_the_screen(engine, music, tmp_path):
    """Runs in its own process, because the noise comes from C code."""
    data = bytearray((music / "01.mp3").read_bytes())
    data[5000::125] = b"\x55" * len(data[5000::125])
    damaged = tmp_path / "damaged.mp3"
    damaged.write_bytes(data)
    code = (
        "import sys, os, soundfile as sf\n"
        "from contextlib import nullcontext\n"
        "from asciiamp.engine import quiet_decoder\n"
        "with quiet_decoder() if sys.argv[2] == 'quiet' else nullcontext():\n"
        "    try: sf.read(sys.argv[1])\n"
        "    except Exception: pass\n"
        "os.write(2, b'restored')\n"
    )

    def stderr(mode):
        return subprocess.run(
            [sys.executable, "-c", code, str(damaged), mode],
            capture_output=True,
            cwd=Path(__file__).parent.parent,
        ).stderr

    assert len(stderr("loud")) > 100  # the file really does provoke warnings
    assert stderr("quiet") == b"restored"


def test_mono_surround_and_nan_become_clean_stereo():
    assert to_stereo(np.ones((4, 1), np.float32)).shape == (4, 2)
    assert to_stereo(np.ones((4, 6), np.float32)).shape == (4, 2)
    bad = np.array([[np.nan, np.inf]], np.float32)
    assert not to_stereo(bad).any()


def test_jumping_around_while_playing_never_breaks(engine, music):
    """Seeks and loads race against the audio thread."""
    engine.load(music / "02.flac")
    engine.play()
    errors, stop = [], threading.Event()

    def audio_thread():
        out = np.empty((256, 2), np.float32)
        try:
            while not stop.is_set():
                engine.render(out)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=audio_thread)
    thread.start()
    names = ["01.mp3", "02.flac", "03.ogg", "04.wav"]
    for step in range(200):
        if step % 5 == 0:
            engine.load(music / names[step // 5 % 4])
        engine.seek(step % 6)
    stop.set()
    thread.join()
    assert not errors
    engine.load(music / "04.wav")
    assert engine.pull(4096).any()


def test_lets_go_of_the_sound_card_only_after_a_long_pause(engine, music):
    class Stream:
        closed = False

        def close(self):
            self.closed = True

    engine.load(music / "01.mp3")
    engine._stream = stream = Stream()
    engine.play()
    engine.pull(4096)
    engine._paused_at = -1000
    engine.rest()
    assert not stream.closed  # still playing
    engine.pause()
    engine.pull(4096)
    engine.rest()
    assert not stream.closed  # only just paused
    engine._paused_at -= 60
    place = engine.position
    engine.rest()
    assert stream.closed and engine._stream is None
    assert engine.position == place
