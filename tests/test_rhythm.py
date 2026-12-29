"""Hearing the beat of made-up songs whose beats are known."""

import numpy as np
import pytest

from asciiamp.rhythm import Rhythm

RATE = 44100


def song(bpm, seconds=16.0, rate=RATE, drums=True, start=0.3):
    """Kick and snare in turns, a hi-hat between them, and a chord."""
    rng = np.random.default_rng(int(bpm))
    time = np.arange(int(seconds * rate)) / rate
    sound = sum(0.05 * np.sin(2 * np.pi * hz * time) for hz in (220, 330, 440))
    beats = np.arange(start, seconds - 0.3, 60 / bpm)
    short = np.arange(int(0.2 * rate)) / rate
    for number, beat in enumerate(beats if drums else []):
        kick = 0.8 * np.sin(2 * np.pi * 55 * short) * np.exp(-short * 18)
        snare = 0.4 * rng.normal(size=len(short)) * np.exp(-short * 25)
        hat = 0.1 * np.diff(rng.normal(size=len(short) + 1)) * np.exp(-short * 60)
        for at, hit in ((beat, snare if number % 2 else kick), (beat + 30 / bpm, hat)):
            first = int(at * rate)
            sound[first : first + len(hit)] += hit[: len(sound) - first]
    return sound.astype(np.float32), beats


def listen(sound, rate=RATE, fps=30.0, rhythm=None):
    """(time, hit) for everything that is heard, with an uneven frame rate."""
    rhythm, rng = rhythm or Rhythm(), np.random.default_rng(0)
    heard, end = [], 8192
    while end < len(sound):
        heard += [(end / rate, h) for h in rhythm.update(sound[end - 8192 : end], rate, dt)] \
            if end > 8192 else []
        dt = rng.uniform(0.8, 1.2) / fps
        end += round(dt * rate)
    return heard


def beats_of(heard, after):
    return np.array([time for time, hit in heard if hit.kind == "beat" and time > after])


@pytest.mark.parametrize("bpm", [75, 90, 124, 150, 174])
@pytest.mark.parametrize(("rate", "fps"), [(44100, 30), (48000, 60), (22050, 15)])
def test_every_beat_is_shown_at_the_right_moment(bpm, rate, fps):
    sound, beats = song(bpm, rate=rate)
    shown = beats_of(listen(sound, rate, fps), after=5)
    beats = beats[(beats > 5) & (beats < 15)]
    limit = 0.05 + 1 / fps  # it cannot be shown before the next frame
    distance = np.abs(beats[:, None] - shown).min(axis=1)
    assert (distance < limit).mean() > 0.9
    # Slow songs may be counted twice as fast, never in any other way.
    half = beats[0] + np.arange(-4, 2 * len(beats) + 8) * 30 / bpm
    assert (np.abs(shown[:, None] - half).min(axis=1) < limit).mean() > 0.9
    assert len(shown) < 2.3 * 11 * bpm / 60


def test_the_tempo_is_found_without_high_sounds():
    """Old voice recordings have a sample rate of 8000: nothing above 4000 Hz."""
    rhythm = Rhythm()
    sound, _ = song(120, rate=8000)
    listen(sound, rate=8000, rhythm=rhythm)
    assert np.isfinite(rhythm.trust) and rhythm.period == pytest.approx(50, abs=1)


def test_the_beat_goes_on_through_a_short_break():
    sound, beats = song(120)
    missing = beats[20]
    around = slice(int((missing - 0.1) * RATE), int((missing + 0.2) * RATE))
    sound[around] = 0.05 * np.sin(np.arange(around.stop - around.start) / 20)
    shown = beats_of(listen(sound), after=5)
    assert np.abs(shown - missing).min() < 0.1


def test_a_new_song_is_picked_up():
    first, _ = song(124, seconds=12)
    second, beats = song(95, seconds=14)
    shown = beats_of(listen(np.concatenate([first, second])), after=12 + 6) - 12
    beats = beats[(beats > 6) & (beats < 13)]
    assert (np.abs(beats[:, None] - shown).min(axis=1) < 0.08).mean() > 0.85


def test_no_beats_in_silence_or_in_a_steady_tone():
    assert listen(np.zeros(RATE * 8, np.float32)) == []
    steady, _ = song(100, seconds=8, drums=False)
    assert len(listen(steady)) <= 2


def test_silence_after_music_is_silent():
    rhythm = Rhythm()
    listen(song(120)[0], rhythm=rhythm)
    assert listen(np.zeros(RATE * 6, np.float32), rhythm=rhythm)[2:] == []


def test_hits_have_sensible_strengths():
    heard = listen(song(110)[0])
    assert {hit.kind for _, hit in heard} >= {"beat", "high"}
    assert all(0 <= hit.strength <= 1 for _, hit in heard)
