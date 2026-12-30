"""Playlists: the file they are kept in, playing them, and the windows."""

import json
import random

import pytest

from asciiamp import playlists, settings
from asciiamp.library import Track, scan
from asciiamp.player import Player, Playlist
from asciiamp.ui import AsciiAmp
from asciiamp.windows import PlaylistScreen
from test_ui import screen_text, settle


@pytest.fixture
def tracks(music):
    return scan(music)[0]


@pytest.fixture
def player(engine, tracks):
    return Player(tracks, engine)


@pytest.fixture
def app(player):
    return AsciiAmp(player)


def names(songs):
    return [track.path.name for track in songs]


def saved(name, library):
    return names(playlists.songs(name, library)[0])


# ------------------------------------------------------------------ the file


def test_lists_are_kept(tracks):
    assert playlists.read() == {}
    assert playlists.add("Trip", tracks[2]) and playlists.add("Trip", tracks[0])
    assert not playlists.add("Trip", tracks[2])  # once is enough
    playlists.create("\u0218atra")
    assert saved("Trip", tracks) == ["03.ogg", "01.mp3"]
    playlists.swap("Trip", tracks[2], tracks[0])
    playlists.rename("Trip", "Road trip")
    assert saved("Road trip", tracks) == ["01.mp3", "03.ogg"]
    assert playlists.taken("ROAD TRIP") == "Road trip"
    assert not playlists.taken("ROAD TRIP", "Road trip")  # only other capitals
    playlists.remove("Road trip", tracks[0])
    assert playlists.summary(tracks) == {"Road trip": (1, 0), "\u0218atra": (0, 0)}
    playlists.delete("Road trip")
    assert list(playlists.read()) == ["\u0218atra"]


def test_songs_of_another_folder_are_not_forgotten(tracks):
    gone = Track(tracks[0].path.parent / "elsewhere.mp3", "x")
    for track in (tracks[0], gone, tracks[1]):
        playlists.add("Trip", track)
    assert playlists.summary(tracks) == {"Trip": (2, 1)}
    playlists.swap("Trip", tracks[0], tracks[1])
    everything = [*tracks, gone]
    assert saved("Trip", everything) == ["02.flac", "elsewhere.mp3", "01.mp3"]


def test_the_same_path_written_differently(tracks):
    playlists.add("Trip", tracks[0])
    file = playlists.playlists_file()
    lists = json.loads(file.read_text("utf-8"))
    lists["playlists"]["Trip"] = [p.upper() for p in lists["playlists"]["Trip"]] * 2
    file.write_text(json.dumps(lists), "utf-8")
    assert saved("Trip", tracks) == ["01.mp3"]


@pytest.mark.parametrize("text", ["", "{", "[]", '{"playlists": 5}', "null"])
def test_a_damaged_file_is_put_aside(text, tracks):
    file = playlists.playlists_file()
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)
    assert playlists.read() == {}
    playlists.add("Trip", tracks[0])
    assert saved("Trip", tracks) == ["01.mp3"]
    assert file.with_suffix(".damaged").read_text() == text


def test_a_file_that_cannot_be_read_is_not_written_over(tracks, monkeypatch):
    playlists.add("Trip", tracks[0])
    before = playlists.playlists_file().read_bytes()

    def locked(*args, **kwargs):
        raise PermissionError("locked")

    with monkeypatch.context() as patch:
        patch.setattr(type(playlists.playlists_file()), "read_text", locked)
        with pytest.raises(OSError):
            playlists.add("Trip", tracks[1])
    monkeypatch.setattr(playlists, "write_json", lambda *_: False)
    with pytest.raises(OSError):
        playlists.add("Trip", tracks[1])
    assert playlists.playlists_file().read_bytes() == before


# ---------------------------------------------------------------- the player


def test_moving_songs_keeps_the_turns():
    for seed in range(100):
        rng = random.Random(seed)
        songs, playlist = list("abcdef"), Playlist(6, rng)
        playlist.jump(rng.randrange(6))
        if seed % 2:
            playlist.toggle_shuffle()
        now, turns = songs[playlist.current], [songs[i] for i in playlist._order]
        one = rng.randrange(5)
        songs[one], songs[one + 1] = songs[one + 1], songs[one]
        playlist.swap(one, one + 1)
        assert songs[playlist.current] == now
        assert [songs[i] for i in playlist._order] == (turns if seed % 2 else songs)


