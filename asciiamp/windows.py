"""The windows that open on top: help, delete, download, update, playlists and customize."""

from __future__ import annotations

import threading
from pathlib import Path

from rich.text import Text
from textual import events, on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.message import Message
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Input, Static

from . import __version__, playlists, updates
from .art import clock, fit
from .com import clipboard_text
from .downloads import Downloader, Result, Search
from .library import Track, clean
from .look import COLORS, OPTIONS, parse_color, readable
from .player import Player
from .updates import Release, Update

HELP = [
    ("Space", "play / pause"),
    ("n / p", "next / previous track"),
    ("Left / Right", "seek 5 seconds"),
    ("Numpad + / -", "volume"),
    ("s", "shuffle on / off"),
    ("r", "repeat: off, all, one"),
    ("v", "next visualizer"),
    ("l", "lyrics on / off"),
    (", / .", "lyrics earlier / later"),
    ("e", "even loudness on / off"),
    ("Media keys", "work in any window"),
    ("Up / Down", "move through the list"),
    ("PgUp / PgDn", "move one page"),
    ("Home / End", "first / last track"),
    ("Enter", "play the selected track"),
    ("/", "search title, artist, album"),
    ("Esc", "leave search, show everything"),
    ("d", "download a song from the internet"),
    ("Delete", "delete song (or take off list)"),
    ("m", "playlists"),
    ("a", "add the song to a playlist"),
    ("Shift+Up/Down", "move the song in a playlist"),
    ("c", "customize colors and layout"),
    ("o", "open another music folder"),
    ("u", "update the app"),
    ("?", "this help"),
    ("q", "quit"),
]


class HelpScreen(ModalScreen):
    BINDINGS = [
        Binding("escape,?,q,Q,enter,space", "app.pop_screen", "Close"),
        Binding("up", "scroll(-1)"),
        Binding("down", "scroll(1)"),
    ]

    def compose(self) -> ComposeResult:
        text, look = Text(), self.app.look
        for keys, meaning in HELP:
            text.append(f"{keys:>13}  ", f"bold {look['accent']}")
            text.append(meaning + "\n", look["text"])
        text.append("\n    While searching, letters are typed into\n", look["dim"])
        text.append("    the search box. Enter plays the match.\n", look["dim"])
        text.append(f"\n    This is asciiamp {__version__}.", look["dim"])
        box = Static(text, id="help")
        box.border_title = "KEYS"
        box.border_subtitle = "Esc closes"
        yield box

    def action_scroll(self, step: int) -> None:
        self.query_one("#help").scroll_relative(y=step, animate=False)


class DeleteScreen(ModalScreen):
    """Asks before a song is deleted. Gives True only for a clear yes."""

    BINDINGS = [
        Binding("y,Y", "dismiss(True)", "Delete"),
        Binding("n,N,escape", "dismiss(False)", "Keep"),
    ]

    def __init__(self, track: Track) -> None:
        super().__init__()
        self.track = track

    def compose(self) -> ComposeResult:
        look = self.app.look
        text = Text("Move this song to the Recycle Bin?\n\n", look["text"])
        text.append(self.track.title + "\n", f"bold {look['accent']}")
        text.append(f"{self.track.artist}\n{clean(self.track.path.name)}", look["dim"])
        box = Static(text, id="delete")
        box.border_title = "DELETE"
        box.border_subtitle = "y deletes, n keeps"
        yield box


class UpdateScreen(ModalScreen):
    """Asks before updating, and shows how it goes. Gives the new program when ready."""

    BINDINGS = [
        Binding("y,Y", "start", "Update"),
        Binding("n,N,escape", "dismiss", "Not now"),
        Binding("space", "app.toggle"),
    ]

    def __init__(self, release: Release) -> None:
        super().__init__()
        self.release = release
        self._update: Update | None = None

    def compose(self) -> ComposeResult:
        look = self.app.look
        text = Text("Version ", look["text"])
        text.append(self.release.version, f"bold {look['accent']}")
        text.append(f" is out. You have {__version__}.\n\n")
        text.append(
            f"This downloads {self.release.megabytes} MB and starts the app again.\n"
            "Your songs, playlists and settings stay as they are.", look["dim"]
        )
        box = Static(text, id="update")
        box.border_title = "UPDATE"
        box.border_subtitle = "y updates, n not now"
        yield box

    def on_mount(self) -> None:
        self.set_interval(0.1, self._poll)

    def on_unmount(self) -> None:
        if self._update is not None:
            self._update.cancel()

    def action_start(self) -> None:
        if self._update is None:
            self._update = Update(self.release)
            self.query_one("#update").border_subtitle = "Esc cancels"

    def _poll(self) -> None:
        if self._update is None:
            return
        if self._update.program is not None:
            self.dismiss(self._update.program)
        else:
            self.query_one("#update", Static).update(
                Text(self._update.message, self.app.look["text"])
            )


