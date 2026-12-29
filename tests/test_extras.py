"""Remembering the place, even loudness, media keys and lyrics."""

import json
import queue
import random
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from asciiamp import lyrics, settings
from asciiamp.library import Track, scan
from asciiamp.loudness import TARGET, Leveler, gain_for, measure
from asciiamp.lyrics import LyricsFinder, look_up, names, parse, questions, rank, simple
from asciiamp.player import Player, Playlist
from asciiamp.mediakeys import MediaKeys
from asciiamp.panels import wrap
from asciiamp.ui import AsciiAmp
from test_ui import screen_text, settle

RATE = 48000


def wait(check, seconds=8):
    end = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


def tone(path, height, seconds=3, rate=RATE, channels=2):
    wave = height * np.sin(2 * np.pi * 997 * np.arange(rate * seconds) / rate)
    sf.write(path, np.column_stack([wave] * channels), rate, subtype="FLOAT")
    return path


# ------------------------------------------------------------ carrying on


def test_everything_is_carried_on(engine, music):
    player = Player(scan(music)[0], engine)
    player.play_index(2)
    engine.seek(0.9)
    engine.volume = 0.35
    player.playlist.repeat, player.even = "all", False
    saved = json.loads(json.dumps(player.remember()))
    other = Player(scan(music)[0], engine)
    engine.volume = 0.8
    other.engine.unload()
    assert other.resume(saved)
    assert other.loaded_index == 2 and engine.playing
    assert engine.position == pytest.approx(0.9, abs=0.01)
    assert (engine.volume, other.playlist.repeat, other.even) == (0.35, "all", False)


def test_the_last_seconds_of_a_song_are_not_carried_on(engine, music):
    player = Player(scan(music)[0], engine)
    player.play_index(0)
    engine.seek(5.5)
    saved = player.remember()
    player.resume(saved)
    assert player.loaded_index == 0 and engine.position == 0


@pytest.mark.parametrize("seed", range(20))
def test_a_shuffled_round_goes_on(seed):
    first = Playlist(20, random.Random(seed))
    first.toggle_shuffle()
    heard = [first.current, *(first.advance() for _ in range(8))]
    second = Playlist(20, random.Random(seed + 100))
    second.restore(first.current, first.heard)
    assert second.shuffle and second.current == heard[-1]
    rest = [second.advance() for _ in range(11)]
    assert sorted(heard + rest) == list(range(20)) and second.advance() is None


def test_a_round_that_was_finished_can_be_restored():
    playlist = Playlist(3)
    playlist.restore(1, [2, 0, 1])
    assert playlist.heard == [2, 0] and playlist.advance() is None
    one = Playlist(1)
    one.restore(0, [])
    assert one.current == 0


@pytest.mark.parametrize("saved", [
    None, [], "x", {"song": 5, "at": "x", "volume": None, "repeat": [], "heard": 3, "shuffle": 1},
    {"song": "gone.mp3", "at": 3, "shuffle": True, "heard": ["gone too.mp3", 7]},
    {"volume": -1, "at": float("nan")}, {"volume": True, "even": "x"},
])
def test_nonsense_starts_at_the_beginning(engine, music, saved):
    player = Player(scan(music)[0], engine)
    assert player.resume(saved)
    assert player.loaded_index == 0 and engine.position == 0 and engine.volume == 0.8


def test_a_busy_settings_file_is_never_overwritten(monkeypatch):
    assert settings.save("folder", "F") and settings.save("look", {"theme": "fire"})

    def busy(*_, **__):
        raise PermissionError("in use")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_text", busy)
        assert settings.read() == {} and not settings.save("session", {})
    assert settings.save("session", {"at": 1})
    assert settings.read() == {"folder": "F", "look": {"theme": "fire"}, "session": {"at": 1}}


async def test_the_app_remembers_also_when_it_is_killed(engine, music):
    app = AsciiAmp(Player(scan(music)[0], engine))
    async with app.run_test(size=(120, 30)) as pilot:
        await pilot.press("n", "s", "subtract", "l", "right")
        app._remember_at = 0  # as if five seconds had passed
        app.poll()
        saved = settings.read()["session"]  # before a normal quit
        assert Path(saved["song"]).name == "02.flac" and saved["shuffle"]
        await pilot.press("c", "right", "escape")
    assert settings.read()["look"]["theme"] == "ocean"  # nothing overwrites the other
    again = AsciiAmp(Player(scan(music)[0], engine))
    async with again.run_test(size=(120, 30)) as pilot:
        await settle(pilot)
        assert again.player.loaded.path.name == "02.flac"
        assert engine.volume == 0.75 and again.player.playlist.shuffle
        assert again.lyrics.display and again.list.selected == 1