def test_the_song_goes_on_if_it_is_in_the_playlist(player, tracks):
    player.play_index(1)
    player.engine.seek(2)
    player.use([tracks[3], tracks[1], tracks[0]])
    assert player.engine.playing and player.engine.position == pytest.approx(2, abs=0.1)
    assert player.loaded is tracks[1] and player.loaded_index == 1
    player.next()
    assert player.loaded is tracks[0]
    player.next()
    assert player.message == "End of list"
    player.use(None)
    assert player.loaded is tracks[0] and len(player.tracks) == 8


@pytest.mark.parametrize("shuffle", [False, True])
def test_another_playlist_starts_playing(player, tracks, shuffle):
    player.play_index(0)
    player.playlist.repeat = "all"
    if shuffle:
        player.playlist.toggle_shuffle()
    player.use([tracks[2], tracks[3], tracks[1]])
    assert player.engine.playing and player.playlist.repeat == "all"
    assert player.playlist.shuffle == shuffle
    assert shuffle or player.loaded is tracks[2]
    heard = set()
    for _ in range(3):
        heard.add(player.loaded.path.name)
        player.next()
    assert heard == {"03.ogg", "04.wav", "02.flac"}


def test_a_download_does_not_join_the_open_playlist(player, tracks):
    player.use([tracks[1]])
    player.add(Track(tracks[0].path, "new"))
    assert len(player.tracks) == 1 and len(player.library) == 9
    player.use(None)
    assert len(player.tracks) == player.playlist.count == 9


# --------------------------------------------------------------- the windows


async def test_making_filling_and_playing_one(app, player, tracks):
    async with app.run_test(size=(100, 32)) as pilot:
        await settle(pilot)
        await pilot.press("down", "down", "a")
        await settle(pilot)
        text = screen_text(app)
        assert "ADD TO PLAYLIST" in text and "+ new playlist" in text and text.isascii()
        await pilot.press("enter", *"Trip", "enter")
        await settle(pilot)
        assert "to Trip" in screen_text(app) and len(app.screen_stack) == 1
        await pilot.press("home", "a", "enter")  # the same list is chosen already
        await pilot.press("a")
        await settle(pilot)
        assert "has it" in screen_text(app)
        await pilot.press("enter")
        await settle(pilot)
        assert "Already in Trip" in screen_text(app)
        assert saved("Trip", tracks) == ["03.ogg", "01.mp3"]

        player.engine.seek(1)
        await pilot.press("m", "down")
        await settle(pilot)
        text = screen_text(app)
        assert "All songs" in text and "Enter opens" in text and text.isascii()
        await pilot.press("enter")
        await settle(pilot)
        text = screen_text(app)
        assert "PLAYLIST Trip" in text and "2 of 2" in text
        assert player.loaded is tracks[0] and player.engine.position >= 1  # it goes on
        assert app.list.selected == 1

        await pilot.press("shift+up")
        assert saved("Trip", tracks) == names(player.tracks) == ["01.mp3", "03.ogg"]
        assert app.list.selected == 0 and player.loaded is tracks[0]
        await pilot.press("shift+up")  # already at the top
        await pilot.press("shift+down", "shift+up")
        assert saved("Trip", tracks) == ["01.mp3", "03.ogg"]

        await pilot.press("m", "home", "up", "up", "enter")
        await settle(pilot)
        assert "TRACKS" in screen_text(app) and "1 of 8" in screen_text(app)
        assert player.engine.position >= 1


async def test_delete_takes_a_song_off_the_list_and_keeps_the_file(app, player, tracks):
    for track in tracks[:3]:
        playlists.add("Trip", track)
    async with app.run_test(size=(100, 32)) as pilot:
        await pilot.press("m", "down", "enter")
        await settle(pilot)
        await pilot.press("delete")
        await settle(pilot)
        assert "The file stays" in screen_text(app) and tracks[0].path.exists()
        assert saved("Trip", tracks) == ["02.flac", "03.ogg"]
        assert player.loaded is tracks[1] and player.engine.playing
        await pilot.press("down", "delete")
        assert player.loaded is tracks[1]
        await pilot.press("delete")  # the last one: back to all songs, and it plays on
        await settle(pilot)
        assert app.playlist == "" and player.loaded is tracks[1] and player.engine.playing
        assert len(player.tracks) == 8 and playlists.read() == {"Trip": []}
        await pilot.press("m", "down", "enter")
        await settle(pilot)
        assert "Trip is empty" in screen_text(app) and app.playlist == ""


