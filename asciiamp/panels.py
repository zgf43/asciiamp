"""The parts of the main screen: what is playing, visualizer, songs, lyrics, hints."""

from __future__ import annotations

import time

import numpy as np
from rich.cells import cell_len, chop_cells
from rich.segment import Segment
from rich.style import Style
from rich.text import Text
from textual import events
from textual.color import Color
from textual.filter import ANSIToTruecolor, LineFilter
from textual.geometry import Region
from textual.markup import escape
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget

from .art import bar_head, clock, fit
from .com import window_minimized
from .engine import AudioEngine
from .library import Track, search_key
from .lyrics import Lyrics, LyricsFinder
from .player import Player
from .visualizer import (
    BAR_MODES, DRAWN_MODES, FINE_MODES, HIGHLIGHT, MODES,
    Frame, Halo, Visualizer, palette, window_size,
)  # fmt: skip

FRAME_RATE = 30  # visualizer frames per second
MESSAGE_SECONDS = 6
SETTLE_SECONDS = 5  # after a pause every picture has come to rest by then


class NowPlaying(Widget):
    """Title, artist, progress bar and playback settings."""

    def __init__(self, player: Player) -> None:
        super().__init__(id="now")
        self.player = player
        self._shown: tuple | None = None

    def poll(self) -> None:
        """Redraw only when something visible has changed."""
        player, engine = self.player, self.player.engine
        track = player.loaded
        state = (
            player.loaded_index,
            track and (track.title, track.artist),
            engine.playing,
            int(engine.position),
            self._head(),
            engine.volume,
            player.playlist.shuffle,
            player.playlist.repeat,
            player.playlist.current,
            len(player.tracks),
        )
        if state == self._shown:
            return
        self._shown = state
        if player.loaded is None:
            self.border_title = "STOPPED"
            self.border_subtitle = ""
        else:
            self.border_title = "PLAYING" if engine.playing else "PAUSED"
            self.border_subtitle = f"{player.loaded_index + 1} of {len(player.tracks)}"
        self.refresh()

    def _bar_width(self) -> int:
        length = len(clock(self.player.engine.duration if self.player.loaded else 0))
        return max(1, self.size.width - 2 * length - 4)

    def _head(self) -> int:
        engine = self.player.engine
        if self.player.loaded is None:
            return 0
        return bar_head(engine.position / engine.duration, self._bar_width())

    def _fill(self, text: Text, full: int, width: int) -> None:
        """The full part of a bar. Its color fades from end to end in high detail."""
        look = self.app.look
        if not look.fine:
            text.append(look.line * full, look["main"])
            return
        start, end = Color.parse(look["main"]), Color.parse(look["accent"])
        for column in range(full):
            text.append(look.line, start.blend(end, column / width).hex6)

    def render(self) -> Text:
        player, engine, width = self.player, self.player.engine, self.size.width
        track, look = player.loaded, self.app.look
        state = "stopped" if track is None else "playing" if engine.playing else "paused"
        text = Text(no_wrap=True, overflow="crop", end="")
        text.append(look.symbol(state) + " ", look["accent"])
        title = track.title if track else "(nothing playing)"
        text.append(fit(title, width - 3) + "\n", f"bold {look['text']}")
        text.append(fit("   " + (track.artist if track else ""), width) + "\n", look["dim"])

        total = clock(engine.duration if track else 0)
        now = clock(engine.position if track else 0).rjust(len(total))
        bar, head = self._bar_width(), self._head()
        text.append(now + " ", look["text"])
        text.append(look.symbol("left"), look["dim"])
        self._fill(text, head, bar)
        text.append(look.symbol("head"), f"bold {look['accent']}")
        text.append(look.symbol("rest") * (bar - head - 1), look["dim"])
        text.append(look.symbol("right"), look["dim"])
        text.append(f" {total}\n", look["text"])

        percent = round(engine.volume * 100)
        if width >= 58:
            level = round(engine.volume * 10)
            text.append("volume ", look["dim"])
            text.append(look.symbol("left"), look["dim"])
            self._fill(text, level, 10)
            text.append(look.symbol("rest") * (10 - level) + look.symbol("right"), look["dim"])
            text.append(f" {percent:3}%", look["text"])
        elif width >= 24:
            text.append("vol ", look["dim"])
            text.append(f"{percent}%", look["text"])
        else:
            text.append(f"{percent}%", look["text"])
        shuffle, repeat = player.playlist.shuffle, player.playlist.repeat
        gap = "   " if width >= 40 else " "
        names = ("shuffle ", "repeat ") if width >= 40 else ("shuf ", "rep ")
        text.append(gap + names[0], look["dim"])
        text.append("on" if shuffle else "off", look["accent"] if shuffle else look["text"])
        text.append(gap + names[1], look["dim"])
        text.append(repeat, look["text"] if repeat == "off" else look["accent"])
        return text


