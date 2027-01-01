"""Themes, own colors, layout choices, and remembering them."""

import pytest
from rich.cells import cell_len

from asciiamp import folders, settings, ui
from asciiamp.library import scan
from asciiamp.look import (
    COLORS, OPTIONS, ROWS, SYMBOLS, THEMES, Look, contrast, parse_color, readable,
)
from asciiamp.player import Player
from asciiamp.ui import AsciiAmp, CustomizeScreen, VisualizerView
from asciiamp.visualizer import MODES
from test_ui import screen_text, settle


@pytest.fixture
def player(engine, music):
    return Player(scan(music)[0], engine)


@pytest.fixture
def app(player):
    return AsciiAmp(player)


def color_of(app, text):
    """Foreground and background with which this text is on the screen."""
    for strip in app.screen._compositor.render_strips():
        for segment in strip:
            if text in segment.text:
                style = segment.style
                return tuple(c.get_truecolor().hex for c in (style.color, style.bgcolor))
    raise AssertionError(f"{text!r} is not on the screen")


async def go_to(pilot, name):
    await pilot.press(*["up"] * len(ROWS), *["down"] * ROWS.index(name))


# ------------------------------------------------------------------ the look


@pytest.mark.parametrize("theme", THEMES)
def test_every_theme_is_easy_to_read(theme):
    c = THEMES[theme]
    assert list(c) == list(COLORS)
    for behind in (c["background"], c["selected"]):
        assert contrast(c["text"], behind) >= 7
        assert contrast(c["accent"], behind) >= 3.5
        assert contrast(c["warning"], behind) >= 3
    for name in ("dim", "main"):
        assert contrast(c[name], c["background"]) >= 4
    for name in ("low", "middle", "high", "peak"):
        assert contrast(c[name], c["background"]) >= 2.5
    assert contrast(c["selected"], c["background"]) >= 1.25


@pytest.mark.parametrize(("typed", "color"), [
    ("orange", "#ffa500"), (" Light Blue ", "#add8e6"), ("ff8800", "#ff8800"),
    ("#F80", "#ff8800"), ("auto", None), ("transparent", None), ("ansi_red", None),
    ("#ff880040", None), ("nonsense", None), ("", None), ("[bold]", None),
])
def test_typed_colors(typed, color):
    assert parse_color(typed) == color


def test_own_colors_stay_with_their_theme():
    look = Look()
    look.set_color("main", "#123456")
    look.step("theme", 1)
    assert look.theme == "ocean" and look["main"] == THEMES["ocean"]["main"]
    look.step("theme", -1)
    assert look["main"] == "#123456" and look.changed("theme")
    look.reset("main")
    assert look["main"] == THEMES["green"]["main"] and not look.changed("theme")


@pytest.mark.parametrize("name", ROWS)
def test_going_through_all_choices_comes_back(name):
    look = Look()
    first, seen = look[name], []
    while not seen or look[name] != first:
        look.step(name, 1)
        seen.append(look[name])
        assert len(seen) < 100
    assert len(set(seen)) == len(seen) >= 2
    look.step(name, -1)
    look.step(name, 1)
    assert look[name] == first
    if name == "detail":  # it needs unicode, which stays on
        look.reset("characters")
    assert look.dump() == Look().dump()


def test_the_look_survives_saving():
    look = Look()
    look.step("theme", 2)
    look.set_color("accent", "#abcdef")
    look.step("frames", 1)
    assert settings.save("look", look.dump())
    again = Look.load(settings.read()["look"])
    assert again.dump() == look.dump() and again["accent"] == "#abcdef"


@pytest.mark.parametrize("saved", [
    None, 5, [], "x", {"theme": 3}, {"theme": []}, {"theme": "gone", "frames": "wavy"},
    {"visualizer": "fire"},  # no longer exists
    {"frames": {}}, {"colors": []}, {"colors": {"green": 1, "gone": {"main": "#ffffff"}}},
    {"colors": {"green": {"main": "red; }", "text": 7, "nothing": "#ffffff"}}},
])
def test_damaged_looks_fall_back_to_the_default(saved):
    assert Look.load(saved).dump() == Look().dump()