class Updating:
    """For an app that can update itself. Its `status` shows messages and the offer."""

    program = updates.PLAYER
    new_program: Path | None = None  # to be installed when the app has closed
    _release: Release | None = None  # newer than this one

    def start_updating(self) -> None:
        if updates.packaged():
            threading.Thread(target=updates.tidy, name="tidy", daemon=True).start()
            self._look_for_update(asked=False)

    def _look_for_update(self, asked: bool) -> None:
        args = (asked,)
        threading.Thread(target=self._find_update, args=args, name="check", daemon=True).start()

    def _find_update(self, asked: bool) -> None:
        release, answer = None, f"You have the newest version, {__version__}"
        try:
            release = updates.newer(self.program)
        except Exception as exc:
            answer = f"Could not look for updates: {exc}"
        if self.is_running:
            self.call_from_thread(self._update_found, release, answer, asked)

    def _update_found(self, release: Release | None, answer: str, asked: bool) -> None:
        if release is not None:
            self._release = release
            self.status.offer = f"u update to {release.version}"
            answer = f"{self.TITLE} {release.version} is out. Press u to update"
        # Unasked, it does not push away another message; the offer stays anyway.
        if asked or release is not None and not self.status.message:
            self.status.flash(answer)

    def action_update(self) -> None:
        if not updates.packaged():
            self.status.flash("Only the app updates itself. With Python, get the new code")
        elif self._release is None:
            self.status.flash("Looking for updates...")
            self._look_for_update(asked=True)
        else:
            self.push_screen(UpdateScreen(self._release), self._updated)

    def _updated(self, program: Path | None) -> None:
        if program is not None:
            self.new_program = program
            self.exit()  # the caller installs it


class LinkInput(Input):
    """An input that pastes from Windows, for terminals that leave Ctrl+V to us."""

    def action_paste(self) -> None:
        lines = clipboard_text().splitlines()
        if lines:
            self.replace(lines[0], *self.selection)


