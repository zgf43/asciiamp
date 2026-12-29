import random
import time

import pytest

from asciiamp.library import find_tracks, names_from_file, problem_with, scan
from asciiamp.player import Player, Playlist


# ---------------------------------------------------------------- library


def test_scan_reads_tags_and_falls_back_to_the_filename(music):
    (music / "video.m4a").write_bytes(b"x")
    tracks, skipped = scan(music)
    by_name = {t.path.name: t for t in tracks}
    assert len(tracks) == 8 and skipped == 1
    for name, title in [
        ("01.mp3", "Neon Backspace"),
        ("02.flac", "Tilde Pool"),
        ("03.ogg", "Slow Cursor"),
        ("04.wav", "Pipe Dream"),
    ]:
        assert by_name[name].title == title
        assert by_name[name].artist != "Unknown artist"
    assert by_name["05 untagged mono.wav"].title == "05 untagged mono"
    assert by_name["06 broken.mp3"].artist == "Unknown artist"


def test_deleted_songs_on_a_whole_drive_stay_deleted(tmp_path):
    bin_folder = tmp_path / "$RECYCLE.BIN" / "S-1-5"
    bin_folder.mkdir(parents=True)
    (bin_folder / "$RAB12CD.mp3").write_bytes(b"x")
    assert "No MP3" in problem_with(tmp_path)
    (tmp_path / "b").mkdir()
    (tmp_path / "b" / "song.mp3").write_bytes(b"x")
    assert [t.path.name for t in find_tracks(tmp_path)[0]] == ["song.mp3"]
    assert problem_with(tmp_path) == ""


@pytest.mark.parametrize(
    "stem, expected",
    [
        ("Some Band - A Song [aB3-_xY9zQ1]", ("Some Band", "A Song")),
        ("A, B - Song (Live) [Official Video]", ("A, B", "Song (Live) [Official Video]")),
        ("Just a name [aB3-_xY9zQ1]", ("", "Just a name")),
        ("01 - Song", ("", "Song")),
        ("Plain", ("", "Plain")),
        ("[aB3-_xY9zQ1]", ("", "[aB3-_xY9zQ1]")),
        (" - ", ("", "-")),
        ("", ("", "Untitled")),
    ],
)
def test_names_from_file(stem, expected):
    assert names_from_file(stem) == expected


# --------------------------------------------------------------- playlist


def test_order_and_repeat():
    plain = Playlist(3)
    assert [plain.advance(), plain.advance(), plain.advance()] == [1, 2, None]
    assert plain.current == 2
    plain.cycle_repeat()
    assert plain.repeat == "all" and plain.advance() == 0
    assert plain.back() == 2


def test_shuffle_plays_everything_once_and_keeps_the_current_track():
    playlist = Playlist(20, random.Random(1))
    playlist.jump(7)
    playlist.toggle_shuffle()
    order = [playlist.current] + [playlist.advance() for _ in range(19)]
    assert order[0] == 7
    assert sorted(order) == list(range(20)) and order != sorted(order)
    playlist.toggle_shuffle()
    assert playlist.current == order[-1]


def play_on(playlist, count):
    return [playlist.advance() for _ in range(count)]


@pytest.mark.parametrize("seed", range(50))
def test_picking_songs_never_brings_heard_ones_back(seed):
    rng = random.Random(seed)
    playlist = Playlist(30, rng)
    playlist.toggle_shuffle()
    heard = [playlist.current, *play_on(playlist, 4)]
    for _ in range(3):
        choice = rng.choice([i for i in range(30) if i not in heard])
        before = playlist.current
        playlist.pick(choice)
        assert playlist.current == choice
        assert playlist.back() == before and playlist.advance() == choice
        heard += [choice, *play_on(playlist, 3)]
    heard += play_on(playlist, 30 - len(heard))
    assert sorted(heard) == list(range(30)) and playlist.advance() is None


def test_picking_a_heard_song_again_keeps_the_rest():
    playlist = Playlist(10, random.Random(3))
    playlist.toggle_shuffle()
    heard = [playlist.current, *play_on(playlist, 5)]
    playlist.pick(heard[1])
    assert playlist.current == heard[1]
    assert sorted(play_on(playlist, 4) + heard) == list(range(10))