def test_folder_and_look_do_not_overwrite_each_other(tmp_path):
    settings.save("look", {"theme": "ocean"})
    folders.remember_folder(tmp_path)
    settings.save("look", {"theme": "fire"})
    assert folders.remembered_folder() == tmp_path.resolve()
    assert settings.read()["look"] == {"theme": "fire"}
    assert [f.name for f in settings.settings_file().parent.iterdir()] == ["settings.json"]


def test_unreadable_colors_are_replaced_in_the_menu():
    assert readable("#000000", "#0d0d0d") == "#ffffff"
    assert readable("#ffffff", "#f6f1e4") == "#000000"
    assert readable("#d5e5d9", "#0b0f0c") == "#d5e5d9"


# ---------------------------------------------------------------- the window


async def test_changing_the_theme_recolors_everything_at_once(app):
    async with app.run_test(size=(100, 34)) as pilot:
        await settle(pilot)
        green, ocean = THEMES["green"], THEMES["ocean"]
        assert color_of(app, "Tilde Pool") == (green["text"], green["background"])
        await pilot.press("c")
        await settle(pilot)
        text = screen_text(app)
        assert "CUSTOMIZE" in text and "PLAYING" in text and text.isascii()
        await pilot.press("right")
        await settle(pilot)
        # Behind the window, which is still open.
        assert isinstance(app.screen, CustomizeScreen)
        assert color_of(app, "Tilde Pool") == (ocean["text"], ocean["background"])
        assert color_of(app, "PLAYING")[0] == ocean["accent"]
        await pilot.press("escape")
        await settle(pilot)
        assert color_of(app, "/ search") == (ocean["dim"], ocean["background"])
    assert settings.read()["look"]["theme"] == "ocean"


async def test_the_look_is_there_on_the_next_start(app, player):
    async with app.run_test(size=(100, 34)) as pilot:
        await pilot.press("c", "right", "right", "escape", "v")
    again = AsciiAmp(player)
    async with again.run_test(size=(100, 34)) as pilot:
        await settle(pilot)
        assert again.look.theme == "purple"
        assert color_of(again, "Tilde Pool")[0] == THEMES["purple"]["text"]
        assert "- WAVEFORM -" in screen_text(again)


async def test_typing_a_color(app, player):
    async with app.run_test(size=(100, 34)) as pilot:
        await pilot.press("c")
        await go_to(pilot, "accent")
        await pilot.press("enter", *"nonsense", "enter")
        await settle(pilot)
        assert "Unknown color" in screen_text(app)
        await pilot.press("escape")  # leaves the box, not the window
        assert isinstance(app.screen, CustomizeScreen) and not app.look.changed("accent")
        await pilot.press("enter", *"hot pink".replace(" ", ""), "enter")
        await settle(pilot)
        assert app.look["accent"] == "#ff69b4"
        assert color_of(app, "PLAYING")[0] == "#ff69b4"
        assert "yours" in screen_text(app)
        await pilot.press("delete")
        assert app.look["accent"] == THEMES["green"]["accent"]
        await pilot.press("space")
        assert not player.engine.playing
        await pilot.press("c")
        assert not isinstance(app.screen, CustomizeScreen)


async def test_moving_away_while_typing_changes_nothing(app):
    async with app.run_test(size=(100, 34)) as pilot:
        await pilot.press("c", "down", "enter", *"red", "down")
        assert not app.screen.typing and app.screen.list.selected == "text"
        await pilot.press("right", "left")
        assert app.look.dump() == Look().dump()


