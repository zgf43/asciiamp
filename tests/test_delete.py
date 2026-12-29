"""Deleting songs. Only the last tests use the real Recycle Bin code, and only
where it has to refuse, so that nothing piles up in the bin."""

import random
import shutil
import subprocess
import sys

import pytest

from asciiamp import recycle as bin_module
from asciiamp import ui
from asciiamp.downloads import Download, Result
from asciiamp.library import find_tracks, scan
from asciiamp.player import Player, Playlist
from asciiamp.ui import AsciiAmp, DeleteScreen
from test_ui import screen_text, settle


@pytest.fixture
def songs(music, tmp_path):
    folder = tmp_path / "songs"
    folder.mkdir()
    for name in ("01.mp3", "02.flac", "03.ogg", "04.wav"):
        shutil.copy(music / name, folder)
    return folder


@pytest.fixture
def player(engine, songs):
    return Player(scan(songs)[0], engine)


@pytest.fixture
def app(player, monkeypatch):
    # Like the real one, unlink fails while the player has the file open.
    monkeypatch.setattr(ui, "recycle", lambda path: path.unlink())
    return AsciiAmp(player)


def names(player):
    return [track.path.name for track in player.tracks]


def playing(player):
    return player.loaded.path.name if player.engine.playing else None


def test_the_order_stays_right_whatever_is_removed():
    for seed in range(200):
        rng = random.Random(seed)
        playlist = Playlist(6, rng)
        songs = list("abcdef")
        playlist.jump(rng.randrange(6))
        if seed % 2:
            playlist.toggle_shuffle()
        while songs:
            order = [songs[i] for i in playlist._order]
            at, index = playlist._at, rng.randrange(len(songs))
            gone = songs.pop(index)
            more = playlist.remove(index)
            left = [song for song in order if song != gone]
            assert [songs[i] for i in playlist._order] == left
            if order[at] != gone:
                assert more and songs[playlist.current] == order[at]
            elif at + 1 < len(order):
                assert more and songs[playlist.current] == order[at + 1]
            else:
                assert not more
        assert playlist.current is None


async def test_asks_first_and_only_y_deletes(app, player, songs):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        for key in ("n", "escape"):
            await pilot.press("delete")
            await settle(pilot)
            text = screen_text(app)
            assert isinstance(app.screen, DeleteScreen) and text.isascii()
            assert "Recycle Bin?" in text and "01.mp3" in text
            await pilot.press("enter", "space", "delete")  # no accidents
            assert isinstance(app.screen, DeleteScreen)
            await pilot.press(key)
            await settle(pilot)
            assert not isinstance(app.screen, DeleteScreen)
        assert len(names(player)) == 4 and (songs / "01.mp3").exists()
        assert playing(player) == "01.mp3"


async def test_deleting_the_playing_song_starts_the_next(app, player, songs):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("delete", "y")
        await settle(pilot)
        assert not (songs / "01.mp3").exists()
        assert names(player) == ["02.flac", "03.ogg", "04.wav"]
        assert playing(player) == "02.flac" and app.list.selected == 0
        assert "1 of 3" in screen_text(app)
        assert "Moved Neon Backspace to the Recycle Bin" in screen_text(app)


