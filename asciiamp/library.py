"""Finds music files in a folder and reads their tags."""

from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

import mutagen

SUPPORTED = {".mp3", ".flac", ".ogg", ".opus", ".wav"}
# Audio we recognise but cannot decode, so we can say why it is missing.
UNSUPPORTED = {".m4a", ".aac", ".webm", ".wma", ".ape", ".alac"}


@dataclass
class Track:
    path: Path
    title: str
    artist: str = "Unknown artist"
    album: str = ""
    duration: float = 0.0
    error: str = ""  # set when playback of this file failed


def clean(text: str) -> str:
    """Drop control characters, which could garble the terminal."""
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def search_key(source: Track | str) -> str:
    """Text to search in, ignoring case and accents ("reggaeton" finds "Reggaetón")."""
    if isinstance(source, Track):
        source = f"{source.title} {source.artist} {source.album} {source.path.stem}"
    split = unicodedata.normalize("NFKD", source.casefold())
    return "".join(c for c in split if not unicodedata.combining(c))


def _first(tags, *keys: str) -> str:
    for key in keys:
        try:
            value = tags[key]
        except (KeyError, ValueError):
            continue
        if isinstance(value, (list, tuple)):
            value = value[0] if value else ""
        text = clean(str(value))
        if text:
            return text
    return ""


def names_from_file(stem: str) -> tuple[str, str]:
    """Guess (artist, title) from a filename; artist is "" when unknown.

    Understands "Artist - Title [video id]", as saved by yt-dlp, and "01 - Title".
    """
    text = clean(stem)
    text = re.sub(r"\s*\[[\w-]{11}\]$", "", text) or text
    artist, dash, title = text.partition(" - ")
    artist, title = artist.strip(), title.strip()
    if not dash or not artist or not title:
        return "", text or "Untitled"
    return ("" if artist.isdigit() else artist), title


def read_tags(track: Track) -> None:
    """Fill in a track's tags and length. Never raises: whatever is missing or
    damaged keeps the value guessed from the filename."""
    try:
        info = mutagen.File(track.path, easy=True)
        if info is None:
            return
        if not track.duration:
            track.duration = float(getattr(info.info, "length", 0.0) or 0.0)
        tags = info.tags
        if tags:
            # WAV files carry raw ID3 names even in "easy" mode.
            track.title = _first(tags, "title", "TIT2") or track.title
            track.artist = _first(tags, "artist", "TPE1") or track.artist
            track.album = _first(tags, "album", "TALB")
    except Exception:
        pass


def _walk(folder: Path):
    """Every folder with its files, in order, without what was deleted: a whole
    drive also holds the Recycle Bin."""
    for root, dirs, names in os.walk(folder):
        dirs[:] = sorted((d for d in dirs if d.upper() != "$RECYCLE.BIN"), key=str.lower)
        yield root, sorted(names, key=str.lower)


def find_tracks(folder: Path) -> tuple[list[Track], int]:
    """List the playable tracks, and count unsupported audio files.

    Fast even for thousands of files, because it does not open any of them:
    titles come from the filenames until read_tags has been called.
    """
    tracks: list[Track] = []
    skipped = 0
    for root, names in _walk(folder):
        for name in names:
            suffix = Path(name).suffix.lower()
            if suffix in SUPPORTED:
                path = Path(root, name)
                artist, title = names_from_file(path.stem)
                tracks.append(Track(path, title, artist or "Unknown artist"))
            elif suffix in UNSUPPORTED:
                skipped += 1
    return tracks, skipped


def problem_with(folder: Path) -> str:
    """Why this folder cannot be played, or an empty string if it can."""
    if not folder.is_dir():
        return f"Not a folder: {folder}"
    if any(Path(name).suffix.lower() in SUPPORTED for _, names in _walk(folder) for name in names):
        return ""  # one song is enough to know
    _, skipped = find_tracks(folder)
    text = f"No MP3, FLAC, OGG, Opus or WAV files in {folder}"
    if skipped:
        text += f"\n({skipped} files are in formats this player cannot read)"
    return text


def scan(folder: Path) -> tuple[list[Track], int]:
    """find_tracks plus the tags of every file."""
    tracks, skipped = find_tracks(folder)
    for track in tracks:
        read_tags(track)
    return tracks, skipped
