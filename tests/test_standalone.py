from types import SimpleNamespace

import numpy as np
import pytest

from asciiamp import settings
from asciiamp.listener import KEEP, RATE, Listener
from asciiamp.standalone import StandaloneVisualizer
from asciiamp.visualizer import MODES
from test_ui import screen_text


class Sound:
    """A sound output that tests can feed."""

    def __init__(self):
        self.blocks, self.fails, self.closed = [], False, False

    def read(self):
        if self.fails:
            raise OSError("unplugged")
        blocks, self.blocks = self.blocks, []
        return blocks

    def close(self):
        self.closed = True


class World:
    def __init__(self):
        self.now, self.output, self.opened, self.refuses = 0.0, "speakers", [], False
        self.listener = Listener(self.open, lambda: self.output, lambda: self.now)

    def open(self):
        if self.refuses:
            raise OSError("in use")
        self.opened.append(Sound())
        return self.opened[-1]

    def feed(self, level=0.5, count=480):
        self.opened[-1].blocks.append(np.full(count, level, np.float32))


@pytest.fixture
def world():
    w = World()
    assert not w.listener.playing  # this connects
    return w


def test_keeps_the_newest_sound_in_order(world):
    world.feed(0.1)
    world.feed(0.2)
    assert world.listener.playing
    recent = world.listener.recent(960)
    assert recent[:480] == pytest.approx(0.35) and recent[480:] == pytest.approx(0.7)
    world.feed(0.3, KEEP * 3)  # as after the window was minimized
    assert world.listener.recent(4096) == pytest.approx(0.7)


def test_the_volume_of_the_app_does_not_matter(world):
    for volume in (1, 0.02):
        world.now += 60  # by then the louder sound is forgotten
        world.feed(volume)
        world.listener.playing
        assert world.listener.recent(480) == pytest.approx(0.7, rel=0.05)
    world.now += 60
    world.feed(0.00005)  # noise is not music
    assert not world.listener.playing and world.listener.recent(480).max() < 0.02


def test_silence_counts_as_stopped(world):
    world.feed()
    assert world.listener.playing
    world.now = 0.5  # Windows sends nothing while nothing plays
    assert world.listener.playing and not world.listener.recent(4096).any()
    for world.now in (0.9, 1.2):  # some apps go on sending silence
        world.feed(0)
        playing = world.listener.playing
    assert not playing


def test_follows_the_output_and_survives_losing_it(world):
    world.output, world.now = "headphones", 1.1
    assert not world.listener.playing
    assert len(world.opened) == 2 and world.opened[0].closed
    world.opened[1].fails = True
    assert not world.listener.playing and not world.listener.connected
    world.output, world.now = None, 2.2
    assert not world.listener.recent(256).any() and not world.listener.connected
    world.output, world.refuses, world.now = "speakers", True, 3.3
    assert not world.listener.playing and not world.listener.connected
    world.refuses, world.now = False, 4.4
    world.listener.playing
    assert world.listener.connected and len(world.opened) == 3


def make_app(world, title="", artist=""):
    return StandaloneVisualizer(world.listener, SimpleNamespace(title=title, artist=artist))


@pytest.mark.parametrize("size", [(100, 30), (40, 10), (12, 3)])
async def test_shows_the_picture_and_the_song(world, size):
    noise = np.random.default_rng(1).normal(0, 0.2, 4096).astype(np.float32)
    async with make_app(world, "[b]Odd[/b] song", "Someone").run_test(size=size) as pilot:
        for _ in range(4):
            world.opened[-1].blocks.append(noise)
            await pilot.pause(0.05)
        text = screen_text(pilot.app)
        assert text.isascii() and "BARS"[: size[0] - 6] in text
        if size[0] >= 40:
            assert "[b]Odd[/b] song - Someone" in text and "#" in text
        assert ("q quit" in text) == (size[0] == 100)


async def test_says_what_is_missing(world):
    app = make_app(world)
    async with app.run_test(size=(80, 20)) as pilot:
        await pilot.pause()
        assert "Play something in any app" in screen_text(app)
        world.output, world.now = None, 5
        await pilot.pause(1.2)
        assert "No sound output found" in screen_text(app)


async def test_keys_and_own_look(world):
    settings.save("look", {"theme": "ocean", "visualizer": "off"})
    app = make_app(world)
    async with app.run_test(size=(100, 30)) as pilot:
        assert app.look.theme == "ocean"  # starts out like the player
        await pilot.press("left")
        assert app.look["visualizer"] == MODES[-1]
        for mode in MODES:
            await pilot.press("v")
            assert mode.upper() in screen_text(app)
        await pilot.press("c", "right")
        assert app.look.theme == "purple" and "visual size" not in screen_text(app)
        await pilot.press(*["down"] * 30, "right", "escape")
        assert app.look["frames"] == "round"
    assert settings.read()["look"]["theme"] == "ocean"  # the player keeps its look
    assert make_app(world).look.theme == "purple"


def test_listens_at_the_rate_the_pictures_expect(world):
    assert world.listener.samplerate == RATE
