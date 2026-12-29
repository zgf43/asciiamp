"""Play, pause and skip from the keyboard or headphones, in any window.

Uses the media controls of Windows. Windows sends the keys to the player that
was used last, and shows the song in its volume popup. Everything happens in a
thread of its own; the interface picks up what was pressed a few times a second.
"""

from __future__ import annotations

import queue
import threading


class MediaKeys:
    def __init__(self) -> None:
        self.pressed: queue.SimpleQueue[str] = queue.SimpleQueue()
        self.working: bool | None = None  # None until it is known
        self._news: queue.SimpleQueue[tuple[str, str, str] | None] = queue.SimpleQueue()
        self._shown: tuple[str, str, str] | None = None
        self._thread = threading.Thread(target=self._run, name="media keys", daemon=True)
        self._thread.start()

    def show(self, title: str, artist: str, status: str) -> None:
        """Tell Windows what is going on: "playing", "paused" or "stopped"."""
        state = (title, artist, status)
        if state != self._shown:
            self._shown = state
            self._news.put(state)

    def close(self) -> None:
        self._news.put(None)
        self._thread.join(2)

    def _run(self) -> None:
        try:
            self._serve()
        except Exception:  # an unusual Windows; the player works without
            self.working = False

    def _serve(self) -> None:
        from winrt.runtime import ApartmentType, init_apartment

        init_apartment(ApartmentType.MULTI_THREADED)
        import winrt.windows.foundation  # noqa: F401  (needed by the others)
        from winrt.windows.media import (
            MediaPlaybackStatus,
            MediaPlaybackType,
            SystemMediaTransportControlsButton as Button,
        )
        from winrt.windows.media.playback import MediaPlayer

        names = {
            Button.PLAY: "play", Button.PAUSE: "pause", Button.STOP: "pause",
            Button.NEXT: "next", Button.PREVIOUS: "previous",
        }  # fmt: skip
        # This player never plays anything; it is the way to get at the controls.
        owner = MediaPlayer()
        owner.command_manager.is_enabled = False
        controls = owner.system_media_transport_controls
        controls.is_play_enabled = controls.is_pause_enabled = True
        controls.is_next_enabled = controls.is_previous_enabled = True
        controls.is_stop_enabled = controls.is_enabled = True

        def on_press(_, event) -> None:
            if event.button in names:
                self.pressed.put(names[event.button])

        token = controls.add_button_pressed(on_press)
        self.working = True
        try:
            song = None
            while (state := self._news.get()) is not None:
                title, artist, status = state
                if song != (title, artist):
                    song = (title, artist)
                    display = controls.display_updater
                    display.type = MediaPlaybackType.MUSIC
                    display.music_properties.title = title
                    display.music_properties.artist = artist
                    display.update()
                controls.playback_status = MediaPlaybackStatus[status.upper()]
        finally:
            controls.remove_button_pressed(token)
            controls.is_enabled = False
            owner.close()
