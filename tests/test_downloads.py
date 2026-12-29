"""Searching and downloading, with a stand-in for yt-dlp and no internet."""

import ctypes
import hashlib
import io
import os
import random
import shutil
import sys
import tempfile
import time
import urllib.error
from pathlib import Path

import pytest

from asciiamp import ui, windows
from asciiamp.downloads import Downloader, DownloadError, Result, Search, YtDlp
from asciiamp.library import Track, find_tracks, scan
from asciiamp.player import Player, Playlist
from asciiamp.process import Cancelled, Task
from asciiamp.ui import AsciiAmp, DownloadScreen

FAKE = [sys.executable, str(Path(__file__).with_name("fake_ytdlp.py"))]


class FakeTool(YtDlp):
    def __init__(self, folder):
        super().__init__(folder)
        self.command = FAKE

    def prepare(self, task, report, force=False):
        return False


@pytest.fixture
def tool(tmp_path):
    return FakeTool(tmp_path)


@pytest.fixture(autouse=True)
def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(shutil, "which", lambda name: "ffmpeg")
    (tmp_path / "temp").mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "temp"))


def wait(condition, seconds=10):
    end = time.monotonic() + seconds
    while not condition():
        assert time.monotonic() < end, "took too long"
        time.sleep(0.01)


def song(video_id="aaaaaaaaaaa"):
    return Result(video_id, f"https://example.com/{video_id}", "Song")


def is_running(pid):
    kernel = ctypes.WinDLL("kernel32")
    handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
    if not handle:
        return False
    waiting = kernel.WaitForSingleObject(handle, 0) == 0x102
    kernel.CloseHandle(handle)
    return waiting


# ---------------------------------------------------------------- searching


def test_search_leaves_out_live_streams_and_channels(tool):
    search = Search("song", tool)
    wait(lambda: search.done)
    assert [r.id for r in search.results] == ["aaaaaaaaaaa", "broken00000", "bbbbbbbbbbb"]
    first = search.results[0]
    assert first.title == "Artíst - Söng 音 [31m" and first.duration == 125
    assert first.channel == "Some Channel"


@pytest.mark.parametrize(
    "text, message",
    [
        ("none", "Nothing found"),
        ("offline", "No internet connection"),
        ("https://example.com/playlist", "whole playlist"),
        ("https://example.com/live", "live stream"),
    ],
)
def test_search_problems_are_explained(tool, text, message):
    search = Search(text, tool)
    wait(lambda: search.done)
    assert message in search.message and search.results == []


def test_a_link_gives_one_song(tool):
    search = Search(" https://example.com/x ", tool)
    wait(lambda: search.done)
    assert [r.title for r in search.results] == ["Linked"]


def test_text_is_never_taken_for_an_option(tool):
    search = Search("--exec calc", tool)  # the stand-in checks for "--"
    wait(lambda: search.done)
    assert len(search.results) == 3


def test_cancelled_search_ends_at_once(tool):
    search = Search("slow", tool)
    time.sleep(0.3)
    search.cancel()
    wait(lambda: search.done, 2)


# -------------------------------------------------------------- downloading


def test_songs_arrive_in_the_folder(tool, tmp_path):
    folder = tmp_path / "Música"
    folder.mkdir()
    loader = Downloader(folder, tool)
    loader.add(song())
    loader.add(song())  # twice by mistake
    loader.add(song("bbbbbbbbbbb"))
    assert "(+1 waiting)" in loader.summary
    first, second = loader.finished.get(timeout=10), loader.finished.get(timeout=10)
    assert (first.state, second.state) == ("saved", "saved") and not loader.active
    assert first.track.artist == "Artíst" and first.track.title == "Söng 音"
    assert first.track.duration == 3 and first.track.path.parent == folder
    assert len(list(folder.iterdir())) == 2 and loader.summary == ""
    assert not list((tmp_path / "temp").iterdir())
    loader.close()


def test_a_failure_is_explained_and_can_be_retried(tool, tmp_path):
    loader = Downloader(tmp_path, tool)
    for _ in range(2):
        loader.add(song("broken00000"))
        failed = loader.finished.get(timeout=10)
        assert failed.state == "failed" and failed.error == "Video unavailable"
    loader.close()


