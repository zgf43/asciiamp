"""The user's playlists, in a file of their own.

Every change starts from what the file holds at that moment, so that two open
players do not undo each other's changes. Raises OSError if the file cannot be read
or written; nothing has changed then.
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Callable
from pathlib import Path

from .library import Track, clean
from .settings import settings_file, write_json

Lists = dict[str, list[str]]  # the paths of the songs by the name of the list


def playlists_file() -> Path:
    return settings_file().with_name("playlists.json")


def _key(path: str | Path) -> str:
    """The same for every way to write the same path."""
    return os.path.normcase(os.path.abspath(path))


def read() -> Lists:
    file = playlists_file()
    try:
        lists = json.loads(file.read_text("utf-8"))["playlists"]
        return {
            str(name): [path for path in songs if isinstance(path, str)]
            for name, songs in sorted(lists.items(), key=lambda item: item[0].casefold())
        }
    except FileNotFoundError:
        return {}
    except (ValueError, KeyError, TypeError, AttributeError):
        shutil.copy(file, file.with_suffix(".damaged"))  # the next change writes over it
        return {}


def _change(how: Callable[[Lists], None]) -> None:
    lists = read()
    how(lists)
    if not write_json(playlists_file(), {"asciiamp": 1, "playlists": lists}):
        raise OSError("the playlists could not be saved")


def tidy(name: str) -> str:
    """A name as it is kept."""
    return clean(name)[:60].strip()


def taken(name: str, but: str = "") -> str:
    """The list that has this name already, in capitals or not."""
    same = (other for other in read() if other.casefold() == name.casefold() and other != but)
    return next(same, "")


def songs(name: str, library: list[Track]) -> tuple[list[Track], int]:
    """The songs of a list that are in the library, and how many are not."""
    return _found(read().get(name, []), library)


def summary(library: list[Track]) -> dict[str, tuple[int, int]]:
    """As `songs`, but only how many, for every list."""
    here = {_key(track.path) for track in library}
    counts = {}
    for name, paths in read().items():
        found = sum(_key(path) in here for path in paths)
        counts[name] = found, len(paths) - found
    return counts


def _found(paths: list[str], library: list[Track]) -> tuple[list[Track], int]:
    here = {_key(track.path): track for track in library}
    keys = dict.fromkeys(_key(path) for path in paths)  # everything once
    found = [here[key] for key in keys if key in here]
    return found, len(keys) - len(found)


def add(name: str, track: Track) -> bool:
    """Put a song at the end, and start the list if there is none. False if it is in it."""
    if holds(name, track):
        return False
    path = Path(os.path.abspath(track.path)).as_posix()
    _change(lambda lists: lists.setdefault(name, []).append(path))
    return True


def holds(name: str, track: Track) -> bool:
    return _key(track.path) in map(_key, read().get(name, []))


def create(name: str) -> None:
    _change(lambda lists: lists.setdefault(name, []))


def remove(name: str, track: Track) -> None:
    def how(lists: Lists) -> None:
        gone = _key(track.path)
        lists[name] = [path for path in lists.get(name, []) if _key(path) != gone]

    _change(how)


def swap(name: str, one: Track, other: Track) -> None:
    """Let two songs change places. Songs that are not here now keep theirs."""

    def how(lists: Lists) -> None:
        paths = lists[name]
        keys = [_key(path) for path in paths]
        a, b = keys.index(_key(one.path)), keys.index(_key(other.path))
        paths[a], paths[b] = paths[b], paths[a]

    try:
        _change(how)
    except (KeyError, ValueError) as exc:  # another player has changed the list
        raise OSError("the playlist has changed; open it again") from exc


def rename(old: str, new: str) -> None:
    _change(lambda lists: lists.update({new: lists.pop(old, [])}))


def delete(name: str) -> None:
    _change(lambda lists: lists.pop(name, None))