class VisualizerView(Widget):
    """Shows the visualizer and keeps it moving."""

    def __init__(self, engine: AudioEngine) -> None:
        super().__init__(id="visualizer")
        self.engine = engine
        self.visualizer = Visualizer()
        self._styles: list[Style] = []
        self._frame: Frame | None = None
        self._last = self._awake = time.perf_counter()
        self._drawn_for: tuple | None = None
        self._plain: list[Style] = []  # the styles on the usual background
        self._halo: Halo | None = None  # the light around bright things, in high detail
        self._lit: dict[int, Style] = {}  # a style for everything it can be painted with
        self._paint: np.ndarray | None = None

    def apply_look(self) -> None:
        look = self.app.look
        faint = Color.parse(look["background"]).blend(Color.parse(look["dim"]), 0.57)
        colors = palette(faint.hex6, *(look[c] for c in ("low", "middle", "high", "peak")))
        self._styles = [Style(color=color) for color in colors]
        if look["visualizer"] in MODES:
            self.visualizer.mode = look["visualizer"]
        sky = look["low"] if self.visualizer.mode in DRAWN_MODES else look["background"]
        self._halo = Halo(look["background"], sky, colors) if look.fine else None
        self._lit.clear()
        self._paint = None
        self._plain = []
        self.visualizer.unicode = look.unicode
        self.border_title = self.visualizer.mode.upper()

    def on_mount(self) -> None:
        self.apply_look()
        self.border_subtitle = "v changes"
        self.set_interval(1 / FRAME_RATE, self.advance)

    def advance(self) -> None:
        now = time.perf_counter()
        dt, self._last = min(0.1, now - self._last), now
        width, height = self.size
        if not self.display or width < 1 or height < 1 or window_minimized():
            return
        pictures = self.visualizer
        drawn_for = (width, height, pictures.mode, pictures.unicode)
        if self.engine.playing or drawn_for != self._drawn_for:
            self._drawn_for, self._awake = drawn_for, now
        elif now - self._awake > SETTLE_SECONDS:
            return
        rate = self.engine.samplerate
        samples = self.engine.recent(window_size(rate))
        frame = self.visualizer.draw(samples, rate, width, height, dt)
        old, self._frame = self._frame, frame
        before = self._paint
        if self._halo:
            self._halo.update(frame, dt)
            self._paint = self._halo.paint(frame)
        # When paused and settled, nothing changes and nothing is redrawn.
        if old is None or old.chars.shape != frame.chars.shape:
            self.refresh()
            return
        changed = (old.chars != frame.chars) | (old.colors != frame.colors)
        if self._paint is not None:
            changed |= True if before is None else before != self._paint
        rows = np.flatnonzero(changed.any(axis=1))
        if len(rows):  # of every row only the part that changed: the terminal has less to do
            # And one more on each side, since corners depend on what is beside them.
            first = np.maximum(0, changed[rows].argmax(axis=1) - 1)
            last = np.minimum(width, width + 1 - changed[rows, ::-1].argmax(axis=1))
            parts = zip(first.tolist(), rows.tolist(), (last - first).tolist())
            self.refresh(*(Region(x, y, wide, 1) for x, y, wide in parts))

    def render_line(self, y: int) -> Strip:
        width, frame = self.size.width, self._frame
        if frame is None or y >= len(frame.chars):
            return Strip.blank(width, self.rich_style)
        look = self.app.look
        if self._paint is not None and self.visualizer.mode in FINE_MODES:  # dots, drawn as they are
            pieces = [(frame.chars[y].tobytes().decode("utf-32-le"), 0)]
        else:
            pieces = frame.runs(y)
        if self.visualizer.mode in BAR_MODES:
            draw = look.draw_bar
            pieces = [(t if c == HIGHLIGHT else draw(t), c) for t, c in pieces]
        elif self.visualizer.mode in DRAWN_MODES:
            mode = self.visualizer.mode
            pieces = [(look.draw_lines(t, mode), c) for t, c in pieces]
        if not self._plain:
            self._plain = [self.rich_style + style for style in self._styles]
        if self._paint is not None:
            segments = self._on_light("".join(text for text, _ in pieces), self._paint[y])
        else:
            segments = [Segment(text, self._plain[color]) for text, color in pieces]
        # Right after a resize the frame may still have the old width.
        strip = Strip(segments, frame.chars.shape[1])
        return strip.adjust_cell_length(width, self._plain[0])

    def _on_light(self, text: str, paint: np.ndarray) -> list[Segment]:
        """A row in high detail, cut wherever something else is painted."""
        cuts = np.flatnonzero(paint[1:] != paint[:-1]) + 1
        starts = [0, *cuts.tolist()]
        segments, lit = [], self._lit
        for start, end, key in zip(starts, [*starts[1:], len(text)], paint[starts].tolist()):
            if key not in lit:
                if len(lit) > 20000:
                    lit.clear()
                two, above, below = Halo.unpack(key)
                color = Style(color=f"#{above:06x}") if two else self._styles[above]
                lit[key] = color + Style(bgcolor=f"#{below:06x}")
            # The upper half of a character in one color, on a background of the other.
            part = "\u2580" * (end - start) if key >> 48 else text[start:end]
            segments.append(Segment(part, lit[key]))
        return segments

    def get_line_filters(self) -> list[LineFilter]:
        """Without the search for terminal colors: there are none in here."""
        return [f for f in super().get_line_filters() if not isinstance(f, ANSIToTruecolor)]