class ResultList(Widget):
    """Songs found online, or a message when there are none."""

    def __init__(self, label) -> None:
        super().__init__(id="results")
        self._label = label  # gives the text for the last column
        self.results: list[Result] = []
        self.message = "Type a song name or paste a link."
        self.cursor = 0

    @property
    def selected(self) -> Result | None:
        return self.results[self.cursor] if self.results else None

    def show(self, results: list[Result], message: str) -> None:
        self.results, self.message, self.cursor = results, message, 0
        self.refresh()

    def move(self, rows: int) -> None:
        self.cursor = max(0, min(self.cursor + rows, len(self.results) - 1))
        self.refresh()

    def render(self) -> Text:
        (width, height), look = self.size, self.app.look
        if not self.results:
            return Text(self.message, look["dim"])
        text = Text(no_wrap=True, overflow="crop", end="")
        channel = min(24, width // 3) if width >= 44 else 0
        title = width - 2 - 9 - (channel + 2 if channel else 0)
        top = max(0, self.cursor - height + 1)
        for row, result in enumerate(self.results[top : top + height], top):
            line = f"{'>' if row == self.cursor else ' '} {fit(result.title, title)}"
            if channel:
                line += "  " + fit(result.channel, channel)
            here = f" on {look['selected']}" if row == self.cursor else ""
            label = self._label(result)
            text.append(line, look["text"] + here)
            if label:
                color = look["warning"] if label == "failed" else look["accent"]
                text.append(label.rjust(9), color + here)
            else:
                time = clock(result.duration) if result.duration else "--:--"
                text.append(time.rjust(9), look["dim"] + here)
            text.append("\n")
        text.rstrip()
        return text


class DownloadScreen(ModalScreen):
    """Search for a song online and pick what to download."""

    AUTO_FOCUS = "#find"
    BINDINGS = [
        Binding("escape", "app.pop_screen", "Close"),
        Binding("up", "move(-1)"),
        Binding("down", "move(1)"),
    ]

    def __init__(self, downloads: Downloader, player: Player) -> None:
        super().__init__()
        self.downloads = downloads
        self.player = player
        self._search: Search | None = None
        self._found_for = ""  # the text that the shown results belong to
        self._owned: set[str] = set()  # ids of the results that are in the list

    def compose(self) -> ComposeResult:
        with Vertical(id="get") as box:
            box.border_title = "DOWNLOAD"
            with Horizontal(id="findbar"):
                yield Static("find:")
                yield LinkInput(id="find", placeholder="song name or link")
            yield ResultList(self._label)

    def on_mount(self) -> None:
        self.box = self.query_one("#get")
        self.input = self.query_one("#find", Input)
        self.list = self.query_one(ResultList)
        self._show_hint()
        self.set_interval(0.1, self._poll)

    def on_unmount(self) -> None:
        if self._search is not None:
            self._search.cancel()

    def _label(self, result: Result) -> str:
        download = self.downloads.downloads.get(result.id)
        if download is not None:
            return download.label
        return "have it" if result.id in self._owned else ""

    def _ready_to_download(self) -> bool:
        same = self.input.value.strip() == self._found_for
        return same and self.list.selected is not None

    def _show_hint(self) -> None:
        verb = "downloads" if self._ready_to_download() else "searches"
        self.box.border_subtitle = f"Enter {verb}, Esc closes"

    def _poll(self) -> None:
        search = self._search
        if search is not None:
            if search.done:
                self._search = None
                self._owned = {r.id for r in search.results if self.player.has(r.id)}
                self.list.show(search.results, search.message)
                self._show_hint()
            elif search.message != self.list.message:
                self.list.show([], search.message)
        if self.list.results:
            self.list.refresh()  # the percentages

    def action_move(self, rows: int) -> None:
        self.list.move(rows)

    @on(Input.Changed, "#find")
    def _changed(self) -> None:
        self._show_hint()

    @on(Input.Submitted, "#find")
    def _submitted(self) -> None:
        text = self.input.value.strip()
        if self._ready_to_download():
            result = self.list.selected
            if self._label(result) in ("", "failed"):
                self.downloads.add(result)
        elif text and not (self._search and text == self._found_for):
            if self._search is not None:
                self._search.cancel()
            self._found_for = text
            self._search = Search(text, self.downloads.tool)
            self.list.show([], self._search.message)


class RowChosen(Message):
    """The user double-clicked a row."""


class RowList(Widget):
    """Rows with a mark, a name and a detail."""

    def __init__(self) -> None:
        super().__init__(id="rows")
        self.rows: list[tuple[str, str, str]] = []
        self.cursor = 0

    @property
    def top(self) -> int:
        return max(0, self.cursor - max(1, self.size.height) + 1)

    def show(self, rows: list[tuple[str, str, str]], cursor: int) -> None:
        self.rows, self.cursor = rows, cursor
        self.refresh()

    def move(self, rows: int) -> None:
        self.cursor = max(0, min(self.cursor + rows, len(self.rows) - 1))
        self.refresh()

    def on_click(self, event: events.Click) -> None:
        spot = event.get_content_offset(self)
        if spot is None or self.top + spot.y >= len(self.rows):
            return
        self.screen.action_move(self.top + spot.y - self.cursor)
        if event.chain >= 2:
            self.post_message(RowChosen())

    def render(self) -> Text:
        look, width = self.app.look, self.size.width
        text = Text(no_wrap=True, overflow="crop", end="")
        for at in range(self.top, min(len(self.rows), self.top + self.size.height)):
            mark, name, detail = self.rows[at]
            here = f" on {look['selected']}" if at == self.cursor else ""
            color = look["accent"] if mark.strip() else look["text"]
            text.append(f"{mark} {fit(name, max(1, width - 3 - len(detail)))}", color + here)
            text.append(f" {detail}\n", look["dim"] + here)
        text.rstrip()
        return text


class PlaylistScreen(ModalScreen):
    """Lists the playlists. Opens one, or adds `track` to one if it is given."""

    AUTO_FOCUS = None
    ALL, NEW = "All songs", "+ new playlist"
    BINDINGS = [
        Binding("escape", "close", "Close"),
        Binding("m,M,q,Q", "close"),
        Binding("up", "move(-1)"),
        Binding("down", "move(1)"),
        Binding("enter", "enter"),
        Binding("n,N", "new"),
        Binding("r,R", "rename"),
        Binding("delete", "delete"),
        Binding("y,Y", "yes"),
        Binding("space", "app.toggle"),
    ]

    def __init__(self, track: Track | None = None) -> None:
        super().__init__()
        self.track = track
        self.rows: list[tuple[str, str]] = []  # names, "" for the special row, and details
        self._doing = ""  # "new" or "rename" while typing, "delete" while asking

    def compose(self) -> ComposeResult:
        with Vertical(id="playlists") as box:
            box.border_title = "PLAYLISTS" if self.track is None else "ADD TO PLAYLIST"
            yield RowList()
            with Horizontal(id="namebar"):
                yield Static("name:")
                yield LinkInput(id="name", placeholder="then Enter", max_length=60)

    def on_mount(self) -> None:
        self.box = self.query_one("#playlists")
        self.list = self.query_one(RowList)
        self.input = self.query_one("#name", Input)
        self._fill(self.app.playlist if self.track is None else self.app.added_to)

    @property
    def selected(self) -> str:
        return self.rows[self.list.cursor][0] if self.rows else ""

    def _fill(self, name: str) -> None:
        """Read the lists, and put the cursor on this one."""
        library = self.app.player.library
        try:
            lists = playlists.summary(library)
            has = [n for n in lists if self.track and playlists.holds(n, self.track)]
        except OSError as exc:
            lists, has = {}, []
            self.app.status.flash(f"The playlists cannot be read: {exc}")
        rows = [
            (n, "has it" if n in has else f"{here}" + (f" (+{gone} not here)" if gone else ""))
            for n, (here, gone) in lists.items()
        ]
        special = ("", str(len(library)) if self.track is None else "")
        self.rows = [special, *rows] if self.track is None else [*rows, special]
        label = self.ALL if self.track is None else self.NEW
        now = self.app.playlist if self.track is None else None
        names = [n for n, _ in self.rows]
        self.list.show(
            [(">" if n == now else " ", n or label, detail) for n, detail in self.rows],
            names.index(name) if name in names else 0,
        )
        self._show_hint()

    def _show_hint(self, text: str = "") -> None:
        if not text and self._doing == "delete":
            text = "Delete this list? y deletes, n keeps"
        elif not text and self._doing:
            text = "Enter saves, Esc goes back"
        elif not text:
            keys = "Enter opens" if self.track is None else "Enter adds"
            text = f"{keys}, n new" + (", r rename, Del" if self.selected else "")
        self.box.border_subtitle = text

    def _stop(self) -> None:
        self._doing = ""
        self.query_one("#namebar").display = False
        self.set_focus(None)
        self._show_hint()

    def _type(self, doing: str, name: str) -> None:
        self._doing = doing
        self.query_one("#namebar").display = True
        self.input.value = name
        self.input.cursor_position = len(name)
        self.input.focus()
        self._show_hint()

    def action_close(self) -> None:
        if self._doing:
            self._stop()
        else:
            self.dismiss()

    def action_move(self, rows: int) -> None:
        if not self._doing:
            self.list.move(rows)
            self._show_hint()

    @on(RowChosen)
    def action_enter(self) -> None:
        if self._doing:
            return
        if self.track is None:
            self.dismiss()
            self.app.open_playlist(self.selected)
        elif self.selected:
            self._add(self.selected)
        else:
            self.action_new()

    def _add(self, name: str) -> None:
        self.dismiss()
        self.app.add_to_playlist(name, self.track)

    def action_new(self) -> None:
        if self._doing == "delete":
            self._stop()  # n for no
        elif not self._doing:
            self._type("new", "")

    def action_rename(self) -> None:
        if not self._doing and self.selected:
            self._type("rename", self.selected)

    def action_delete(self) -> None:
        if not self._doing and self.selected:
            self._doing = "delete"
            self._show_hint()

    def action_yes(self) -> None:
        if self._doing == "delete":
            name = self.selected
            self._doing = ""
            if self.app.delete_playlist(name):
                self._fill("")

    @on(Input.Submitted, "#name")
    def _named(self) -> None:
        name, doing, old = playlists.tidy(self.input.value), self._doing, self.selected
        if not name:
            self._stop()
            return
        try:
            other = playlists.taken(name, old if doing == "rename" else "")
            if other:
                self._show_hint(f"There is a list called {other}")
                return
            self._stop()
            if doing == "rename":
                self.app.rename_playlist(old, name)
            elif self.track is None:
                playlists.create(name)
            else:
                self._add(name)
                return
        except OSError as exc:
            self.app.status.flash(f"That did not work: {exc}")
            return
        self._fill(name)


class LookList(Widget):
    """Everything that can be customized, one per row."""

    class Changed(Message):
        """The user clicked a value."""

    LABEL = 17  # columns before the value, including the marker

    def __init__(self) -> None:
        super().__init__(id="looks")
        self.cursor = 0

    @property
    def selected(self) -> str:
        return self.app.look_rows[self.cursor]

    @property
    def top(self) -> int:
        return max(0, self.cursor - max(1, self.size.height) + 1)

    def move(self, rows: int) -> None:
        self.cursor = max(0, min(self.cursor + rows, len(self.app.look_rows) - 1))
        self.refresh()

    def on_click(self, event: events.Click) -> None:
        spot = event.get_content_offset(self)
        if spot is None or self.top + spot.y >= len(self.app.look_rows):
            return
        self.move(self.top + spot.y - self.cursor)
        if spot.x >= self.LABEL:
            self.post_message(self.Changed())

    def render(self) -> Text:
        look, width = self.app.look, self.size.width
        background, selected = look["background"], look["selected"]
        text = Text(no_wrap=True, overflow="crop", end="")
        for name in self.app.look_rows[self.top : self.top + self.size.height]:
            here = name == self.selected
            behind = selected if here else background
            # These stay readable, so that a bad choice can always be undone.
            plain = f"{readable(look['text'], behind)} on {behind}"
            quiet = f"{readable(look['dim'], behind)} on {behind}"
            label = COLORS.get(name, name)
            line = Text(no_wrap=True, end="")
            line.append(f"{look.symbol('row') if here else ' '} {label}".ljust(self.LABEL), plain)
            line.append(look.symbol("less") + " " if here else "  ", quiet)
            if name in COLORS:
                line.append("    ", f"on {look[name]}")
                line.append(" ", plain)
            line.append(look[name], plain)
            line.append(" " + look.symbol("more") if here else "  ", quiet)
            if look.changed(name) and name not in OPTIONS:
                line.append(" yours", quiet)
            line.truncate(width)
            line.append(" " * (width - line.cell_len), plain)
            text.append_text(line)
            text.append("\n")
        text.rstrip()
        return text


class CustomizeScreen(ModalScreen):
    """Changes the look. The player stays visible and shows every change at once."""

    AUTO_FOCUS = None
    BINDINGS = [
        Binding("escape,c,C,q,Q", "close", "Close"),
        Binding("up", "move(-1)"),
        Binding("down", "move(1)"),
        Binding("left", "step(-1)"),
        Binding("right", "step(1)"),
        Binding("enter", "enter"),
        Binding("delete,backspace", "reset"),
        Binding("space", "app.toggle"),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="customize") as box:
            box.border_title = "CUSTOMIZE - Esc closes"
            yield LookList()
            with Horizontal(id="colorbar"):
                yield Static("color:")
                yield LinkInput(id="color", placeholder="orange or #ff8800")

    def on_mount(self) -> None:
        self.box = self.query_one("#customize")
        self.list = self.query_one(LookList)
        self.input = self.query_one("#color", Input)
        self._show_hint()

    @property
    def typing(self) -> bool:
        return self.focused is self.input

    def _show_hint(self) -> None:
        name = self.list.selected
        if self.typing:
            hint = "Enter uses this color"
        elif name in COLORS:
            hint = "Left/Right, Enter types, Del undoes"
        elif name == "theme" and self.app.look.changed(name):
            hint = "Left/Right, Del removes your colors"
        else:
            hint = "Left/Right changes"
        self.box.border_subtitle = hint

    def _stop_typing(self) -> None:
        self.query_one("#colorbar").display = False
        self.set_focus(None)

    def action_close(self) -> None:
        if self.typing:
            self._stop_typing()
            self._show_hint()
        else:
            self.app.pop_screen()

    def action_move(self, rows: int) -> None:
        self._stop_typing()
        self.list.move(rows)
        self._show_hint()

    @on(LookList.Changed)
    def _clicked(self) -> None:
        self._stop_typing()
        self.action_step(1)

    def action_step(self, by: int) -> None:
        self.app.look.step(self.list.selected, by)
        self.app.look_changed()
        self._show_hint()

    def action_reset(self) -> None:
        self.app.look.reset(self.list.selected)
        self.app.look_changed()
        self._show_hint()

    def action_enter(self) -> None:
        if self.list.selected not in COLORS:
            self.action_step(1)
            return
        self.input.value = ""
        self.query_one("#colorbar").display = True
        self.input.focus()
        self.call_after_refresh(self._show_hint)

    @on(Input.Submitted, "#color")
    def _submitted(self) -> None:
        if not self.input.value.strip():
            self.action_close()
            return
        color = parse_color(self.input.value)
        if color is None:
            self.box.border_subtitle = "Unknown color. Try orange or #ff8800"
            return
        self.app.look.set_color(self.list.selected, color)
        self._stop_typing()
        self.app.look_changed()
        self._show_hint()