@pytest.mark.parametrize("count", [2, 3, 4, 10, 67])
def test_songs_do_not_come_back_early_in_the_next_round(count):
    for seed in range(50):
        playlist = Playlist(count, random.Random(seed))
        playlist.repeat = "all"
        playlist.toggle_shuffle()
        heard = [playlist.current, *play_on(playlist, count * 4 - 1)]
        for start in range(0, len(heard), count):
            assert sorted(heard[start : start + count]) == list(range(count))
        last = {}
        for at, index in enumerate(heard):
            assert at - last.get(index, -count) > count // 3
            last[index] = at


def test_the_same_song_and_artist_are_kept_apart():
    # Two files of one song, an artist with a third of the songs, and unknowns.
    known = [("hit", "a")] * 2 + [(f"a{i}", "a") for i in range(8)]
    known += [(f"b{i}", "b") for i in range(5)] + [("x", "")] * 15
    for seed in range(100):
        playlist = Playlist(30, random.Random(seed), known.__getitem__)
        playlist.repeat = "all"
        playlist.toggle_shuffle()
        heard = [playlist.current, *play_on(playlist, 89)]
        artists = [known[i][1] for i in heard]
        assert not any(a and a == b for a, b in zip(artists, artists[1:]))


def test_shuffle_works_with_one_artist_one_song_and_none():
    same = Playlist(5, random.Random(1), lambda i: (str(i), "a"))
    same.repeat = "all"
    same.toggle_shuffle()
    assert sorted([same.current, *play_on(same, 4)]) == list(range(5))
    one = Playlist(1)
    one.repeat = "all"
    one.toggle_shuffle()
    assert one.advance() == 0
    none = Playlist(0)
    none.repeat = "all"
    none.toggle_shuffle()
    assert none.advance() is None


def test_shuffle_is_quick_for_large_folders():
    playlist = Playlist(10000, random.Random(1), lambda i: (str(i), str(i % 300)))
    start = time.perf_counter()
    playlist.toggle_shuffle()
    assert time.perf_counter() - start < 1


# ----------------------------------------------------------------- player


@pytest.fixture
def player(engine, music):
    tracks, _ = scan(music)
    return Player(tracks, engine)


def name(player):
    return player.loaded.path.name


def finish_track(player):
    player.engine.pull_to_end()
    player.tick()


def test_plays_through_the_list_and_skips_broken_files(player):
    player.play_index(4)
    finish_track(player)  # skips the broken and the empty file
    assert name(player) == "08 cut short.flac"
    assert player.message == "Skipped 07 empty.flac: not a readable audio file"
    assert player.tracks[5].error and player.tracks[6].error
    finish_track(player)
    assert not player.engine.playing
    player.toggle()  # space at the end plays the last track again
    assert player.engine.playing and not player.engine.ended


def test_repeat_one_replays_the_track(player):
    player.playlist.repeat = "one"
    player.play_index(3)
    finish_track(player)
    assert name(player) == "04.wav" and player.engine.position == 0
    assert player.engine.playing


def test_previous_restarts_or_goes_back(player):
    player.play_index(1)
    player.engine.pull(player.engine.samplerate * 4)
    player.previous()
    assert name(player) == "02.flac" and player.engine.position == 0
    player.previous()
    assert name(player) == "01.mp3"


def test_only_broken_files_does_not_hang(engine, music):
    tracks = [t for t in scan(music)[0] if t.path.name[:2] in ("06", "07")]
    player = Player(tracks, engine)
    player.playlist.repeat = "all"
    assert not player.play_index(0)
    player.toggle()
    player.next()
    assert player.loaded is None and player.message


def test_choosing_a_broken_file_with_nothing_after_it_keeps_playing(engine, music):
    tracks = scan(music)[0][:6]
    player = Player(tracks, engine)
    player.play_index(0)
    player.play_index(5)
    assert name(player) == "01.mp3" and player.playlist.current == 0