class TrackList(Widget):
    """The song table. Draws only the visible rows, so its length is no concern."""

    class Chosen(Message):
        """The user double-clicked a row."""

    def __init__(self, player: Player) -> None:
        super().__init__(id="tracks")
        self.player = player
        self.rows = list(range(len(player.tracks)))  # track index of every row
        self.cursor = 0
        self.top = 0
        self.heading = "TRACKS"
        self._query = ""
        self._keys = [search_key(track) for track in player.tracks]

    @property
    def page(self) -> int:
        return max(1, self.size.height - 1)

    @property
    def selected(self) -> int | None:
        """Track index under the cursor."""
        return self.rows[self.cursor] if self.rows else None

    def move_to(self, row: int) -> None:
        self.cursor = max(0, min(row, len(self.rows) - 1))
        self._keep_cursor_visible()
        self.refresh()

    def select(self, index: int) -> None:
        if index in self.rows:
            self.move_to(self.rows.index(index))

    def tags_changed(self, changed: list[Track]) -> None:
        """Tags of these tracks have just been read."""
        new = {id(track) for track in changed}
        for index, track in enumerate(self.player.tracks):
            if id(track) in new:
                self._keys[index] = search_key(track)
        if self._query:
            self.filter(self._query)
        self.refresh()

    def list_changed(self, heading: str) -> None:
        """The player plays from another list now."""
        self.heading = heading
        self._keys = [search_key(track) for track in self.player.tracks]
        self.rows = []
        self.filter("")
        if self.player.loaded_index is not None:
            self.select(self.player.loaded_index)

    def swapped(self, one: int, other: int) -> None:
        """These two songs have changed places, and the cursor follows the first."""
        self._keys[one], self._keys[other] = self._keys[other], self._keys[one]
        self.move_to(other)

    def track_added(self) -> None:
        """The player has one more track, at the end."""
        self._keys.append(search_key(self.player.tracks[-1]))
        if self._query:
            self.filter(self._query)
        else:
            self.rows.append(len(self._keys) - 1)
        self.refresh()

    def track_removed(self, index: int) -> None:
        """The player no longer has this track. The cursor stays where it is."""
        row, top = self.cursor, self.top
        if index in self.rows and self.rows.index(index) < row:
            row -= 1
        del self._keys[index]
        self.filter(self._query)
        self.top = top
        self.move_to(row)

    def filter(self, query: str) -> None:
        """Show tracks containing every word; stay on the same track if possible."""
        self._query = query
        words = search_key(query).split()
        before = self.selected
        self.rows = [
            i for i, key in enumerate(self._keys) if all(word in key for word in words)
        ]
        self.cursor = self.top = 0
        count, total = len(self.rows), len(self.player.tracks)
        title = f"{self.heading} {count}/{total}" if words else self.heading
        self.border_title = escape(title)  # a playlist can have any name
        if before in self.rows:
            self.cursor = self.rows.index(before)
        self.move_to(self.cursor)

    def _keep_cursor_visible(self) -> None:
        if self.cursor < self.top:
            self.top = self.cursor
        elif self.cursor >= self.top + self.page:
            self.top = self.cursor - self.page + 1
        self.top = max(0, min(self.top, len(self.rows) - self.page))

    def on_resize(self) -> None:
        self.move_to(self.cursor)

    def on_mouse_scroll_down(self) -> None:
        self.move_to(self.cursor + 3)

    def on_mouse_scroll_up(self) -> None:
        self.move_to(self.cursor - 3)

    def on_click(self, event: events.Click) -> None:
        spot = event.get_content_offset(self)
        if spot is None or spot.y == 0 or self.top + spot.y - 1 >= len(self.rows):
            return
        self.move_to(self.top + spot.y - 1)
        if event.chain >= 2:
            self.post_message(self.Chosen())

    # ------------------------------------------------------------- drawing

    def _columns(self, width: int) -> tuple[int, int, int]:
        """Widths of the number, title and artist columns."""
        number = max(2, len(str(len(self.player.tracks))))
        rest = width - 2 - number - 1 - 7 - 2  # marker, number, time, scrollbar
        if rest < 34:
            return number, rest, 0
        artist = min(40, rest * 2 // 5)
        return number, rest - artist - 2, artist

    def _line(self, marker: str, number: str, title: str, artist: str, time: str):
        width = self.size.width
        number_width, title_width, artist_width = self._columns(width)
        line = f"{marker} {number.rjust(number_width)} {fit(title, title_width)}"
        if artist_width:
            line += "  " + fit(artist, artist_width)
        return fit(line + time.rjust(7), width - 2)

    def _scrollbar(self, y: int) -> str:
        total, page = len(self.rows), self.page
        if total <= page:
            return "  "
        thumb = max(1, page * page // total)
        start = round(self.top * (page - thumb) / (total - page))
        look = self.app.look
        return " " + (look.fill if start <= y < start + thumb else look.symbol("track"))

    def render_line(self, y: int) -> Strip:
        width, look = self.size.width, self.app.look
        base = self.rich_style
        row = self.top + y - 1
        if y == 0:
            text = self._line(" ", "#", "TITLE", "ARTIST", "TIME") + "  "
            segments = [Segment(text, base + Style(color=look["dim"], bold=True))]
        elif row < len(self.rows):
            index = self.rows[row]
            track = self.player.tracks[index]
            playing = index == self.player.loaded_index
            marker = " "
            if track.error or playing:
                marker = look.symbol("broken" if track.error else "row")
            color = look["warning"] if track.error else look["accent"] if playing else look["text"]
            here = row == self.cursor
            style = Style(color=color, bold=playing, bgcolor=look["selected"] if here else None)
            time = clock(track.duration) if track.duration else "--:--"
            segments = [
                Segment(
                    self._line(marker, str(index + 1), track.title, track.artist, time),
                    base + style,
                ),
                Segment(self._scrollbar(y - 1), base + Style(color=look["dim"])),
            ]
        elif not self.rows and y == 2:
            text = "  No songs match. Esc shows everything."
            if not self.player.tracks:
                text = "  No songs left. d downloads one, o opens a folder."
            segments = [Segment(text, base)]
        else:
            segments = []
        return Strip(segments).adjust_cell_length(width, base)


def wrap(text: str, width: int) -> list[str]:
    """Break a line into rows, between words where possible."""
    rows = [""]
    for word in text.split():
        if cell_len(rows[-1]) + cell_len(word) + bool(rows[-1]) <= width:
            rows[-1] = f"{rows[-1]} {word}".strip()
            continue
        pieces = chop_cells(word, max(2, width))
        rows += pieces if rows[-1] else []
        if not rows[-1]:
            rows = pieces
    return rows


class LyricsView(Widget):
    """The words of the song; the line being sung is in the middle."""

    def __init__(self, engine: AudioEngine) -> None:
        super().__init__(id="lyrics")
        self.engine = engine
        self.finder = LyricsFinder()
        self._song: Track | None = None  # that the lyrics belong to
        self._rows: list[tuple[int, str]] = []  # line number and text
        self._firsts: list[int] = []  # first row of every line
        self._for: tuple | None = None  # what the rows were made from
        self._shown: tuple | None = None

    def on_mount(self) -> None:
        self.border_title = "LYRICS"

    def follow(self, song: Track | None) -> None:
        """Call regularly while shown. Finds the lyrics when the song changes."""
        if song is not self._song:
            self._song = song
            self.finder.want(song)
        self.poll()

    def retry(self) -> None:
        """If nothing was found, look again; there may be a connection now."""
        if not self.finder.lyrics.lines:
            self._song = None

    def poll(self) -> None:
        """Redraw only when another line is reached."""
        lyrics, width = self.finder.lyrics, self.size.width
        lines = lyrics.lines
        if self._for != (id(lines), width):
            self._for = (id(lines), width)
            self._rows, self._firsts = [], []
            for number, line in enumerate(lines):
                self._firsts.append(len(self._rows))
                self._rows += [(number, row) for row in wrap(line, max(1, width))]
        state = (self._for, lyrics.message, *self._place(lyrics))
        if state != self._shown:
            self._shown = state
            self.border_subtitle = ", . timing" if lyrics.times else "not timed" if lines else ""
            self.refresh()

    def _place(self, lyrics: Lyrics) -> tuple[int, int]:
        """The line being sung (-1 for none) and the row at the top."""
        height, position = self.size.height, self.engine.position
        if lyrics.times:
            line = lyrics.line_at(position)
            middle = self._firsts[line] if 0 <= line < len(self._firsts) else 0
        else:  # nobody knows where we are, but this comes close
            line = -1
            middle = int(len(self._rows) * position / max(1, self.engine.duration))
        return line, max(0, min(middle - (height - 1) // 2, len(self._rows) - height))

    def render(self) -> Text:
        look, lyrics = self.app.look, self.finder.lyrics
        if not self._rows:
            return Text(lyrics.message, look["dim"])
        line, top = self._place(lyrics)
        text = Text(no_wrap=True, overflow="crop", end="")
        for number, row in self._rows[top : top + self.size.height]:
            style = f"bold {look['accent']}" if number == line else look["dim"]
            if not lyrics.times:
                style = look["text"]
            text.append(row + "\n", style)
        text.rstrip()
        return text


class StatusLine(Widget):
    """Key hints, replaced for a few seconds by messages such as "Skipped ..."."""

    HINTS = [
        "? help",
        "q quit",
        "space play/pause",
        "n/p skip",
        "/ search",
        "d download",
        "m playlists",
        "a add to playlist",
        "del delete",
        "c customize",
        "v visual",
        "l lyrics",
        "enter play",
        "<-/-> seek",
        "numpad +/- volume",
        "s shuffle",
        "r repeat",
        "o open folder",
        "e even loudness",
    ]

    def __init__(self) -> None:
        super().__init__(id="status")
        self.message = ""
        self.progress = ""
        self.offer = ""  # a hint that comes before all others
        self._timer = None

    def show_progress(self, text: str) -> None:
        """Shown instead of the key hints until it is empty again."""
        if text != self.progress:
            self.progress = text
            self.refresh()

    def flash(self, message: str) -> None:
        self.message = message
        self.refresh()
        if self._timer is not None:
            self._timer.stop()
        self._timer = self.set_timer(MESSAGE_SECONDS, self.clear)

    def clear(self) -> None:
        self.message = ""
        self.refresh()

    def render(self) -> Text:
        width, look = self.size.width, self.app.look
        if self.message:
            return Text(fit(f"! {self.message}", width), look["accent"], no_wrap=True)
        if self.progress:
            return Text(fit(self.progress, width), look["main"], no_wrap=True)
        shown = [self.offer] if self.offer else []
        hints = [hint.replace("<-/->", look.symbol("seek")) for hint in self.HINTS]
        for hint in hints:  # most important first; the rest if there is room
            if len("   ".join([*shown, hint])) <= width:
                shown.append(hint)
        text = Text("   ".join(shown), look["dim"], no_wrap=True)
        text.stylize(look["accent"], 0, len(self.offer))
        return text