async def test_layout_choices(app):
    async with app.run_test(size=(100, 40)) as pilot:
        view, banner = app.query_one(VisualizerView), app.query_one("#banner")
        await settle(pilot)
        medium = view.size.height
        await pilot.press("c")
        await go_to(pilot, "visual size")
        await pilot.press("right")
        await settle(pilot)
        large = view.size.height
        await pilot.press("right")
        await settle(pilot)
        assert view.size.height < medium < large
        await go_to(pilot, "banner")
        await pilot.press("right")
        await go_to(pilot, "visualizer")
        await pilot.press("left")
        await settle(pilot)
        assert not banner.display and not view.display
        await pilot.press("escape", "v")
        await settle(pilot)
        assert view.display and "- BARS -" in screen_text(app)


@pytest.mark.parametrize("style", OPTIONS["bar style"])
async def test_bar_styles(app, player, style):
    app.look.options["bar style"] = style
    async with app.run_test(size=(80, 30)) as pilot:
        view = app.query_one(VisualizerView)
        for _ in range(10):
            player.engine.pull(1470)
            view._last -= 0.05
            view.advance()
        await settle(pilot)
        fill = "\u2588" if style == "blocks" else style
        lines = screen_text(app).splitlines()
        assert f"volume [{fill * 8}--]  80%" in "\n".join(lines)
        assert {len(line) for line in lines} == {80}
        bars = "".join(s.text for y in range(view.size.height) for s in view.render_line(y))
        assert fill * 2 in bars and ("#" in bars) == (style == "#")


@pytest.mark.parametrize("frames", OPTIONS["frames"])
async def test_every_frame_keeps_its_titles(app, frames):
    async with app.run_test(size=(80, 30)) as pilot:
        app.look.options["frames"] = frames
        app.look_changed()
        await pilot.press("c")
        await settle(pilot)
        text = screen_text(app)
        assert "PLAYING" in text and "CUSTOMIZE" in text
        assert text.isascii() == (frames in ("ascii", "blank"))


async def test_the_window_in_small_terminals(app):
    async with app.run_test(size=(80, 30)) as pilot:
        await pilot.press("c", *["down"] * 30)
        for size in [(30, 12), (24, 6), (12, 5), (3, 2), (120, 40), (80, 24)]:
            await pilot.resize_terminal(*size)
            await pilot.press("right", "left")
            await settle(pilot)
            assert all(len(line) <= size[0] for line in screen_text(app).splitlines())
        assert "> banner" in screen_text(app)


async def test_clicking_a_value_changes_it(app):
    async with app.run_test(size=(100, 34)) as pilot:
        await pilot.press("c")
        await settle(pilot)
        row = ROWS.index("frames")
        await pilot.click("#looks", offset=(3, row))
        assert app.look["frames"] == "ascii" and app.screen.list.selected == "frames"
        await pilot.click("#looks", offset=(21, row))
        assert app.look["frames"] == "round"


async def test_failing_to_save_is_mentioned(app, monkeypatch):
    monkeypatch.setattr(ui.settings, "save", lambda *_: False)
    async with app.run_test(size=(100, 34)) as pilot:
        await pilot.press("c", "right", "escape")
        await settle(pilot)
        assert "could not be saved" in screen_text(app) and app.look.theme == "ocean"


def test_choices_that_belong_together():
    look = Look()
    look.step("detail", 1)
    assert look.fine and look.unicode
    assert look["bar style"] == "blocks" and look["frames"] == "round"
    look.step("characters", 1)
    assert look.dump() == Look().dump()  # all of it is plain ASCII again
    look.options["bar style"], look.options["frames"] = "*", "double"
    look.step("characters", 1)
    assert look["bar style"] == "*" and look["frames"] == "double"  # these were chosen
    look.reset("characters")
    assert not look.unicode and look["bar style"] == "*" and look["frames"] == "ascii"
    old = Look.load({"theme": "ocean", "frames": "round"})  # saved by an older version
    assert old["frames"] == "round" and not old.unicode
    assert not Look.load({"characters": "ascii", "detail": "high"}).fine