def test_missing_ffmpeg_is_explained(tool, tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    loader = Downloader(tmp_path, tool)
    loader.add(song())
    assert "ffmpeg" in loader.finished.get(timeout=10).error
    loader.close()


def test_closing_ends_the_helpers_too(tool, tmp_path):
    loader = Downloader(tmp_path, tool)
    loader.add(song("slow"))
    pid_file = tmp_path / "helper.pid"
    wait(lambda: pid_file.exists() and pid_file.read_text())
    pid = int(pid_file.read_text())
    assert is_running(pid)
    loader.close()
    wait(lambda: not is_running(pid), 3)
    assert not list((tmp_path / "temp").iterdir())


# ------------------------------------------------------ yt-dlp's own updates


class Site:
    """Plays the part of the download page."""

    def __init__(self, monkeypatch):
        self.program, self.sums, self.online, self.requests = b"new", None, True, []
        monkeypatch.setattr(YtDlp, "_open", staticmethod(self.open))

    def open(self, name):
        self.requests.append(name)
        if not self.online:
            raise urllib.error.URLError("offline")
        digest = self.sums or hashlib.sha256(self.program).hexdigest()
        text = f"{'0' * 64}  yt-dlp\n{digest}  yt-dlp.exe\n".encode()
        reply = io.BytesIO(text if name == "SHA2-256SUMS" else self.program)
        reply.headers = {"Content-Length": str(len(self.program))}
        return reply


@pytest.fixture
def site(monkeypatch):
    return Site(monkeypatch)


def test_the_first_use_fetches_yt_dlp(site, tmp_path):
    tool, said = YtDlp(tmp_path / "new"), []
    assert tool.prepare(Task(), said.append)
    assert tool.exe.read_bytes() == b"new" and said == ["Getting yt-dlp 100%"]
    site.requests.clear()
    assert not tool.prepare(Task(), said.append) and site.requests == []


def test_old_copies_are_checked_once_a_day(site, tmp_path):
    tool = YtDlp(tmp_path)
    tool.exe.write_bytes(b"new")
    os.utime(tool.exe, (1, 1))
    assert not tool.prepare(Task(), print)  # still the newest
    assert not tool.prepare(Task(), print)
    assert site.requests == ["SHA2-256SUMS"]
    site.program = b"newer"
    assert tool.prepare(Task(), print, force=True)
    assert tool.exe.read_bytes() == b"newer"


def test_damaged_or_missing_yt_dlp_is_never_used(site, tmp_path):
    tool = YtDlp(tmp_path)
    site.sums = "1" * 64
    with pytest.raises(DownloadError, match="damaged"):
        tool.prepare(Task(), print)
    site.online = False
    with pytest.raises(DownloadError, match="Could not get yt-dlp"):
        tool.prepare(Task(), print)
    assert not [f for f in tmp_path.iterdir() if f.is_file()]
    tool.exe.write_bytes(b"old")
    assert not tool.prepare(Task(), print, force=True)  # offline: keep the old one
    assert tool.exe.read_bytes() == b"old"


def test_cancelling_while_yt_dlp_arrives(site, tmp_path):
    task = Task()
    task.cancel()
    with pytest.raises(Cancelled):
        YtDlp(tmp_path).prepare(task, print)
    assert not [f for f in tmp_path.iterdir() if f.is_file()]


def test_a_failure_is_retried_only_with_a_newer_yt_dlp(tmp_path, monkeypatch):
    tool, runs, updates = FakeTool(tmp_path), [], [False, True, False]
    monkeypatch.setattr(tool, "prepare", lambda *a, **k: updates.pop(0))
    monkeypatch.setattr(Task, "run", lambda *a: runs.append(1) or (1, "ERROR: no"))
    with pytest.raises(DownloadError, match="^no$"):
        tool.run([], Task(), print, print)
    assert len(runs) == 2


# ---------------------------------------------------- the player and window


def test_added_songs_join_the_order():
    playlist = Playlist(3)
    playlist.jump(2)
    playlist.add()
    assert playlist.advance() == 3
    for seed in range(20):
        playlist = Playlist(5, random.Random(seed))
        playlist.toggle_shuffle()
        heard = [playlist.current, playlist.advance()]
        playlist.add()
        heard += [playlist.advance() for _ in range(4)]
        assert sorted(heard) == list(range(6)) and playlist.advance() is None


def test_knows_which_songs_are_there(engine):
    player = Player([Track(Path("A - B [aaaaaaaaaaa].opus"), "B")], engine)
    assert player.has("aaaaaaaaaaa") and not player.has("bbbbbbbbbbb")


def screen_text(app) -> str:
    strips = app.screen._compositor.render_strips()
    return "\n".join("".join(segment.text for segment in strip) for strip in strips)


async def until(pilot, condition):
    for _ in range(200):
        if condition():
            return
        await pilot.pause(0.05)
    raise AssertionError("took too long:\n" + screen_text(pilot.app))


@pytest.fixture
def app(engine, music, tmp_path, tool):
    folder = tmp_path / "songs"
    folder.mkdir()
    app = AsciiAmp(Player(scan(music)[0], engine), folder=folder)
    app.downloads.tool = tool
    return app


async def test_search_pick_and_download(app):
    before = len(app.player.tracks)
    async with app.run_test(size=(90, 30)) as pilot:
        await pilot.press("d", *"good song", "enter")
        await until(pilot, lambda: "Second Song" in screen_text(app))
        assert "Enter downloads" in screen_text(app)
        playing = app.player.loaded_index
        await pilot.press("enter")
        await until(pilot, lambda: "saved" in screen_text(app))
        await until(pilot, lambda: len(app.player.tracks) == before + 1)
        assert app.player.loaded_index == playing and app.player.engine.playing
        await pilot.press("enter")  # already there: nothing happens
        assert not app.downloads.active
        await pilot.press("escape")
        await pilot.pause(0.2)
        assert "Added" in app.status.message
        assert f"1 of {before + 1}" in screen_text(app)
        await pilot.press("end", "enter")  # and it plays
        await until(pilot, lambda: app.player.loaded_index == before)
        assert app.player.loaded.title == "Söng 音"
    assert len(find_tracks(app.downloads.folder)[0]) == 1


async def test_songs_that_are_there_are_marked_and_not_fetched_again(app, tmp_path):
    app.player.add(Track(tmp_path / "Second Song [bbbbbbbbbbb].opus", "Second Song"))
    async with app.run_test(size=(90, 30)) as pilot:
        await pilot.press("d", *"good song", "enter")
        await until(pilot, lambda: "Second Song" in screen_text(app))
        assert screen_text(app).count("have it") == 1
        await pilot.press("down", "down", "enter")
        assert not app.downloads.downloads


async def test_failed_download_is_shown(app):
    async with app.run_test(size=(90, 30)) as pilot:
        await pilot.press("d", *"x", "enter")
        await until(pilot, lambda: "Broken Song" in screen_text(app))
        await pilot.press("down", "enter")
        await until(pilot, lambda: "failed" in screen_text(app))
        await pilot.press("escape")
        await until(pilot, lambda: "Video unavailable" in app.status.message)


async def test_changing_the_text_searches_again(app):
    async with app.run_test(size=(90, 30)) as pilot:
        await pilot.press("d", *"good", "enter")
        await until(pilot, lambda: "Second Song" in screen_text(app))
        await pilot.press(*" none")
        assert "Enter searches" in screen_text(app)
        await pilot.press("enter")
        await until(pilot, lambda: "Nothing found" in screen_text(app))
        assert not app.downloads.downloads


async def test_keys_typed_there_do_not_control_the_player(app):
    async with app.run_test(size=(90, 30)) as pilot:
        await pilot.press("d", *"q n s")
        assert isinstance(app.screen, DownloadScreen)
        assert app.screen.input.value == "q n s"
        assert not app.player.playlist.shuffle


async def test_opening_a_folder_waits_for_downloads(app, monkeypatch):
    monkeypatch.setattr(ui, "choose_folder", lambda *_: pytest.fail("asked"))
    async with app.run_test(size=(90, 30)) as pilot:
        app.downloads.add(song("slow"))
        await pilot.press("o")
        assert "Still downloading" in app.status.message


async def test_paste_comes_from_windows(app, monkeypatch):
    monkeypatch.setattr(windows, "clipboard_text", lambda: "https://example.com/x\nmore")
    async with app.run_test(size=(90, 30)) as pilot:
        await pilot.press("d", "ctrl+v")
        assert app.screen.input.value == "https://example.com/x"


@pytest.mark.parametrize("size", [(24, 6), (40, 12), (200, 60)])
async def test_the_window_fits_and_survives_resizing(app, size):
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.press("d", *"good", "enter")
        await until(pilot, lambda: "Second Song" in screen_text(app))
        await pilot.resize_terminal(*size)
        await pilot.press("down", "down")
        await pilot.pause(0.2)
        text = screen_text(app)
        assert "> Second" in text or "> Secon" in text
        assert all(len(line) <= size[0] for line in text.splitlines())
        assert app.is_running
