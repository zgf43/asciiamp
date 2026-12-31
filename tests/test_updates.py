"""Updating the app. A folder stands in for the place where the user keeps it."""

import hashlib
import io
import json
import sys
import time
import urllib.error
from types import SimpleNamespace

import pytest

from asciiamp import __main__ as start
from asciiamp import __version__, standalone, ui, updates
from asciiamp.library import scan
from asciiamp.player import Player
from asciiamp.process import Task
from asciiamp.ui import AsciiAmp
from asciiamp.windows import UpdateScreen
from test_standalone import World
from test_ui import screen_text


class Site:
    """Plays the part of GitHub, and of the new program when it is tried."""

    def __init__(self):
        self.version, self.program, self.online = "99.10.0", b"new", True
        self.said, self.urls = None, []

    def open(self, url):
        self.urls.append(url)
        if not self.online:
            raise urllib.error.URLError("offline")
        digest = hashlib.sha256(self.program).hexdigest()
        assets = [{"name": "asciiamp-visualizer.exe", "digest": f"sha256:{digest}", "size": 24_000_000},
                  {"name": "asciiamp.exe", "digest": f"sha256:{digest}", "size": 28_700_000}]
        latest = {"tag_name": f"v{self.version}", "assets": assets}
        reply = io.BytesIO(json.dumps(latest).encode() if url == updates.LATEST else self.program)
        reply.headers = {"Content-Length": str(len(self.program))}
        return reply

    def run(self, task, command, on_line):
        assert command[1:] == ["--version"]
        on_line(self.said or f"asciiamp {self.version}")
        return 0, ""


@pytest.fixture
def site(monkeypatch):
    site = Site()
    monkeypatch.setattr(updates, "_open", site.open)
    monkeypatch.setattr(Task, "run", lambda *args: site.run(*args))
    return site


@pytest.fixture
def exe(tmp_path, monkeypatch):
    """The app as the user has it, under a name of their own."""
    exe = tmp_path / "home" / "my player.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"old")
    monkeypatch.setattr(sys, "executable", str(exe))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setenv("PYINSTALLER_RESET_ENVIRONMENT", "")  # so that it is put back
    return exe


@pytest.fixture
def app(engine, music):
    return AsciiAmp(Player(scan(music)[0], engine), folder=music)


async def until(pilot, check):
    deadline = time.monotonic() + 5
    while not check():
        assert time.monotonic() < deadline, "it never happened"
        await pilot.pause(0.02)


@pytest.mark.parametrize("version, is_newer", [
    (__version__, False), ("0.9.9", False), ("1.2.99", False), ("1.10.0", True), ("2.0", True),
])
def test_only_newer_versions_count(site, version, is_newer):
    site.version = version
    assert (updates.newer(updates.PLAYER) is not None) == is_newer


async def test_updating_from_the_app(site, exe, app):
    async with app.run_test(size=(80, 30)) as pilot:
        await until(pilot, lambda: app.status.offer)
        assert app.status.offer == "u update to 99.10.0" and "Press u" in app.status.message
        assert site.urls == [updates.LATEST]  # nothing is fetched without a yes
        await pilot.press("u")
        assert isinstance(app.screen, UpdateScreen)
        await pilot.press("y")
        await until(pilot, lambda: app.new_program)
    assert site.urls[1:] == [updates.FILES + "v99.10.0/asciiamp.exe"]
    assert app.new_program.read_bytes() == b"new" and exe.read_bytes() == b"old"


@pytest.fixture
def visualizer():
    listener = World().listener
    assert not listener.playing  # this connects
    return standalone.StandaloneVisualizer(listener, SimpleNamespace(title="Odd song", artist=""))


@pytest.mark.parametrize("width", [100, 60])
async def test_updating_the_visualizer(site, exe, visualizer, width):
    async with visualizer.run_test(size=(width, 30)) as pilot:
        await until(pilot, lambda: visualizer.status.offer)
        visualizer.status.flash("")  # the offer stays when the message has gone
        await pilot.pause()
        text = screen_text(visualizer)
        assert "u update to 99.10.0" in text and "Odd song" in text
        assert ("q quit" in text) == (width == 100)
        await pilot.press("u")
        assert "24 MB" in screen_text(visualizer)
        await pilot.press("y")
        await until(pilot, lambda: visualizer.new_program)
    assert site.urls[1:] == [updates.FILES + "v99.10.0/asciiamp-visualizer.exe"]
    assert visualizer.new_program.read_bytes() == b"new" and exe.read_bytes() == b"old"


async def test_the_visualizer_with_python_stays_offline(site, visualizer):
    async with visualizer.run_test(size=(100, 30)) as pilot:
        await pilot.press("u")
        await pilot.pause(0.1)
        assert "Python" in visualizer.status.message and site.urls == []