def test_symbols_are_equally_wide():
    plain, nice = SYMBOLS["ascii"], SYMBOLS["unicode"]
    assert plain.keys() == nice.keys() and "".join(plain.values()).isascii()
    for name in plain.keys() - {"seek"}:
        assert cell_len(plain[name]) == cell_len(nice[name]) == len(nice[name])


async def test_unicode_shows_at_once_while_paused(app, player):
    app.look.options["visualizer"] = "vinyl"
    async with app.run_test(size=(80, 30)) as pilot:
        view = app.query_one(VisualizerView)
        if player.engine.playing:
            player.toggle()
        view.advance()
        for characters, dotted in (("unicode", True), ("ascii", False)):
            view._awake -= 60  # it has come to rest long ago
            app.look._choose("characters", characters)
            app.look_changed()
            view.advance()
            await settle(pilot)
            assert (view._frame.chars.max() > 0x2800) == dotted


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("detail", OPTIONS["detail"])
async def test_every_picture_in_unicode(app, player, mode, detail):
    app.look.options["visualizer"] = mode
    async with app.run_test(size=(80, 30)) as pilot:
        ascii_screen = screen_text(app)
        assert ascii_screen.isascii()
        app.look._choose("characters", "unicode")
        app.look._choose("detail", detail)
        app.look_changed()
        view = app.query_one(VisualizerView)
        for _ in range(10):
            player.engine.pull(1470)
            view._last -= 0.05
            view.advance()
        for size in [(80, 30), (30, 12), (120, 40)]:
            await pilot.resize_terminal(*size)
            await settle(pilot)
            lines = screen_text(app).splitlines()
            assert {cell_len(line) for line in lines} == {size[0]}
        picture = "".join(s.text for y in range(view.size.height) for s in view.render_line(y))
        drawn = picture.replace(" ", "")
        assert sum(not c.isascii() for c in drawn) > 0.6 * len(drawn)  # not only a few lines
        app.look._choose("characters", "ascii")
        app.look_changed()
        await settle(pilot)
        assert screen_text(app).isascii()


def test_petals_are_round_in_unicode():
    look = Look()
    assert look.draw_lines("*|.", "sakura") == "*|."
    look._choose("characters", "unicode")
    assert look.draw_lines("*|.", "sakura") == "\u2022\u2502\u00b7"


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("detail", OPTIONS["detail"])
async def test_what_is_sent_makes_the_whole_picture(app, player, monkeypatch, mode, detail):
    app.look.options["visualizer"] = mode
    app.look._choose("characters", "unicode")
    app.look._choose("detail", detail)
    async with app.run_test(size=(90, 30)) as pilot:
        view = app.query_one(VisualizerView)
        await settle(pilot)

        def cells(y):
            # The color of an empty spot cannot be seen.
            return [(c, s.style.bgcolor, c != " " and s.style.color)
                    for s in view.render_line(y) for c in s.text]  # fmt: skip

        sent = []
        monkeypatch.setattr(view, "refresh", lambda *regions, **_: sent.extend(regions))
        shown = [cells(y) for y in range(view.size.height)]
        for _ in range(60):
            player.engine.pull(1470)
            view._last -= 0.033
            view.advance()
            for x, y, wide, _ in sent:
                shown[y][x : x + wide] = cells(y)[x : x + wide]
            sent.clear()
            assert shown == [cells(y) for y in range(view.size.height)]


def test_symbols_know_what_is_beside_them():
    look = Look()
    look._choose("characters", "unicode")
    assert look.draw_lines(" .---. ", "lanterns") == " \u256d\u2500\u2500\u2500\u256e "
    assert look.draw_lines("'-._", "cats") == "\u2570\u2500\u256e\u2581"
    assert look.draw_lines("-.-", "lofi") == "\u2500\u00b7\u2500"  # the eyes and nose of a cat
    assert look.draw_lines("(=  ==", "cats") == "(\u2261  \u2550\u2550"  # whiskers, stripes