# --------------------------------------------------------------- loudness


def test_loudness_matches_the_standard(tmp_path):
    # A full-scale 997 Hz tone in one channel is -3.01 LUFS by definition.
    for rate in (44100, 48000):
        path = tmp_path / f"{rate}.wav"
        wave = np.sin(2 * np.pi * 997 * np.arange(rate * 3) / rate)
        sf.write(path, np.column_stack([wave, wave * 0]), rate, subtype="FLOAT")
        assert measure(path)[0] == pytest.approx(-3.01, abs=0.05)
    # Quiet parts do not count, and mono is as loud as the same in stereo.
    half = tmp_path / "half.wav"
    wave[len(wave) // 2 :] *= 0.001
    sf.write(half, np.column_stack([wave, wave * 0]), rate, subtype="FLOAT")
    assert measure(half)[0] == pytest.approx(-3.01, abs=0.6)
    mono = measure(tone(tmp_path / "mono.wav", 0.3, channels=1))
    assert mono == pytest.approx(measure(tone(tmp_path / "stereo.wav", 0.3)), abs=0.01)


def test_gains_never_distort():
    assert gain_for(-8, 1.0) == pytest.approx(10 ** (-6 / 20))
    assert gain_for(-20, 0.9) == pytest.approx(1 / 0.9)
    assert gain_for(-60, 0.001) == 4 and gain_for(-100, 0) == 1


def test_quiet_and_loud_songs_come_out_equally_loud(engine, tmp_path):
    paths = [tone(tmp_path / "quiet.wav", 0.1), tone(tmp_path / "loud.wav", 0.9)]
    leveler = Leveler(paths)
    try:
        wait(lambda: all(leveler.gain(p) for p in paths))
        player = Player([Track(p, p.stem) for p in paths], engine, leveler)
        engine.volume = 1.0
        heights = []
        for index in (0, 1):
            player.play_index(index)
            heights.append(np.abs(engine.pull(RATE)[RATE // 2 :]).max())
        assert heights[0] == pytest.approx(heights[1], rel=0.02)
        player.even = False
        player.tick()
        assert engine.level == 1.0
    finally:
        leveler.close()


def test_a_new_level_comes_gradually_and_the_visualizer_ignores_it(engine, tmp_path):
    engine.volume = 1.0
    path = tmp_path / "flat.wav"
    sf.write(path, np.full((RATE * 4, 2), 0.5), RATE, subtype="FLOAT")
    engine.load(path, 1.0)
    engine.play()
    engine.pull(4096)
    engine.level = 0.4
    out = engine.pull(RATE * 3)[:, 0]
    assert np.abs(np.diff(out)).max() < 1e-4
    assert out[RATE] > 0.3 and out[-1] == pytest.approx(0.2, abs=1e-4)
    assert engine.recent(1024) == pytest.approx(0.5, abs=1e-6)


def test_measurements_are_kept_until_the_file_changes(tmp_path):
    path, file = tone(tmp_path / "a.wav", 0.9), tmp_path / "loudness.json"
    first = Leveler([path], file)
    wait(lambda: first.gain(path))
    first.close()
    second = Leveler([], file)
    assert second.gain(path) == pytest.approx(first.gain(path))
    second.close()
    tone(path, 0.1, seconds=2)
    third = Leveler([], file)
    assert third.gain(path) is None
    third.close()
    file.write_text('{"x": 3, "%s": [1]}' % path.as_posix())
    fourth = Leveler([tmp_path / "gone.wav", path], file)
    wait(lambda: fourth.gain(path))
    assert fourth.gain(tmp_path / "gone.wav") is None
    fourth.close()


def test_two_open_windows_keep_each_others_measurements(tmp_path):
    one, two = Leveler(), Leveler()
    for leveler, name in ((one, "a.wav"), (two, "b.wav")):
        leveler.hurry(tone(tmp_path / name, 0.1))
        wait(lambda: leveler.gain(tmp_path / name) is not None)
    one.close()
    two.close()
    again = Leveler()
    again.close()
    assert again.gain(tmp_path / "a.wav") and again.gain(tmp_path / "b.wav")


def test_the_playing_song_is_measured_first_and_none_is_forgotten(tmp_path):
    paths = [tone(tmp_path / f"{i}.wav", 0.5, seconds=20) for i in range(4)]
    leveler = Leveler(paths, tmp_path / "l.json")
    leveler.hurry(paths[3])
    wait(lambda: leveler.gain(paths[3]))
    assert leveler.gain(paths[1]) is None
    wait(lambda: all(leveler.gain(p) for p in paths), 30)
    leveler.close()


def test_a_song_can_be_deleted_while_it_is_measured(engine, tmp_path):
    path = tone(tmp_path / "long.wav", 0.5, seconds=60)
    leveler = Leveler([path], tmp_path / "l.json")
    player = Player([Track(path, "long")], engine, leveler)
    wait(leveler._reading.locked)
    assert player.delete(player.tracks[0], lambda p: p.unlink())  # fails if it is open
    assert not path.exists()
    leveler.close()


def test_a_damaged_song_is_not_louder_than_the_others(engine, tmp_path):
    noise = np.random.default_rng(1).normal(0, 0.3, (RATE * 20, 2)).clip(-1, 1)
    good, hurt, broken = (tmp_path / f"{n}.flac" for n in ("good", "hurt", "broken"))
    sf.write(good, noise, RATE)
    data = bytearray(good.read_bytes())
    middle = len(data) // 2
    data[middle : middle + 20000] = bytes(20000)
    hurt.write_bytes(data)
    broken.write_bytes(data[:100])
    leveler = Leveler([broken, hurt, good], tmp_path / "l.json")
    try:
        wait(lambda: leveler.gain(good) and not leveler._waiting)
        assert leveler.gain(hurt) == pytest.approx(leveler.gain(good), rel=0.1)
        player = Player([Track(broken, "broken")], engine, leveler)
        assert player._level(player.tracks[0]) < 0.5
    finally:
        leveler.close()


# ------------------------------------------------------------- media keys


class FakeKeys:
    def __init__(self):
        self.pressed, self.shown = queue.SimpleQueue(), None

    def show(self, *state):
        self.shown = state


async def test_media_keys(engine, music):
    keys = FakeKeys()
    app = AsciiAmp(Player(scan(music)[0], engine), keys=keys)
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        assert keys.shown == ("Neon Backspace", "The Carriage Returns", "playing")

        async def press(name):
            keys.pressed.put(name)
            await settle(pilot)

        await press("play")
        assert engine.playing  # already
        await press("pause")
        assert not engine.playing and keys.shown[2] == "paused"
        await press("pause")
        assert not engine.playing
        await press("play")
        await press("next")
        assert engine.playing and keys.shown[0] == "Tilde Pool"
        await pilot.press("slash", "a")  # they also work while typing
        await press("previous")
        assert app.player.loaded_index == 0


def test_the_real_media_controls_of_windows():
    """Nothing plays; Windows shows a song called "asciiamp self-test" for a moment."""
    control = pytest.importorskip("winrt.windows.media.control")
    from winrt.runtime import ApartmentType, init_apartment

    manager = control.GlobalSystemMediaTransportControlsSessionManager
    keys = MediaKeys()
    # Windows only answers these questions in a thread of the right kind.
    other = ThreadPoolExecutor(1, initializer=init_apartment, initargs=[ApartmentType.MULTI_THREADED])

    def session():
        for one in manager.request_async().get().get_sessions():
            if one.try_get_media_properties_async().get().title == "asciiamp self-test":
                return one

    try:
        wait(lambda: keys.working is not None)
        assert keys.working
        keys.show("asciiamp self-test", "nobody", "paused")
        wait(lambda: other.submit(session).result())
        other.submit(lambda: session().try_skip_next_async().get()).result()
        assert keys.pressed.get(timeout=5) == "next"
    finally:
        keys.close()
        other.shutdown()


# ----------------------------------------------------------------- lyrics

LRC = "[ar:Someone]\n[00:01.00]first <00:01.50>line\n[00:02.5][00:04.00]again\n[00:03.00]\n"


def test_lrc_and_plain_text():
    assert parse(LRC) == (["first line", "again", "", "again"], [1, 2.5, 3, 4])
    assert parse("one\n\ntwo\n\n") == (["one", "", "two"], [])
    assert parse("") == parse("\n \n") == ([], [])


def test_the_line_being_sung():
    lines, times = parse(LRC)
    found = lyrics.Lyrics(lines, times)
    assert [found.line_at(t) for t in (0, 1, 2.6, 9)] == [-1, 0, 1, 3]
    found.shift = 0.5
    assert found.line_at(1.2) == -1 and found.line_at(1.6) == 0


@pytest.mark.parametrize("title, expected", [
    ("Song (Official Video)", "Song"),
    ("Song (Official Video - Clean Version)", "Song"),
    ("Song (Someone Remix) (Official Video) [Big Records]", "Song (Someone Remix)"),
    ("Song (Official Video) ft. Someone", "Song"),
    ("Song (KondZilla) \uff5c Official Music Video", "Song"),
    ("Song.wav", "Song"),
    ("(Official Video)", "(Official Video)"),
    ("Left Alone", "Left Alone"),
])
def test_simple_titles(title, expected):
    assert simple(title) == expected


def test_names_and_questions():
    path = Path("x.opus")
    assert names(Track(path, "A \u2014 B")) == ("B", ["A"])
    assert names(Track(path, "Only a title")) == ("Only a title", [])
    assert names(Track(path, "B", "One & Two, Three (ft. Four)")) == ("B", ["One", "Two", "Three"])
    asked = questions("B (Remix) (Official Video)", ["A"])
    assert [q.get("track_name") for q in asked] == ["B (Remix) (Official Video)", "B (Remix)", "B", None]
    assert questions("B", []) == [{"track_name": "B"}, {"q": "B"}]


def answer(title, artist, duration, timed=True, words=LRC):
    return {"trackName": title, "artistName": artist, "duration": duration,
            "syncedLyrics": words if timed else None, "plainLyrics": "first line\nagain"}


def test_only_the_right_song_is_accepted():
    good = lambda *a, **k: rank(answer(*a[:3], **k), a[3], a[4], 200)  # noqa: E731
    assert good("Loser", "Band", 201, "Loser (Official Video)", ["Band"])[:2] == (False, 0)
    assert good("Band - Loser", "", 201, "Loser", ["Band"])[1] == 0
    assert good("Loser", "Band", 206, "Loser", ["Band"])[1] == 1
    assert good("Loser", "Band", 260, "Loser", ["Band"])[1] == 2  # words yes, times no
    assert good("Loser", "Band", 200, "Loser", ["Band"], timed=False)[1] == 2
    assert good("Loser", "Other", 200, "Loser", ["Band"]) is None
    assert good("Winner", "Band", 200, "Loser", ["Band"]) is None
    assert good("Loser Takes It All Tonight", "Band", 200, "Loser", ["Band"]) is None
    assert good("Loser", "Anyone", 201, "Loser", []) is not None
    assert good("Loser", "Anyone", 220, "Loser", []) is None
    assert good("Loser (Live)", "Band", 200, "Loser", ["Band"])[0]


def test_times_are_only_used_when_the_length_fits(monkeypatch):
    replies = [[answer("S", "A", 150)], [answer("S", "A", 201, words="[00:09.00]fits")]]
    monkeypatch.setattr(lyrics, "ask", lambda q: replies.pop(0) if replies else [])
    assert look_up("S (Official Video)", ["A"], 200) == ("[00:09.00]fits", True)
    monkeypatch.setattr(lyrics, "ask", lambda q: [answer("S", "A", 150)])
    assert look_up("S", ["A"], 200) == ("first line\nagain", True)
    monkeypatch.setattr(lyrics, "ask", lambda q: [])
    assert look_up("S", ["A"], 200) == ("", True)


def found(finder):
    wait(lambda: finder.lyrics.lines or not finder.lyrics.message.startswith("Looking"))
    return finder.lyrics


def test_lyrics_are_kept_with_their_timing(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(lyrics, "ask", lambda q: asked.append(q) or [answer("S", "A", 3)])
    track = Track(tone(tmp_path / "A - S.wav", 0.1), "S", "A")
    finder = LyricsFinder()
    finder.want(track)
    assert found(finder).times and len(asked) == 1
    finder.nudge(0.5)
    finder.nudge(0.5)
    again = LyricsFinder()
    again.want(track)
    assert found(again).shift == 1.0 and len(asked) == 1
    # A file next to the song comes first.
    (tmp_path / "A - S.lrc").write_text("[00:01.00]my own", "utf-8")
    again.want(track)
    assert found(again).lines == ["my own"]


def test_songs_with_the_same_filename_have_their_own_lyrics(monkeypatch, tmp_path):
    finder = LyricsFinder()
    for title in ("One", "Two"):
        folder = tmp_path / title
        folder.mkdir()
        monkeypatch.setattr(lyrics, "ask", lambda q: [answer(title, "A", 3, words=f"[00:01.00]{title}")])
        finder.want(Track(tone(folder / "01.wav", 0.1), title, "A"))
        assert found(finder).lines == [title]


def test_a_lyrics_file_in_the_old_windows_alphabet(tmp_path):
    for encoding in ("utf-8", "utf-8-sig", "cp1252"):
        track = Track(tmp_path / f"{encoding}.wav", "S", "A")
        track.path.with_suffix(".lrc").write_text("[00:01.00]Canción mañana", encoding)
        finder = LyricsFinder()
        finder.want(track)
        assert found(finder).lines == ["Canción mañana"]


@pytest.mark.parametrize("problem", [TimeoutError, ValueError])  # or a broken answer
def test_a_failure_halfway_keeps_what_was_found(monkeypatch, tmp_path, problem):
    asked = []

    def flaky(question):
        asked.append(question)
        if len(asked) == 2:
            raise problem
        return [answer("S", "A", 8)]  # usable, but there may be better ones

    monkeypatch.setattr(lyrics, "ask", flaky)
    track, finder = Track(tone(tmp_path / "x.wav", 0.1), "S (Official Video)", "A"), LyricsFinder()
    finder.want(track)
    assert found(finder).lines and len(asked) == 2
    finder.want(track)  # not kept, so the next time everything is asked
    assert found(finder).lines and len(asked) > 3


def test_no_lyrics_and_no_internet(monkeypatch, tmp_path):
    track, finder = Track(tmp_path / "x.wav", "S", "A"), LyricsFinder()
    finder.want(track)
    assert found(finder).message == "No connection to the lyrics service"
    asked = []
    monkeypatch.setattr(lyrics, "ask", lambda q: asked.append(q) or [])
    for _ in range(2):  # a failure is tried again, "nothing found" is not
        finder.want(track)
        assert found(finder).message == "No lyrics found for this song"
    assert len(asked) == 2  # both questions, once
    monkeypatch.setattr(lyrics, "ask", lambda q: [{"trackName": None}, {"duration": "x"}])
    assert look_up("S", ["A"], 3) == ("", True)


def test_wrap():
    assert wrap("one two three", 7) == ["one two", "three"]
    assert wrap("", 5) == [""]
    assert wrap("a abcdefgh b", 4) == ["a", "abcd", "efgh", "b"]
    assert all(len(row) <= 2 for row in wrap("\u97f3\u697d\u97f3 \u697d", 4))


@pytest.mark.parametrize("size", [(120, 30), (80, 30)])
async def test_lyrics_on_screen(engine, music, monkeypatch, tmp_path, size):
    folder = tmp_path / "songs"
    shutil.copytree(music, folder)
    asked = []
    monkeypatch.setattr(lyrics, "ask", lambda q: asked.append(q) or [])
    (folder / "01.lrc").write_text(LRC + "[00:05.00]" + "a long line " * 12, "utf-8")
    app = AsciiAmp(Player(scan(folder)[0], engine))
    async with app.run_test(size=size) as pilot:
        await settle(pilot)
        assert "LYRICS" not in screen_text(app) and not asked
        await pilot.press("l")
        await settle(pilot)
        wait(lambda: app.lyrics.finder.lyrics.lines)
        engine.seek(2.7)
        await settle(pilot)
        text = screen_text(app)
        assert "- LYRICS -" in text and "first line" in text and "Tilde Pool" in text
        assert ("- BARS -" in text) == (size[0] == 120)
        assert {len(line) for line in text.splitlines()} == {size[0]}
        assert app.lyrics._place(app.lyrics.finder.lyrics)[0] == 1
        await pilot.press("full_stop")
        assert app.lyrics.finder.lyrics.shift == 0.5 and "0.5 s later" in app.status.message
        await pilot.press("n")
        await settle(pilot)
        wait(lambda: not app.lyrics.finder.lyrics.message.startswith("Looking"))
        await settle(pilot)
        assert "No lyrics found" in screen_text(app) and asked
        for small in [(80, 14), (30, 8), (12, 4), (200, 60), size]:
            await pilot.resize_terminal(*small)
            await settle(pilot)
            assert all(len(line) <= small[0] for line in screen_text(app).splitlines())
        await pilot.press("l", "e")
        await settle(pilot)
        assert "LYRICS" not in screen_text(app) and "- BARS -" in screen_text(app)
        assert not app.player.even