@pytest.mark.parametrize("works", [True, False])
def test_the_visualizer_goes_on_if_the_update_cannot_be_installed(monkeypatch, works):
    def install(program):
        if not works:
            raise OSError("no")

    def run(app):
        runs.append(app)
        app.new_program = "new.exe" if len(runs) == 1 else None

    runs, messages = [], []
    monkeypatch.setattr(sys, "argv", ["asciiamp-visualizer"])
    monkeypatch.setattr(standalone, "Listener", lambda: SimpleNamespace(delays={}, close=list))
    monkeypatch.setattr(standalone, "Song", lambda: SimpleNamespace(close=list))
    monkeypatch.setattr(standalone.StandaloneVisualizer, "run", run)
    monkeypatch.setattr(updates, "install", install)
    monkeypatch.setattr(standalone, "show_message", messages.append)
    assert standalone.main() == 0
    assert len(messages) == (not works) and len(runs) == (1 if works else 2)


async def test_saying_no(site, exe, app):
    async with app.run_test(size=(80, 30)) as pilot:
        await until(pilot, lambda: app.status.offer)
        await pilot.press("u", "n")
        assert not isinstance(app.screen, UpdateScreen) and app.player.engine.playing
    assert app.new_program is None and len(site.urls) == 1
    assert [f.name for f in exe.parent.iterdir()] == [exe.name]


async def test_the_offer_does_not_hide_another_message(site, exe, engine, music):
    app = AsciiAmp(Player(scan(music)[0], engine), "3 files were left out", music)
    async with app.run_test(size=(80, 30)) as pilot:
        await until(pilot, lambda: app.status.offer)
        assert "3 files" in app.status.message


async def test_no_internet_is_only_mentioned_when_asked(site, exe, app):
    site.online = False
    async with app.run_test(size=(80, 30)) as pilot:
        await until(pilot, lambda: site.urls)
        await pilot.pause(0.1)
        assert not app.status.message and not app.status.offer
        await pilot.press("u")
        await until(pilot, lambda: "Could not look" in app.status.message)


async def test_with_python_nothing_goes_online(site, app):
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.press("u")
        await pilot.pause(0.1)
        assert "Python" in app.status.message and site.urls == []


@pytest.mark.parametrize("damage, why", [
    ({"program": b"cut sh"}, "damaged"),
    ({"said": "asciiamp 1.0.0"}, "does not run"),
    ({"online": False}, "offline"),
])
def test_a_bad_update_is_thrown_away(site, exe, damage, why):
    release = updates.newer(updates.PLAYER)
    vars(site).update(damage)
    update = updates.Update(release)
    deadline = time.monotonic() + 5
    while not update.message.startswith("Not updated") or len(list(exe.parent.iterdir())) > 1:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    assert why in update.message and update.program is None and exe.read_bytes() == b"old"


def test_installing_and_tidying(exe, monkeypatch):
    new, started = updates._beside(".update.exe"), []
    new.write_bytes(b"new")
    monkeypatch.setattr(updates.subprocess, "Popen", lambda cmd, **_: started.append(cmd))
    updates.install(new)
    assert exe.read_bytes() == b"new" and started == [[str(exe)]]
    updates.tidy()
    assert [f.name for f in exe.parent.iterdir()] == [exe.name]


@pytest.mark.parametrize("blocked", [True, False])
def test_the_old_version_comes_back_if_installing_fails(exe, monkeypatch, blocked):
    def refuse(*_, **__):
        raise OSError("blocked by the virus scanner")

    new = updates._beside(".update.exe")
    if blocked:  # otherwise the new program has disappeared
        new.write_bytes(b"new")
    monkeypatch.setattr(updates.subprocess, "Popen", refuse)
    with pytest.raises(OSError):
        updates.install(new)
    assert [f.name for f in exe.parent.iterdir()] == [exe.name] and exe.read_bytes() == b"old"


@pytest.mark.parametrize("works", [True, False])
def test_the_player_goes_on_if_the_update_cannot_be_installed(music, monkeypatch, works):
    from asciiamp import engine, mediakeys

    from conftest import PulledEngine

    def install(program):
        if not works:
            raise OSError("no")

    def run(app):
        app.new_program = music / "new.exe"

    messages = []
    monkeypatch.setattr(engine, "AudioEngine", PulledEngine)
    monkeypatch.setattr(mediakeys, "MediaKeys", lambda: type("Keys", (), {"close": print})())
    monkeypatch.setattr(ui.AsciiAmp, "run", run)
    monkeypatch.setattr(updates, "install", install)
    monkeypatch.setattr(start, "show_message", messages.append)
    assert start.play(music) == (0, None if works else music)
    assert len(messages) == (not works)


def test_an_update_can_ask_which_version_it_is(capsys, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["asciiamp", "--version"])
    for main in (start.main, standalone.main):
        assert main() == 0
        assert capsys.readouterr().out == f"asciiamp {__version__}\n"
