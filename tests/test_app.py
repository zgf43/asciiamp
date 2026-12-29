"""Starting the app, choosing folders and remembering them."""

import sys

import pytest

from asciiamp import __main__ as start
from asciiamp import folders, settings, ui
from asciiamp.library import scan
from asciiamp.player import Player
from asciiamp.ui import AsciiAmp


@pytest.fixture
def desk(monkeypatch):
    """Records what the user would see and answers the folder dialog."""

    class Desk:
        answers, messages, played, results = [], [], [], []

    Desk.answers, Desk.messages, Desk.played, Desk.results = [], [], [], []

    def play(folder):
        Desk.played.append(folder)
        return 0, Desk.results.pop(0) if Desk.results else None

    monkeypatch.setattr(start, "choose_folder", lambda **_: Desk.answers.pop(0))
    monkeypatch.setattr(start, "show_message", Desk.messages.append)
    monkeypatch.setattr(start, "play", play)
    return Desk


def test_the_folder_is_remembered(tmp_path):
    assert folders.remembered_folder() is None
    music = tmp_path / "M\u00fasica \u97f3"
    music.mkdir()
    folders.remember_folder(music)
    assert folders.remembered_folder() == music.resolve()
    music.rmdir()
    assert folders.remembered_folder() is None


@pytest.mark.parametrize("text", ["", "{", "[]", '{"folder": 5}', "null"])
def test_damaged_settings_are_ignored(text):
    file = settings.settings_file()
    file.parent.mkdir(parents=True)
    file.write_text(text)
    assert folders.remembered_folder() is None


def test_first_start_asks_and_the_second_does_not(desk, music):
    desk.answers = [music]
    assert start.main([]) == 0
    assert start.main([]) == 0  # would fail if it asked again
    assert desk.played == [music, music.resolve()]


def test_cancelling_the_first_question_quits(desk):
    desk.answers = [None]
    assert start.main([]) == 0 and desk.played == []


def test_an_empty_folder_is_explained_and_asked_again(desk, music, tmp_path):
    desk.answers = [tmp_path, music]
    start.main([])
    assert "No MP3" in desk.messages[0] and desk.played == [music]


def test_opening_another_folder_starts_it_and_remembers_it(desk, music, tmp_path):
    first = tmp_path / "first"
    first.mkdir()
    (first / "a.mp3").write_bytes(b"x")
    desk.results = [music]
    start.main([str(first)])
    assert desk.played == [first, music]
    assert folders.remembered_folder() == music.resolve()


def test_no_sound_system_is_explained(music, monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "asciiamp.engine", None)  # makes importing fail
    prompts = []
    monkeypatch.setattr("builtins.input", prompts.append)
    monkeypatch.setattr(sys, "argv", ["asciiamp", str(music)])
    assert start.main_app() == 1
    assert "sound system could not be started" in capsys.readouterr().out
    assert "Press Enter" in prompts[0]


def test_a_song_dropped_on_the_app_is_explained_before_it_closes(tmp_path, monkeypatch, capsys):
    song = tmp_path / "song.mp3"
    song.write_bytes(b"x")
    prompts = []
    monkeypatch.setattr("builtins.input", prompts.append)
    monkeypatch.setattr(sys, "argv", ["asciiamp", str(song)])
    assert start.main_app() == 2
    assert "Not a folder" in capsys.readouterr().out and len(prompts) == 1


def test_command_line_mistakes(desk, tmp_path, capsys):
    assert start.main(["a", "b"]) == 2
    assert start.main([str(tmp_path / "missing")]) == 2
    assert "Not a folder" in capsys.readouterr().out and desk.played == []


@pytest.mark.parametrize("choice", ["other", "empty", "cancel"])
async def test_the_o_key(engine, music, tmp_path, monkeypatch, choice):
    answer = {"other": music, "empty": tmp_path, "cancel": None}[choice]
    monkeypatch.setattr(ui, "choose_folder", lambda *_: answer)
    app = AsciiAmp(Player(scan(music)[0], engine), folder=music)
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.press("o")
        await pilot.pause(0.2)
        if choice != "other":
            assert engine.playing and not app._choosing
            assert ("No MP3" in app.status.message) == (choice == "empty")
    assert app.return_value == (music if choice == "other" else None)