async def test_new_rename_and_delete(app, player, tracks):
    playlists.add("Trip", tracks[0])
    async with app.run_test(size=(100, 32)) as pilot:
        await pilot.press("m", "n", *"tRIP", "enter")
        await settle(pilot)
        assert "There is a list called Trip" in screen_text(app)
        await pilot.press("escape", "n", *"[red]", "enter")
        await settle(pilot)
        assert "[red]" in screen_text(app)
        assert isinstance(app.screen, PlaylistScreen) and app.screen.selected == "[red]"
        await pilot.press("escape", "m", "down", "down", "enter")
        await settle(pilot)
        assert app.playlist == "Trip"
        await pilot.press("m", "r", "end", *"s", "enter")
        await settle(pilot)
        assert "PLAYLIST Trips" in screen_text(app) and list(playlists.read()) == ["[red]", "Trips"]
        await pilot.press("delete", "n", "delete", "escape")
        assert "Trips" in playlists.read() and isinstance(app.screen, PlaylistScreen)
        await pilot.press("delete", "y")
        await settle(pilot)
        assert list(playlists.read()) == ["[red]"] and app.playlist == ""
        assert len(player.tracks) == 8 and tracks[0].path.exists()
        await pilot.press("escape")
        assert len(app.screen_stack) == 1


async def test_a_list_with_brackets_in_its_name(app, tracks):
    playlists.add("[red]x[/] [", tracks[0])
    async with app.run_test(size=(100, 32)) as pilot:
        app.open_playlist("[red]x[/] [")
        await settle(pilot)
        assert "PLAYLIST [red]x[/] [" in screen_text(app)


async def test_search_works_inside_a_playlist(app, player, tracks):
    for track in tracks[:3]:
        playlists.add("Trip", track)
    async with app.run_test(size=(100, 32)) as pilot:
        await pilot.press("shift+down")
        await settle(pilot)
        assert "m opens one" in screen_text(app)
        app.open_playlist("Trip")
        await pilot.press("slash", *tracks[1].title[:5], "enter")
        await settle(pilot)
        assert "PLAYLIST Trip 1/3" in screen_text(app) and player.loaded is tracks[1]
        await pilot.press("shift+down")  # where to, is not to be seen
        assert saved("Trip", tracks) == ["01.mp3", "02.flac", "03.ogg"]
        await pilot.press("escape")
        await settle(pilot)
        assert "PLAYLIST Trip" in screen_text(app) and "1/3" not in screen_text(app)


async def test_the_playlist_is_open_again_next_time(engine, tracks):
    for track in tracks[1:4]:
        playlists.add("Trip", track)
    first = Player(list(tracks), engine)
    app = AsciiAmp(first)
    async with app.run_test(size=(100, 32)) as pilot:
        app.open_playlist("Trip")
        await pilot.press("n", "s")
        await settle(pilot)
    assert settings.read()["session"]["playlist"] == "Trip"
    engine.unload()
    again = Player(list(tracks), engine)
    app = AsciiAmp(again)
    async with app.run_test(size=(100, 32)) as pilot:
        await settle(pilot)
        assert "PLAYLIST Trip" in screen_text(app)
        assert again.loaded.path.name == "03.ogg" and again.playlist.shuffle
        assert len(again.tracks) == 3
    playlists.delete("Trip")
    engine.unload()
    app = AsciiAmp(Player(list(tracks), engine))
    async with app.run_test(size=(100, 32)) as pilot:
        await settle(pilot)
        assert app.playlist == "" and "3 of 8" in screen_text(app)


async def test_the_window_can_be_clicked_and_be_small(app, tracks):
    for number in range(30):
        playlists.add(f"List {number:02}", tracks[number % 8])
    async with app.run_test(size=(40, 12)) as pilot:
        await pilot.press("m", *["down"] * 30)
        await settle(pilot)
        assert "List 29" in screen_text(app) and "All songs" not in screen_text(app)
        await pilot.double_click("#rows", offset=(3, 0))
        await settle(pilot)
        assert app.playlist.startswith("List ") and app.playlist != "List 29"


async def test_a_failure_is_said(app, player, tracks, monkeypatch):
    playlists.add("Trip", tracks[0])
    playlists.add("Trip", tracks[1])
    monkeypatch.setattr(playlists, "write_json", lambda *_: False)
    async with app.run_test(size=(100, 32)) as pilot:
        app.open_playlist("Trip")
        for keys, words in [(["delete"], "Not removed"), (["shift+down"], "Not moved"),
                            (["down", "a", "n", "x", "enter"], "Not added"),
                            (["m", "n", "x", "enter", "escape"], "That did not work"),
                            (["m", "delete", "y", "escape"], "Not deleted")]:
            await pilot.press(*keys)
            await settle(pilot)
            assert words in screen_text(app), keys
        assert names(player.tracks) == ["01.mp3", "02.flac"] and app.playlist == "Trip"
