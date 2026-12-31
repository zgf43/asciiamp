"""The visualizer on its own, for whatever this computer plays: Spotify,
YouTube Music in a browser, a game.
"""

from __future__ import annotations

import ctypes
import sys
import time

from rich.text import Text
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.widget import Widget

from asciiamp import __version__, settings, updates
from asciiamp.art import fit
from asciiamp.folders import show_message
from asciiamp.listener import MOST_LATE, Listener, Song
from asciiamp.look import COLORS, Look
from asciiamp.panels import VisualizerView
from asciiamp.ui import AsciiAmp
from asciiamp.visualizer import MODES, Visualizer
from asciiamp.windows import CustomizeScreen, Updating

SAVED = "standalone look"  # the player keeps its own
TIMING = "standalone timing"
STEP = 20  # ms
HINTS = "v next   , . timing   c customize   q quit"


class SongLine(Widget):
    """What is playing, and the keys if there is room."""

    def __init__(self, listener: Listener, song: Song) -> None:
        super().__init__(id="song")
        self.listener, self.song = listener, song
        self.offer = ""  # a hint that comes before all others
        self._shown = self._message = ""
        self._until = 0.0

    @property
    def message(self) -> str:
        return self._message if time.monotonic() < self._until else ""

    def flash(self, message: str) -> None:
        self._message, self._until = message, time.monotonic() + 3
        self.poll()

    def on_mount(self) -> None:
        self._shown = self.words
        self.set_interval(1, self.poll)

    def poll(self) -> None:
        if self.words != self._shown:
            self._shown = self.words
            self.refresh()

    @property
    def words(self) -> str:
        if self.message:
            return self.message
        if not self.listener.connected:
            return "No sound output found"
        if self.song.title:
            return " - ".join(part for part in (self.song.title, self.song.artist) if part)
        return "" if self.listener.playing else "Play something in any app"

    def render(self) -> Text:
        width, look = self.size.width, self.app.look
        both = "   ".join(part for part in (self.offer, HINTS) if part)
        for hints in (both, self.offer or HINTS):
            room = width - len(hints) - 3
            if room >= 20:
                text = Text(fit(self.words, room).ljust(room), look["accent"])
                text.append("   " + hints, look["dim"])
                text.stylize(look["accent"], room + 3, room + 3 + len(self.offer))
                return text
        return Text(fit(self.words, width), look["accent"], no_wrap=True)


class StandaloneVisualizer(Updating, App):
    program = updates.VISUALIZER
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = None
    TITLE = "asciiamp visualizer"
    CSS = AsciiAmp.CSS + """
    #visualizer { height: 1fr; }
    #song { height: 1; padding: 0 1; }
    """
    BINDINGS = [
        Binding("v,V,right,space", "visualizer(1)"),
        Binding("left", "visualizer(-1)"),
        Binding("comma", f"timing({-STEP})"),
        Binding("full_stop", f"timing({STEP})"),
        Binding("c,C", "customize"),
        Binding("u,U", "update"),
        Binding("q,Q,escape", "quit"),
        Binding("ctrl+c", "quit", priority=True),
    ]
    look_rows = ["theme", *COLORS, "characters", "detail", "bar style", "frames"]

    def __init__(self, listener: Listener, song: Song) -> None:
        saved = settings.read()
        self.look = Look.load(saved.get(SAVED, saved.get("look")))
        super().__init__()
        self.listener, self.song = listener, song
        delays = saved.get(TIMING)
        for output, ms in delays.items() if isinstance(delays, dict) else ():
            if isinstance(ms, int) and 0 <= ms <= MOST_LATE:
                listener.delays[output] = ms

    def get_css_variables(self) -> dict[str, str]:
        return {**super().get_css_variables(), **self.look.css_variables()}

    def compose(self) -> ComposeResult:
        yield VisualizerView(self.listener)
        yield SongLine(self.listener, self.song)

    def on_mount(self) -> None:
        view = self.query_one(VisualizerView)
        view.visualizer = Visualizer(live=True)
        view.apply_look()
        view.border_subtitle = ""
        self.status = self.query_one(SongLine)
        self.start_updating()

    def look_changed(self) -> None:
        """Show the new look everywhere and remember it."""
        self.refresh_css(animate=False)
        self.screen_stack[0].query_one(VisualizerView).apply_look()
        for screen in self.screen_stack:
            for widget in screen.walk_children(with_self=True):
                widget.refresh()
        settings.save(SAVED, self.look.dump())

    def action_visualizer(self, by: int) -> None:
        mode = self.screen_stack[0].query_one(VisualizerView).visualizer.mode
        self.look.options["visualizer"] = MODES[(MODES.index(mode) + by) % len(MODES)]
        self.look_changed()

    def action_timing(self, ms: int) -> None:
        """For sound that is heard late, as with Bluetooth headphones."""
        self.listener.shift(ms)
        settings.save(TIMING, self.listener.delays)
        late = self.listener.delay
        self.status.flash(
            f"Picture {late} ms later" if late else "Picture as early as possible"
        )

    def action_customize(self) -> None:
        self.push_screen(CustomizeScreen())


def main() -> int:
    if sys.argv[1:] == ["--version"]:  # an update asks this, to see whether it runs
        print(f"asciiamp {__version__}")
        return 0
    if sys.platform != "win32":
        print("This needs Windows.")
        return 1
    ctypes.windll.kernel32.SetConsoleTitleW(StandaloneVisualizer.TITLE)
    listener, song = Listener(), Song()
    try:
        app = StandaloneVisualizer(listener, song)
        app.run()
    finally:
        listener.close()
        song.close()
    if app.new_program is not None:
        try:
            updates.install(app.new_program)
        except OSError as exc:
            show_message(f"The update could not be installed, so nothing changed.\n\n{exc}")
            return main()
    return app.return_code or 0


if __name__ == "__main__":
    from asciiamp.__main__ import main_app

    raise SystemExit(main_app(main) if getattr(sys, "frozen", False) else main())