async def test_deleting_another_song_leaves_the_music_alone(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("n", "n")
        await settle(pilot)
        player.engine.pull(player.engine.samplerate)
        place = player.engine.position
        await pilot.press("home", "delete", "y")
        await settle(pilot)
        assert names(player) == ["02.flac", "03.ogg", "04.wav"]
        assert playing(player) == "03.ogg" and player.engine.position == place
        assert app.list.selected == 0
        await pilot.press("n")
        assert playing(player) == "04.wav"


@pytest.mark.parametrize("repeat", ["off", "all"])
async def test_deleting_the_last_song_in_the_list(app, player, repeat):
    player.playlist.repeat = repeat
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("end", "enter", "delete", "y")
        await settle(pilot)
        assert names(player) == ["01.mp3", "02.flac", "03.ogg"]
        assert app.list.selected == 2
        if repeat == "all":
            assert playing(player) == "01.mp3"
        else:
            assert playing(player) is None and "STOPPED" in screen_text(app)
            await pilot.press("space")
            assert playing(player) == "03.ogg"


async def test_deleting_every_song(app, player, songs):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        for _ in range(4):
            await pilot.press("delete", "y")
            await settle(pilot)
        assert names(player) == [] and list(songs.iterdir()) == []
        text = screen_text(app)
        assert "No songs left" in text and "STOPPED" in text and " of " not in text
        # Every key still works on an empty list.
        await pilot.press("delete", "space", "n", "p", "left", "right", "s", "s", "r")
        await pilot.press("up", "down", "end", "enter", "add", "slash", "a", "enter")
        await pilot.press("escape")
        await settle(pilot)
        assert not isinstance(app.screen, DeleteScreen) and app.is_running


async def test_deleting_while_paused_stays_quiet(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("space", "delete", "y")
        await settle(pilot)
        assert playing(player) is None
        await pilot.press("space")
        assert playing(player) == "02.flac"


async def test_deleting_from_search_results(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("slash", *"carriage", "delete")  # still typing: no question
        assert not isinstance(app.screen, DeleteScreen)
        await pilot.press("enter", "delete", "y")
        await settle(pilot)
        assert names(player) == ["02.flac", "03.ogg", "04.wav"]
        assert app.list.rows == [1] and "TRACKS 1/3" in screen_text(app)


async def test_a_file_that_cannot_be_deleted_plays_on(app, player, monkeypatch):
    def refuse(path):
        raise OSError("this drive has no Recycle Bin")

    monkeypatch.setattr(ui, "recycle", refuse)
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        player.engine.pull(player.engine.samplerate * 2)
        await pilot.press("delete", "y")
        await settle(pilot)
        assert len(names(player)) == 4 and playing(player) == "01.mp3"
        assert player.engine.position == pytest.approx(2, abs=0.1)
        assert "Could not delete 01.mp3: this drive" in screen_text(app)


async def test_the_music_moves_on_while_the_question_is_open(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("delete")
        player.engine.pull_to_end()
        await settle(pilot)
        await pilot.press("y")
        await settle(pilot)
        assert names(player) == ["02.flac", "03.ogg", "04.wav"]  # the one asked about
        assert playing(player) == "02.flac"


async def test_tags_still_reach_the_right_songs(engine, songs, monkeypatch):
    monkeypatch.setattr(ui, "recycle", lambda path: path.unlink())
    monkeypatch.setattr(AsciiAmp, "_read_all_tags", lambda self: None)  # by hand
    app = AsciiAmp(Player(find_tracks(songs)[0], engine))
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("delete", "y")
        for track in app._to_tag:
            ui.read_tags(track)
        app._tagged = 4
        await settle(pilot)
        await pilot.press("slash", *"tilde")
        await settle(pilot)
        assert app.list.rows == [0]


async def test_a_deleted_download_can_be_fetched_again(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        download = Download(Result("x", "https://example.com", "X"))
        download.state, download.track = "saved", player.tracks[0]
        app.downloads.downloads["x"] = download
        await pilot.press("delete", "y")
        assert app.downloads.downloads == {}


# ------------------------------------------------------- the real Recycle Bin


def test_windows_is_told_no_when_a_file_would_not_reach_the_bin():
    assert bin_module._before_delete(None, 0x282, None) == 0
    assert bin_module._before_delete(None, 0x202, None) < 0


def test_a_file_in_use_is_kept(songs):
    file = songs / "01.mp3"
    code = "import sys; f = open(sys.argv[1]); print(1, flush=True); input()"
    args = [sys.executable, "-c", code, str(file)]
    pipe = subprocess.PIPE
    with subprocess.Popen(args, stdin=pipe, stdout=pipe) as other:
        other.stdout.readline()
        with pytest.raises(OSError, match="in use"):
            bin_module.recycle(file)
        other.communicate(b"\n")
    assert file.exists()


def test_a_file_that_is_already_gone_is_fine(tmp_path):
    bin_module.recycle(tmp_path / "gone.mp3")
