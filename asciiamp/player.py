"""Playlist order (shuffle, repeat) and the player that ties it to the engine."""

from __future__ import annotations

import random
from collections.abc import Callable
from pathlib import Path

from .engine import AudioDeviceError, AudioEngine, TrackError
from .library import Track, search_key
from .loudness import Leveler

REPEAT_MODES = ("off", "all", "one")
SHUFFLE_TRIES = 10
REMEMBER_HEARD = 500  # songs of a shuffled round that are kept for next time


class Playlist:
    """Decides which track comes next. Knows nothing about audio."""

    def __init__(
        self,
        count: int,
        rng: random.Random | None = None,
        describe: Callable[[int], tuple[str, str]] | None = None,
    ) -> None:
        """`describe` gives the title and artist of a track, "" if unknown, so
        that shuffle can keep the same song and the same artist apart."""
        self.count = count
        self._describe = describe or (lambda index: ("", ""))
        self.shuffle = False
        self.repeat = "off"
        self._rng = rng or random.Random()
        self._order = list(range(count))
        self._at = 0

    @property
    def current(self) -> int | None:
        return self._order[self._at] if self.count else None

    def jump(self, index: int) -> None:
        self._at = self._order.index(index)

    def pick(self, index: int) -> None:
        """The user chose this track. With shuffle on it is moved to here in the
        order, so what was heard stays behind us and the rest is still to come."""
        if not self.shuffle or index == self.current:
            self.jump(index)
            return
        at = self._order.index(index)
        del self._order[at]
        if at > self._at:
            self._at += 1
        self._order.insert(self._at, index)
        self._keep_apart(self._order, self._at + 1)

    def add(self) -> None:
        """One more track at the end of the list; with shuffle on, it comes up
        at a random moment."""
        at = len(self._order)
        if self.shuffle and self.count:
            at = self._rng.randint(self._at + 1, at)
        self._order.insert(at, self.count)
        self.count += 1

    def remove(self, index: int) -> bool:
        """Take a track out; later ones move up a number. If it was the current
        one, the one after it becomes current. False if there is none after it."""
        at = self._order.index(index)
        self._order = [i - (i > index) for i in self._order if i != index]
        self.count -= 1
        if at < self._at:
            self._at -= 1
        if self._at < self.count:
            return True
        more = self.repeat != "off" and self.count > 0
        self._at = 0 if more else max(0, self.count - 1)
        return more

    def swap(self, one: int, other: int) -> None:
        """Two tracks have changed places in the list. With shuffle on, every song
        keeps its turn."""
        if self.shuffle:
            places = {one: other, other: one}
            self._order = [places.get(i, i) for i in self._order]
        elif self._at in (one, other):
            self._at = one + other - self._at

    def start_shuffled(self, current: int | None) -> None:
        """A new shuffled round from this track, or from a random one."""
        self.restore(self._rng.randrange(self.count) if current is None else current, [])

    def toggle_shuffle(self) -> None:
        current = self.current
        self.shuffle = not self.shuffle
        self._order = list(range(self.count))
        if current is None:
            return
        if self.shuffle:
            # The current track goes first, so every other one is still to come.
            self._order.remove(current)
            self._order = [current, *self._mix(self._order, [current])]
        self._at = self._order.index(current)

    @property
    def heard(self) -> list[int]:
        """With shuffle on: what came before the current track in this round."""
        return self._order[: self._at] if self.shuffle else []

    def restore(self, current: int, heard: list[int]) -> None:
        """Carry on with a shuffled round from last time."""
        heard = [i for i in dict.fromkeys(heard) if i != current]
        known = {current, *heard}
        rest = [i for i in range(self.count) if i not in known]
        self.shuffle = True
        self._order = [*heard, current]
        self._at = len(heard)
        self._order += self._mix(rest, self._order) if rest else []

    def _mix(self, tracks: list[int], heard: list[int]) -> list[int]:
        """A new random order. What was heard last does not come back early."""
        recent = set(heard[-max(1, self.count // 3) :])
        best, fewest = tracks, None
        for _ in range(SHUFFLE_TRIES):
            order = self._spread(tracks)
            fresh = [i for i in order if i not in recent][: len(recent)]
            first = set(fresh)
            order = [heard[-1], *fresh, *(i for i in order if i not in first)]
            self._keep_apart(order, 1, len(fresh) + 1, recent)
            clashes = [self._clash(*pair) for pair in zip(order, order[1:])]
            score = (clashes.count(2), clashes.count(1))
            if fewest is None or score < fewest:
                best, fewest = order[1:], score
            if fewest == (0, 0):
                break
        return best

    def _spread(self, tracks: list[int]) -> list[int]:
        """Random, but with the songs of one artist spread over the whole order."""
        artists: dict[object, list[int]] = {}
        for index in tracks:
            artists.setdefault(self._describe(index)[1] or index, []).append(index)
        place = {}
        for songs in artists.values():
            self._rng.shuffle(songs)
            start = self._rng.random()
            for number, index in enumerate(songs):
                place[index] = (number + start) / len(songs)
        return sorted(tracks, key=place.__getitem__)

    def _clash(self, one: int, other: int) -> int:
        """2 for the same song, also as another file; 1 for the same artist."""
        if one == other:
            return 2
        title, artist = self._describe(one)
        other_title, other_artist = self._describe(other)
        if not artist or artist != other_artist:
            return 0
        return 2 if title == other_title else 1

    def _keep_apart(
        self, order: list[int], start: int, fresh: int = 0, recent: set[int] = frozenset()
    ) -> None:
        """Swap tracks from `start` on that clash with the one before them.
        Places before `fresh` are not for the recent ones."""
        for at in range(start, len(order)):
            clash = self._clash(order[at - 1], order[at])
            if not clash:
                continue
            for other in range(at + 1, len(order)):
                if at < fresh and order[other] in recent:
                    continue
                if self._clash(order[at - 1], order[other]) < clash:
                    order[at], order[other] = order[other], order[at]
                    break

    def cycle_repeat(self) -> None:
        at = REPEAT_MODES.index(self.repeat)
        self.repeat = REPEAT_MODES[(at + 1) % len(REPEAT_MODES)]

    def advance(self) -> int | None:
        """Move forward one track. None means the list is finished."""
        if self._at + 1 < self.count:
            self._at += 1
        elif self.repeat == "off" or not self.count:
            return None
        else:
            if self.shuffle:
                self._order = self._mix(self._order, self._order)
            self._at = 0
        return self.current

    def back(self) -> int | None:
        if self._at > 0:
            self._at -= 1
        elif self.repeat != "off" and self.count:
            self._at = self.count - 1
        else:
            return None
        return self.current


class Player:
    RESTART_AFTER = 3.0  # "previous" restarts the track after this many seconds

    def __init__(
        self, tracks: list[Track], engine: AudioEngine, leveler: Leveler | None = None
    ) -> None:
        self.library = tracks  # every song there is
        self.tracks = tracks  # those that are played: all, or a playlist
        self.engine = engine
        self.leveler = leveler
        self.even = True  # play all songs equally loud
        self.playlist = Playlist(len(tracks), describe=self._describe)
        self.loaded_index: int | None = None
        self.message = ""

    @property
    def loaded(self) -> Track | None:
        return None if self.loaded_index is None else self.tracks[self.loaded_index]

    def _describe(self, index: int) -> tuple[str, str]:
        track = self.tracks[index]
        artist = "" if track.artist == "Unknown artist" else search_key(track.artist)
        return search_key(track.title), artist

    # ------------------------------------------------------- for next time

    def remember(self) -> dict:
        """What `resume` needs to carry on from here."""
        heard = self.playlist.heard[-REMEMBER_HEARD:]
        return {
            "song": str(self.loaded.path) if self.loaded else "",
            "at": round(self.engine.position, 1) if self.loaded else 0,
            "volume": self.engine.volume,
            "shuffle": self.playlist.shuffle,
            "repeat": self.playlist.repeat,
            "even": self.even,
            "heard": [str(self.tracks[i].path) for i in heard],
        }

    def resume(self, saved) -> bool:
        """Play on from what `remember` gave. Whatever makes no sense is ignored."""
        saved = saved if isinstance(saved, dict) else {}

        def number(name: str, other: float) -> float:
            value = saved.get(name)
            return value if type(value) in (int, float) and value >= 0 else other

        self.engine.volume = number("volume", self.engine.volume)
        if saved.get("repeat") in REPEAT_MODES:
            self.playlist.repeat = saved["repeat"]
        self.even = saved.get("even") is not False
        places = {str(track.path): i for i, track in enumerate(self.tracks)}
        song = saved.get("song")
        index = places.get(song) if isinstance(song, str) else None
        if saved.get("shuffle") is True and self.tracks:
            heard = saved.get("heard") if index is not None else None
            heard = heard if isinstance(heard, list) else []
            known = [places[p] for p in heard if isinstance(p, str) and p in places]
            self.playlist.restore(index or 0, known)
        if index is None:
            return self.play_index(0)
        return self.play_index(index, number("at", 0))

    # ----------------------------------------------------------- playlists

    def use(self, tracks: list[Track] | None) -> None:
        """Play only these songs of the library from now on, or all with None.
        The one that is playing goes on if it is among them."""
        song, old = self.loaded, self.playlist
        self.tracks = self.library if tracks is None else tracks
        index = next((i for i, track in enumerate(self.tracks) if track is song), None)
        self.playlist = Playlist(len(self.tracks), describe=self._describe)
        self.playlist.repeat = old.repeat
        if old.shuffle and self.tracks:
            self.playlist.start_shuffled(index)
        elif index is not None:
            self.playlist.jump(index)
        self.loaded_index = index
        if song is not None and index is None:
            self.engine.unload()
            if self.tracks:
                self.play_index(self.playlist.current)

    def take_out(self, index: int) -> None:
        """Take a song off the playlist. If it was playing, the next one starts."""
        loaded, playing = index == self.loaded_index, self.engine.playing
        if loaded:
            self.engine.unload()
        self._drop(index, playing)

    def swap(self, one: int, other: int) -> None:
        """Let two songs of the playlist change places."""
        self.tracks[one], self.tracks[other] = self.tracks[other], self.tracks[one]
        self.playlist.swap(one, other)
        if self.loaded_index in (one, other):
            self.loaded_index = one + other - self.loaded_index

    # ------------------------------------------------------------ loudness

    def _level(self, track: Track) -> float:
        if not self.even or self.leveler is None:
            return 1.0
        gain = self.leveler.gain(track.path)
        return self.leveler.guess() if gain is None else gain

    # ------------------------------------------------------------ playback

    # Call this regularly from the UI: it starts the next track at a track's end.
    def tick(self) -> None:
        if self.loaded is not None:
            self.engine.level = self._level(self.loaded)
        if not self.engine.playing:
            self.engine.rest()
            return
        if not self.engine.ended:
            self._follow_output()
            return
        self.message = ""
        if self.playlist.repeat == "one":
            self.engine.seek(0)
        elif not self._step(self.playlist.advance):
            self.engine.pause()

    def play_index(self, index: int, at: float = 0) -> bool:
        """Play a chosen track, or the next one that works."""
        self.message = ""
        self.playlist.pick(index)
        return self._load_current(at) or self._step(self.playlist.advance)

    def has(self, video_id: str) -> bool:
        """Is this song from the internet here already? Its id is in the filename."""
        return any(track.path.stem.endswith(f"[{video_id}]") for track in self.library)

    def add(self, track: Track) -> None:
        """A new song. An open playlist stays as it is."""
        self.library.append(track)
        if self.tracks is self.library:
            self.playlist.add()
        if self.leveler is not None:
            self.leveler.hurry(track.path)

    def delete(self, track: Track, recycle: Callable[[Path], None]) -> bool:
        """Move a track's file to the Recycle Bin and take it off the list. If it
        was playing, the next one starts. False if the file could not be moved."""
        index = next(i for i, other in enumerate(self.tracks) if other is track)
        loaded = index == self.loaded_index
        playing, place = self.engine.playing, self.engine.position
        if loaded:
            self.engine.unload()  # Windows does not delete a file that is open
        if self.leveler is not None:
            self.leveler.drop(track.path)
        try:
            recycle(track.path)
        except OSError as exc:
            if loaded:
                self._load_again(place, playing)
            self.message = f"Could not delete {track.path.name}: {exc}"
            return False
        self._drop(index, playing)
        return True

    def _drop(self, index: int, playing: bool) -> None:
        del self.tracks[index]
        more = self.playlist.remove(index)
        if index == self.loaded_index:
            self.loaded_index = None
            if playing and more:
                self.play_index(self.playlist.current)
        elif self.loaded_index is not None and self.loaded_index > index:
            self.loaded_index -= 1

    def _load_again(self, place: float, playing: bool) -> None:
        try:
            self.engine.load(self.loaded.path, self._level(self.loaded))
        except TrackError:
            self.loaded_index = None
            return
        self.engine.seek(place)
        if playing:
            self._start()

    def toggle(self) -> None:
        if self.loaded is None:
            if self.tracks:
                self.play_index(self.playlist.current)
        elif self.engine.playing:
            self.engine.pause()
        else:
            if self.engine.ended:
                self.engine.seek(0)
            self._start()

    def next(self) -> None:
        self.message = ""
        if not self._step(self.playlist.advance):
            self.message = self.message or "End of list"

    def previous(self) -> None:
        self.message = ""
        if self.engine.position > self.RESTART_AFTER:
            self.engine.seek(0)
        elif not self._step(self.playlist.back):
            self.engine.seek(0)

    def seek_by(self, seconds: float) -> None:
        self.engine.seek(self.engine.position + seconds)

    def change_volume(self, delta: float) -> None:
        self.engine.volume = round(self.engine.volume + delta, 2)

    def _step(self, move) -> bool:
        """Move until a track plays. Tries each track once at most."""
        for _ in range(len(self.tracks)):
            if move() is None:
                break
            if self._load_current():
                return True
        # Nothing playable that way: stay on the track that is loaded.
        if self.loaded_index is not None:
            self.playlist.jump(self.loaded_index)
        return False

    def _load_current(self, at: float = 0) -> bool:
        index = self.playlist.current
        track = self.tracks[index]
        try:
            self.engine.load(track.path, self._level(track))
        except TrackError as exc:
            track.error = str(exc)
            self.message = f"Skipped {track.path.name}: {exc}"
            return False
        track.error = ""
        track.duration = self.engine.duration
        self.loaded_index = index
        if self.leveler is not None:
            self.leveler.hurry(track.path)
        if 0 < at < self.engine.duration - 5:  # not just to hear the last seconds
            self.engine.seek(at)
        self._start()
        return True

    def _start(self) -> None:
        try:
            self.engine.play()
        except AudioDeviceError as exc:
            self._no_output(exc)

    def _follow_output(self) -> None:
        try:
            if self.engine.check_output():
                self.message = "Switched to the new sound output"
        except AudioDeviceError as exc:
            self._no_output(exc)

    def _no_output(self, exc: AudioDeviceError) -> None:
        self.engine.pause()  # stay on this track
        self.message = f"{exc}. Press space to try again"
