from pathlib import Path

import pytest

from asciiamp.engine import AudioDeviceError
from asciiamp.library import Track, find_tracks, scan
from asciiamp.player import Player
from asciiamp.ui import AsciiAmp, HelpScreen, VisualizerView
from asciiamp.visualizer import MODES


def screen_text(app) -> str:
    strips = app.screen._compositor.render_strips()
    return "\n".join("".join(segment.text for segment in strip) for strip in strips)


@pytest.fixture
def player(engine, music):
    return Player(scan(music)[0], engine)


@pytest.fixture
def app(player):
    return AsciiAmp(player)


async def settle(pilot):
    """Let the interface notice what the player did."""
    await pilot.pause()
    pilot.app.poll()
    await pilot.pause()


async def test_starts_playing_and_everything_is_ascii(app):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        text = screen_text(app)
        assert text.isascii()
        for part in ("Neon Backspace", "The Carriage Returns", "PLAYING", "1 of 8",
                     "volume [########--]  80%", "TRACKS", "? help", "Null & Void"):
            assert part in text
        await pilot.press("question_mark")
        await settle(pilot)
        assert screen_text(app).isascii()


async def test_playback_keys(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.press("space")
        assert not player.engine.playing
        await settle(pilot)
        assert "PAUSED" in screen_text(app)
        await pilot.press("space", "n", "n", "p")
        assert player.engine.playing and player.loaded.path.name == "02.flac"
        await pilot.press("right")
        assert player.engine.position == pytest.approx(5, abs=0.1)
        await pilot.press("left")
        assert player.engine.position == pytest.approx(0, abs=0.1)
        await pilot.press("subtract", "subtract", "add")  # the numpad
        assert player.engine.volume == pytest.approx(0.75)
        await pilot.press("minus", "plus", "plus")  # the same in older terminals
        assert player.engine.volume == pytest.approx(0.8)
        await pilot.press("equals_sign", "underscore")
        assert player.engine.volume == pytest.approx(0.8)
        await pilot.press("s", "r")
        assert player.playlist.shuffle and player.playlist.repeat == "all"
        await settle(pilot)
        assert "shuffle on   repeat all" in screen_text(app)


async def test_visualizer_moves_switches_and_settles(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        view = app.query_one(VisualizerView)
        player.engine.pull(44100)
        for title in [*(mode.upper() for mode in MODES), "BARS"]:
            view.advance()
            await settle(pilot)
            text = screen_text(app)
            assert f"- {title} -" in text and text.isascii()
            await pilot.press("v")
        assert view.visualizer.mode == "waveform"
        # Once paused, the picture comes to rest and stops being redrawn.
        await pilot.press(*["v"] * (len(MODES) - 1), "space")
        assert view.visualizer.mode == "bars"
        player.engine.pull(44100)
        for _ in range(80):
            view._last -= 0.05
            view.advance()
        rest = view._frame
        view.advance()
        assert (view._frame.chars == rest.chars).all()


async def test_list_navigation_and_enter(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("down", "down", "enter")
        assert player.loaded.path.name == "03.ogg"
        await pilot.press("end")
        assert app.list.selected == 7
        await pilot.press("down", "home", "up")
        assert app.list.selected == 0


async def test_cursor_follows_music_unless_moved_away(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("n")
        await settle(pilot)
        assert app.list.selected == 1
        await pilot.press("end", "n")
        await settle(pilot)
        assert app.list.selected == 7 and player.loaded_index == 2


async def test_search_types_filters_and_plays(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        await pilot.press("slash", *"carriage", "space", "s")
        await settle(pilot)
        # Letters and space went to the box, not to the player.
        assert player.engine.playing and not player.playlist.shuffle
        assert app.list.rows == [0, 2]
        assert "TRACKS 2/8" in screen_text(app)
        await pilot.press("down", "enter")
        assert player.loaded.path.name == "03.ogg"
        await pilot.press("s")  # keys control playback again
        assert player.playlist.shuffle
        await pilot.press("escape")
        await settle(pilot)
        assert len(app.list.rows) == 8 and app.list.selected == 2


async def test_tags_arrive_in_the_background_and_become_searchable(engine, music):
    tracks, _ = find_tracks(music)
    assert tracks[0].title == "01"  # only the filename is known at first
    app = AsciiAmp(Player(tracks, engine))
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.press("slash", *"neon")
        for _ in range(100):
            await pilot.pause(0.02)
            if app._tagged_shown == len(tracks):
                break
        await settle(pilot)
        assert app.list.rows == [0]  # found, although the tag came after typing
        assert screen_text(app).count("Neon Backspace") == 2
        assert "reading" not in screen_text(app)


async def test_search_without_matches(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.press("slash", *"zzz", "enter", "up", "down", "pagedown")
        await settle(pilot)
        assert "No songs match" in screen_text(app)
        assert player.loaded.path.name == "01.mp3"


async def test_search_ignores_accents_and_case(engine):
    tracks = [Track(Path("a.mp3"), "Reggaet\u00f3n Lento", "CNCO"),
              Track(Path("b.mp3"), "Other", "Someone")]
    app = AsciiAmp(Player(tracks, engine))
    async with app.run_test() as pilot:
        await pilot.press("slash", *"REGGAETON")
        await settle(pilot)
        assert app.list.rows == [0]


async def test_help_opens_and_closes(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        for key in ("escape", "q", "question_mark"):
            await pilot.press("question_mark")
            await settle(pilot)
            assert isinstance(app.screen, HelpScreen)
            assert "play / pause" in screen_text(app)
            await pilot.press(key)
            await settle(pilot)
            assert not isinstance(app.screen, HelpScreen)
        assert app.is_running and player.engine.playing


async def test_broken_track_is_reported_and_marked(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        app.list.select(5)
        await pilot.press("enter")
        await settle(pilot)
        text = screen_text(app)
        assert "! Skipped 07 empty.flac: not a readable audio file" in text
        assert "x  6 " in text and "x  7 " in text
        assert player.loaded.path.name == "08 cut short.flac"


async def test_next_track_starts_when_one_ends(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        player.engine.pull_to_end()
        await settle(pilot)
        assert player.loaded.path.name == "02.flac"
        assert "Tilde Pool" in screen_text(app)


async def test_missing_sound_output_is_explained(app, player, monkeypatch):
    def no_device():
        raise AudioDeviceError("cannot open the sound output: none found")

    monkeypatch.setattr(player.engine, "_ensure_stream", no_device)
    async with app.run_test(size=(80, 30)) as pilot:
        await settle(pilot)
        assert "cannot open the sound output" in screen_text(app)
        assert not player.engine.playing
        monkeypatch.undo()
        await pilot.press("space")
        assert player.engine.playing


async def test_resizing_from_huge_to_tiny(app):
    sizes = [(200, 60), (80, 24), (45, 20), (44, 10), (30, 12), (12, 6), (3, 2),
             (1, 1), (80, 30)]
    async with app.run_test(size=(80, 30)) as pilot:
        for size in sizes:
            await pilot.resize_terminal(*size)
            await settle(pilot)
            await pilot.press("down", "slash", "a", "escape", "question_mark")
            await settle(pilot)
            await pilot.press("escape")
            lines = screen_text(app).splitlines()
            assert all(len(line) <= size[0] for line in lines)
            assert screen_text(app).isascii()
        await settle(pilot)
        assert "Neon Backspace" in screen_text(app)


@pytest.mark.parametrize("size", [(24, 6), (30, 10), (30, 12), (46, 14), (57, 20)])
async def test_small_windows_show_whole_lines(app, size):
    async with app.run_test(size=size) as pilot:
        await settle(pilot)
        lines = screen_text(app).splitlines()
        assert len(lines) == size[1]
        assert lines[3].startswith("| 00:00 [>") and "] 00:06 |" in lines[3]
        assert "off" in lines[4].rstrip(" |")[-4:]  # the repeat setting is not cut
        assert ("TITLE" in screen_text(app)) == (size[1] >= 11)


async def test_resizing_while_help_is_open(app):
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.press("question_mark")
        for size in [(20, 5), (120, 40), (50, 12), (100, 34)]:
            await pilot.resize_terminal(*size)
            await settle(pilot)
            assert isinstance(app.screen, HelpScreen) and screen_text(app).isascii()
        await pilot.press("escape")
        await settle(pilot)
        lines = screen_text(app).splitlines()
        assert len(lines) == 34 and {len(line) for line in lines} == {100}
        assert "- BARS -" in screen_text(app) and "Neon Backspace" in screen_text(app)


async def test_very_small_window_says_so_and_keeps_playing(app, player):
    async with app.run_test(size=(20, 5)) as pilot:
        await settle(pilot)
        assert "window too small" in screen_text(app)
        await pilot.press("n")
        assert player.loaded.path.name == "02.flac"
        await pilot.resize_terminal(80, 30)
        await settle(pilot)
        assert "Tilde Pool" in screen_text(app)


async def test_long_list_scrolls_and_wide_titles_stay_aligned(engine):
    tracks = [Track(Path(f"{i}.mp3"), "\u97f3\u697d " * 30, "\u5927" * 50, duration=61)
              for i in range(5000)]
    app = AsciiAmp(Player(tracks, engine))
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.press("end")
        await settle(pilot)
        rows = [s for s in app.screen._compositor.render_strips()]
        assert {strip.cell_length for strip in rows} == {80}
        assert " 5000 " in screen_text(app)


async def test_visualizer_repaints_only_what_changed_but_shows_everything(
    app, player, monkeypatch
):
    monkeypatch.setattr("asciiamp.panels.FRAME_RATE", 0.001)  # only by hand
    async with app.run_test(size=(80, 30)) as pilot:
        view = app.query_one(VisualizerView)

        def picture() -> list[str]:
            return screen_text(app).split("\n")[view.region.y : view.region.bottom]

        for mode in MODES:
            app.look.options["visualizer"] = mode
            app.look_changed()
            for _ in range(5):
                player.engine.pull(1470)
                view.advance()
                await pilot.pause()
                before = picture()
                view.refresh()
                await pilot.pause()
                assert picture() == before


async def test_visualizer_sleeps_when_paused_and_wakes_up(app, player, monkeypatch):
    async with app.run_test(size=(80, 30)) as pilot:
        view = app.query_one(VisualizerView)
        await pilot.press("space")
        player.engine.pull(44100)
        view.advance()
        drawn = []
        draw = view.visualizer.draw
        monkeypatch.setattr(
            view.visualizer, "draw", lambda *a: drawn.append(1) or draw(*a)
        )
        view._awake -= 60
        view.advance()
        assert not drawn
        await pilot.press("v")  # another picture is still drawn
        view.advance()
        assert drawn
        view._awake -= 60
        drawn.clear()
        await pilot.press("space")
        view.advance()
        assert drawn


async def test_nothing_is_drawn_while_the_window_is_minimized(app, player, monkeypatch):
    async with app.run_test(size=(80, 30)) as pilot:
        view = app.query_one(VisualizerView)
        monkeypatch.setattr("asciiamp.panels.window_minimized", lambda: True)
        await pilot.pause()
        before = view._frame
        player.engine.pull(8192)
        view.advance()
        assert view._frame is before and player.engine.playing
        monkeypatch.setattr("asciiamp.panels.window_minimized", lambda: False)
        view.advance()
        assert view._frame is not before


async def test_visualizer_takes_on_new_colors_while_asleep(app, player):
    async with app.run_test(size=(80, 30)) as pilot:
        view = app.query_one(VisualizerView)
        await pilot.press("space")
        view._awake -= 60
        await pilot.pause()
        app.look.options["theme"] = "paper"
        app.look_changed()
        await pilot.pause()
        assert view._painted[0] == [view.rich_style + style for style in view._styles]
