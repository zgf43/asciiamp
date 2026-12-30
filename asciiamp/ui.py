"""The app: puts the panels together, handles the keys and keeps everything going.

Drawn in plain ASCII unless the user chooses otherwise.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.widgets import Input, Static

from . import __version__, playlists, settings, updates
from .art import BANNER, BANNER_WIDTH
from .downloads import Downloader
from .engine import quiet_decoder
from .folders import choose_folder, front_window
from .library import Track, problem_with, read_tags
from .look import ROWS, Look
from .mediakeys import MediaKeys
from .panels import LyricsView, NowPlaying, StatusLine, TrackList, VisualizerView
from .player import Player
from .recycle import recycle
from .visualizer import MODES
from .windows import (
    CustomizeScreen,
    DeleteScreen,
    DownloadScreen,
    HelpScreen,
    PlaylistScreen,
    UpdateScreen,
)

POLL_RATE = 20  # times per second the interface checks the player
REMEMBER_SECONDS = 5  # the window can be closed at any moment
WIDE = 90  # columns from which the lyrics fit beside the songs


class AsciiAmp(App):
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = None
    TITLE = "asciiamp"

    CSS = """
    Screen { background: $amp-background; color: $amp-text; overflow: hidden; }
    #banner { height: 4; color: $amp-main; content-align: center top; }
    #now { height: 6; border: $amp-frame $amp-main; border-title-color: $amp-accent;
            border-subtitle-color: $amp-dim; padding: 0 1; }
    #visualizer { height: 9; border: $amp-frame $amp-dim; border-title-color: $amp-main;
                   border-subtitle-color: $amp-dim; padding: 0 1; }
    #middle { height: 1fr; }
    #lyrics { display: none; border: $amp-frame $amp-dim; border-title-color: $amp-main;
               border-subtitle-color: $amp-dim; padding: 0 1; }
    #tracks { width: 1fr; height: 1fr; border: $amp-frame $amp-dim; border-title-color: $amp-main;
               border-subtitle-color: $amp-dim; padding: 0 0 0 1; }
    #searchbar { height: 1; display: none; padding: 0 1; }
    #searchbar Static { width: 8; color: $amp-accent; }
    #search { width: 1fr; height: 1; border: none; padding: 0;
               background: $amp-background; color: $amp-text; }
    #status { height: 1; padding: 0 1; }
    #tiny { display: none; height: 1fr; color: $amp-accent; }

    HelpScreen { align: center middle; background: $amp-background 70%; }
    #help { width: 50; max-width: 100%; height: auto; max-height: 100%;
             overflow-y: auto; border: $amp-frame $amp-main; background: $amp-background;
             text-wrap: nowrap; text-overflow: clip;
             border-title-color: $amp-accent; border-subtitle-color: $amp-dim;
             padding: 1 1; scrollbar-size-vertical: 1; }

    DeleteScreen { align: center middle; background: $amp-background 70%; }
    #delete { width: 60; max-width: 100%; height: auto; max-height: 100%;
               border: $amp-frame $amp-warning; background: $amp-background; padding: 1 2;
               border-title-color: $amp-accent; border-subtitle-color: $amp-dim; }

    UpdateScreen { align: center middle; background: $amp-background 70%; }
    #update { width: 60; max-width: 100%; height: auto; max-height: 100%;
               border: $amp-frame $amp-main; background: $amp-background; padding: 1 2;
               border-title-color: $amp-accent; border-subtitle-color: $amp-dim; }

    DownloadScreen { align: center middle; background: $amp-background 70%; }
    #get { width: 76; max-width: 100%; height: 12; max-height: 100%;
            border: $amp-frame $amp-main; background: $amp-background; padding: 0 1;
            border-title-color: $amp-accent; border-subtitle-color: $amp-dim; }
    #findbar { height: 2; }
    #findbar Static { width: 6; color: $amp-accent; }
    #find { width: 1fr; height: 1; border: none; padding: 0;
             background: $amp-background; color: $amp-text; }
    #results { height: 1fr; }

    PlaylistScreen { align: center middle; background: $amp-background 70%; }
    #playlists { width: 52; max-width: 100%; height: 16; max-height: 100%;
                 border: $amp-frame $amp-main; background: $amp-background; padding: 0 1;
                 border-title-color: $amp-accent; border-subtitle-color: $amp-dim; }
    #rows { height: 1fr; }
    #namebar { height: 1; display: none; }
    #namebar Static { width: 6; color: $amp-accent; }
    #name { width: 1fr; height: 1; border: none; padding: 0;
             background: $amp-background; color: $amp-text; }

    CustomizeScreen { align: right middle; background: $amp-background 0%; }
    #customize { width: 44; max-width: 100%; height: 20; max-height: 100%;
                 border: $amp-frame $amp-main; background: $amp-background;
                 border-title-color: $amp-accent; border-subtitle-color: $amp-dim;
                 padding: 0 1; }
    #looks { height: 1fr; }
    #colorbar { height: 1; display: none; }
    #colorbar Static { width: 7; color: $amp-accent; }
    #color { width: 1fr; height: 1; border: none; padding: 0;
             background: $amp-background; color: $amp-text; }
    """

    BINDINGS = [
        Binding("space", "toggle"),
        Binding("n,N", "next"),
        Binding("p,P", "previous"),
        Binding("left", "seek(-5)"),
        Binding("right", "seek(5)"),
        # The numpad keys. Older terminals report them as plain + and -.
        Binding("add,+", "volume(0.05)"),
        Binding("subtract,-", "volume(-0.05)"),
        Binding("s,S", "shuffle"),
        Binding("r,R", "repeat"),
        Binding("v,V", "visualizer"),
        Binding("l,L", "lyrics"),
        Binding("comma", "lyrics_timing(-0.5)"),
        Binding("full_stop", "lyrics_timing(0.5)"),
        Binding("e,E", "even"),
        Binding("up", "move(-1)"),
        Binding("down", "move(1)"),
        Binding("pageup", "page(-1)"),
        Binding("pagedown", "page(1)"),
        Binding("home", "edge(0)"),
        Binding("end", "edge(1)"),
        Binding("enter", "play_selected"),
        Binding("/", "search"),
        Binding("escape", "leave_search"),
        Binding("d,D", "download"),
        Binding("delete", "delete"),
        Binding("m,M", "playlists"),
        Binding("a,A", "add_to_playlist"),
        Binding("shift+up", "move_song(-1)"),
        Binding("shift+down", "move_song(1)"),
        Binding("c,C", "customize"),
        Binding("o,O", "open_folder"),
        Binding("u,U", "update"),
        Binding("?", "help"),
        Binding("q,Q", "quit"),
        Binding("ctrl+c", "quit", priority=True),
    ]

    look_rows = ROWS  # what the customize window offers

    def __init__(
        self,
        player: Player,
        note: str = "",
        folder: Path | None = None,
        keys: MediaKeys | None = None,
    ) -> None:
        self.look = Look.load(settings.read().get("look"))  # the style sheet needs it
        super().__init__()
        self.player = player
        self.playlist = ""  # the name of the open one, or nothing for all songs
        self.added_to = ""  # where the last song was added, likely the next as well
        self._folder = folder
        self._keys = keys
        self._show_lyrics = False
        self._remembered: dict = {}
        self._remember_at = 0.0
        self._choosing = False
        self._release: updates.Release | None = None  # newer than this one
        self.new_program: Path | None = None  # to be installed when the app has closed
        self.downloads = Downloader(folder or Path.home() / "Music")
        self._to_tag = list(player.tracks)
        self._note = note
        self._shown_index: int | None = None
        self._quiet = quiet_decoder()
        self._tagged = 0  # tracks whose tags have been read, by the tag thread
        self._tagged_shown = 0
        self._closing = False

    def get_css_variables(self) -> dict[str, str]:
        return {**super().get_css_variables(), **self.look.css_variables()}

    def compose(self) -> ComposeResult:
        with Vertical(id="main"):
            yield Static(BANNER, id="banner", markup=False)
            yield NowPlaying(self.player)
            yield VisualizerView(self.player.engine)
            with Horizontal(id="middle"):
                yield TrackList(self.player)
                yield LyricsView(self.player.engine)
            with Horizontal(id="searchbar"):
                yield Static("search:")
                yield Input(id="search", placeholder="title, artist or album")
            yield StatusLine()
        yield Static("window too small", id="tiny")

    def on_mount(self) -> None:
        self._quiet.__enter__()
        self.now = self.query_one(NowPlaying)
        self.list = self.query_one(TrackList)
        self.lyrics = self.query_one(LyricsView)
        self.status = self.query_one(StatusLine)
        self.search_input = self.query_one("#search", Input)
        saved = settings.read().get("session")
        if isinstance(saved, dict) and isinstance(saved.get("playlist"), str):
            self.open_playlist(saved["playlist"])
        self.list.list_changed(self._heading)
        self.player.resume(saved)
        self._show_lyrics = isinstance(saved, dict) and saved.get("lyrics") is True
        self._share_height(*self.size)
        if self._note and not self.player.message:
            self.status.flash(self._note)
        self.set_interval(1 / POLL_RATE, self.poll)
        self.poll()
        threading.Thread(target=self._read_all_tags, name="tags", daemon=True).start()
        if updates.packaged():
            threading.Thread(target=updates.tidy, name="tidy", daemon=True).start()
            self._look_for_update(asked=False)

    def _read_all_tags(self) -> None:
        """Runs in the background, so that large folders open at once."""
        for track in self._to_tag:
            if self._closing:
                return
            read_tags(track)
            self._tagged += 1
            time.sleep(0.0005)  # let the audio and the picture go first

    def _show_new_tags(self) -> None:
        start, stop = self._tagged_shown, self._tagged
        if start == stop:
            return
        self._tagged_shown = stop
        self.list.tags_changed(self._to_tag[start:stop])
        total = len(self._to_tag)
        self.list.border_subtitle = (
            f"reading {stop}/{total}" if stop < total else ""
        )

    def on_unmount(self) -> None:
        self._closing = True
        self._remember()
        self.downloads.close()
        # Before Textual prints any error report, so that crashes stay visible.
        self._quiet.__exit__(None, None, None)

    def on_resize(self, event: events.Resize) -> None:
        self._share_height(*event.size)

    def _share_height(self, width: int, height: int) -> None:
        """The banner goes first when there is little room, then the visualizer."""
        main = self.screen_stack[0]  # there may be a window on top
        tiny = width < 24 or height < 6
        main.query_one("#main").display = not tiny
        main.query_one("#tiny").display = tiny
        main.query_one(TrackList).display = height >= 11  # room for at least one song
        banner = height >= 28 and width >= BANNER_WIDTH and self.look["banner"] == "on"
        main.query_one("#banner").display = banner
        free = height - 7 - (4 if banner else 0)  # minus player panel and hints
        view = main.query_one(VisualizerView)
        words, wide = main.query_one(LyricsView), width >= WIDE
        words.display = self._show_lyrics and height >= 11 and (wide or free >= 10)
        # In a narrow window the lyrics take the place of the visualizer.
        room = free >= 10 and (wide or not words.display)
        view.display = room and self.look["visualizer"] != "off"
        percent, most = {"small": (25, 12), "medium": (45, 24), "large": (65, 40)}[
            self.look["visual size"]
        ]
        view.styles.height = max(5, min(most, free * percent // 100))
        main.query_one("#middle").styles.layout = "horizontal" if wide else "vertical"
        words.styles.width = "1fr" if wide else "100%"
        words.styles.height = "100%" if wide else max(5, free * 45 // 100)

    def look_changed(self) -> None:
        """Show the new look everywhere and remember it."""
        self.refresh_css(animate=False)
        main = self.screen_stack[0]
        view = main.query_one(VisualizerView)
        view.apply_look()
        self._share_height(*self.size)
        for screen in self.screen_stack:
            for widget in screen.walk_children(with_self=True):
                widget.refresh()
        if not settings.save("look", self.look.dump()):
            self.status.flash("Your look could not be saved for next time")

    def poll(self) -> None:
        """Move playback along and show what changed."""
        self._press_media_keys()
        self.player.tick()
        self._show_new_tags()
        self._show_downloads()
        if self.player.message:
            self.status.flash(self.player.message)
            self.player.message = ""
            self.list.refresh()  # a track may have been marked as broken
        index = self.player.loaded_index
        if index != self._shown_index:
            # Follow the music, unless the user has moved elsewhere in the list.
            before = self._shown_index
            if index is not None and before in (None, self.list.selected):
                self.list.select(index)
            self._shown_index = index
            self.list.refresh()
        self.now.poll()
        if self.lyrics.display:
            self.lyrics.follow(self.player.loaded)
        if self._keys is not None:
            track, playing = self.player.loaded, self.player.engine.playing
            status = "stopped" if track is None else "playing" if playing else "paused"
            self._keys.show(track.title if track else "", track.artist if track else "", status)
        if time.monotonic() >= self._remember_at:
            self._remember()

    def _press_media_keys(self) -> None:
        while self._keys is not None and not self._keys.pressed.empty():
            key, playing = self._keys.pressed.get(), self.player.engine.playing
            if key == "next":
                self.player.next()
            elif key == "previous":
                self.player.previous()
            elif playing == (key == "pause"):
                self.player.toggle()

    def _remember(self) -> None:
        """Save where we are, for the next start."""
        self._remember_at = time.monotonic() + REMEMBER_SECONDS
        now = {**self.player.remember(), "lyrics": self._show_lyrics}
        now["playlist"] = self.playlist
        if now != self._remembered and settings.save("session", now):
            self._remembered = now

    def _show_downloads(self) -> None:
        while not self.downloads.finished.empty():
            download = self.downloads.finished.get()
            title = download.result.title
            if download.track is None:
                self.status.flash(f"Could not get {title}: {download.error}")
            else:
                self.player.add(download.track)
                if not self.playlist:
                    self.list.track_added()
                self.status.flash(f"Added {title}")
        self.status.show_progress(self.downloads.summary)

    # ------------------------------------------------------------- actions

    def action_toggle(self) -> None:
        self.player.toggle()

    def action_next(self) -> None:
        self.player.next()

    def action_previous(self) -> None:
        self.player.previous()

    def action_seek(self, seconds: float) -> None:
        self.player.seek_by(seconds)

    def action_volume(self, delta: float) -> None:
        self.player.change_volume(delta)

    def action_shuffle(self) -> None:
        self.player.playlist.toggle_shuffle()

    def action_repeat(self) -> None:
        self.player.playlist.cycle_repeat()

    def action_visualizer(self) -> None:
        """The next picture. If the visualizer is off, this brings it back."""
        mode = self.look["visualizer"]
        at = MODES.index(mode) + 1 if mode in MODES else 0
        self.look.options["visualizer"] = MODES[at % len(MODES)]
        self.look_changed()

    def action_lyrics(self) -> None:
        self._show_lyrics = not self._show_lyrics
        self._share_height(*self.size)
        if not self._show_lyrics:
            return
        if not self.lyrics.display:
            self.status.flash("Make the window larger to see the lyrics")
        else:
            self.lyrics.retry()

    def action_lyrics_timing(self, seconds: float) -> None:
        if self.lyrics.display and self.lyrics.finder.lyrics.times:
            self.lyrics.finder.nudge(seconds)
            shift = self.lyrics.finder.lyrics.shift
            when = f"{abs(shift):g} s {'later' if shift > 0 else 'earlier'}"
            self.status.flash(f"Lyrics {when if shift else 'at their own time'}")

    def action_even(self) -> None:
        self.player.even = not self.player.even
        self.status.flash(
            "All songs play equally loud" if self.player.even
            else "Songs play as loud as they were made"
        )

    def action_customize(self) -> None:
        self.push_screen(CustomizeScreen())

    def action_move(self, rows: int) -> None:
        self.list.move_to(self.list.cursor + rows)

    def action_page(self, pages: int) -> None:
        self.list.move_to(self.list.cursor + pages * self.list.page)

    def action_edge(self, end: int) -> None:
        self.list.move_to(len(self.list.rows) if end else 0)

    @on(TrackList.Chosen)
    def action_play_selected(self) -> None:
        if self.list.selected is not None:
            self.player.play_index(self.list.selected)

    def action_search(self) -> None:
        self.query_one("#searchbar").display = True
        self.search_input.focus()

    def action_leave_search(self) -> None:
        self.search_input.value = ""
        self.list.filter("")
        self.screen_stack[0].query_one("#searchbar").display = False
        self.set_focus(None)

    @on(Input.Changed, "#search")
    def _search_changed(self, event: Input.Changed) -> None:
        self.list.filter(event.value)

    @on(Input.Submitted, "#search")
    def _search_submitted(self) -> None:
        if self.list.selected is None:
            return
        self.action_play_selected()
        if self.search_input.value.strip():
            self.set_focus(None)  # keep the results; keys control playback again
        else:
            self.action_leave_search()

    def action_open_folder(self) -> None:
        """Ask for a folder while the music plays on."""
        if self.downloads.active:
            self.status.flash("Still downloading. Try again when that is done")
        elif not self._choosing:
            self._choosing = True
            args = (front_window(),)
            threading.Thread(target=self._choose_folder, args=args, daemon=True).start()

    def _choose_folder(self, owner: int | None) -> None:
        try:
            folder = choose_folder(self._folder, owner)
        except OSError:
            folder = None
        problem = problem_with(folder) if folder else ""
        if self.is_running:
            self.call_from_thread(self._folder_chosen, folder, problem)

    def _folder_chosen(self, folder: Path | None, problem: str) -> None:
        self._choosing = False
        if problem:
            self.status.flash(problem.splitlines()[0])
        elif folder is not None:
            self.exit(folder)  # the caller starts again with this folder

    def action_download(self) -> None:
        self.push_screen(DownloadScreen(self.downloads, self.player))

    def action_delete(self) -> None:
        if self.list.selected is None:
            return
        if self.playlist:  # the file stays
            self._take_out(self.list.selected)
            return
        track = self.player.tracks[self.list.selected]

        def answered(yes: bool | None) -> None:
            if yes:
                self._delete(track)

        self.push_screen(DeleteScreen(track), answered)

    def _delete(self, track: Track) -> None:
        index = next(i for i, t in enumerate(self.player.tracks) if t is track)
        if self.player.delete(track, recycle):
            self.downloads.forget(track)
            self.list.track_removed(index)
            self._shown_index = self.player.loaded_index  # leave the cursor here
            self.status.flash(f"Moved {track.title} to the Recycle Bin")

    # ----------------------------------------------------------- playlists

    @property
    def _heading(self) -> str:
        return f"PLAYLIST {self.playlist}" if self.playlist else "TRACKS"

    def action_playlists(self) -> None:
        self.push_screen(PlaylistScreen())

    def action_add_to_playlist(self) -> None:
        if self.list.selected is not None:
            self.push_screen(PlaylistScreen(self.player.tracks[self.list.selected]))

    def open_playlist(self, name: str) -> None:
        """Play from this list, or from all songs without a name."""
        if name == self.playlist:
            return
        tracks = None
        if name:
            try:
                tracks, missing = playlists.songs(name, self.player.library)
            except OSError as exc:
                self.status.flash(f"The playlists cannot be read: {exc}")
                return
            if not tracks:
                why = "none of its songs are in this folder" if missing else "a adds songs to it"
                self.status.flash(f"{name} is empty: {why}")
                return
            if missing:
                self.status.flash(f"{missing} songs of {name} are not in this folder")
        self.playlist = name
        self.player.use(tracks)
        self.action_leave_search()
        self.list.list_changed(self._heading)
        self._shown_index = self.player.loaded_index

    def add_to_playlist(self, name: str, track: Track) -> None:
        try:
            new = playlists.add(name, track)
        except OSError as exc:
            self.status.flash(f"Not added: {exc}")
            return
        self.added_to = name
        self.status.flash(f"Added {track.title} to {name}" if new else f"Already in {name}")

    def rename_playlist(self, old: str, new: str) -> None:
        playlists.rename(old, new)
        self.added_to = new if self.added_to == old else self.added_to
        if self.playlist == old:
            self.playlist = new
            self.list.list_changed(self._heading)

    def delete_playlist(self, name: str) -> bool:
        try:
            playlists.delete(name)
        except OSError as exc:
            self.status.flash(f"Not deleted: {exc}")
            return False
        if self.playlist == name:
            self.open_playlist("")
        self.status.flash(f"Deleted the list {name}. Its songs are still here")
        return True

    def _take_out(self, index: int) -> None:
        track, name = self.player.tracks[index], self.playlist
        try:
            playlists.remove(name, track)
        except OSError as exc:
            self.status.flash(f"Not removed: {exc}")
            return
        if len(self.player.tracks) == 1:
            self.open_playlist("")
        else:
            self.player.take_out(index)
            self.list.track_removed(index)
            self._shown_index = self.player.loaded_index  # leave the cursor here
        self.status.flash(f"Took {track.title} off {name}. The file stays")

    def action_move_song(self, by: int) -> None:
        """Move the selected song up or down in the playlist."""
        index, tracks = self.list.selected, self.player.tracks
        if not self.playlist:
            self.status.flash("Songs can be moved in a playlist. m opens one")
        elif len(self.list.rows) < len(tracks):
            self.status.flash("Press Esc first, to see the whole playlist")
        elif index is not None and 0 <= index + by < len(tracks):
            try:
                playlists.swap(self.playlist, tracks[index], tracks[index + by])
            except OSError as exc:
                self.status.flash(f"Not moved: {exc}")
                return
            self.player.swap(index, index + by)
            self.list.swapped(index, index + by)
            self._shown_index = self.player.loaded_index

    # ------------------------------------------------------------- updates

    def _look_for_update(self, asked: bool) -> None:
        args = (asked,)
        threading.Thread(target=self._find_update, args=args, name="check", daemon=True).start()

    def _find_update(self, asked: bool) -> None:
        release, answer = None, f"You have the newest version, {__version__}"
        try:
            release = updates.newer()
        except Exception as exc:
            answer = f"Could not look for updates: {exc}"
        if self.is_running:
            self.call_from_thread(self._update_found, release, answer, asked)

    def _update_found(self, release: updates.Release | None, answer: str, asked: bool) -> None:
        if release is not None:
            self._release = release
            self.status.offer = f"u update to {release.version}"
            answer = f"asciiamp {release.version} is out. Press u to update"
        # Unasked, it does not push away another message; the offer stays anyway.
        if asked or release is not None and not self.status.message:
            self.status.flash(answer)

    def action_update(self) -> None:
        if not updates.packaged():
            self.status.flash("Only the app updates itself. With Python, get the new code")
        elif self.downloads.active:
            self.status.flash("Still downloading. Try again when that is done")
        elif self._release is None:
            self.status.flash("Looking for updates...")
            self._look_for_update(asked=True)
        else:
            self.push_screen(UpdateScreen(self._release), self._updated)

    def _updated(self, program: Path | None) -> None:
        if program is not None:
            self.new_program = program
            self.exit()  # the caller installs it

    def action_help(self) -> None:
        self.push_screen(HelpScreen())
