"""Finds the words of a song and when each line is sung.

They come from a .lrc file next to the song, or else from LRCLIB (lrclib.net), a
free collection made by its users. Only the title and artist are sent there, and
only while the lyrics are shown. What was found is kept for next time.

Many songs are music videos, which often start later than the album version that
the times were made for. The length tells which times fit.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from bisect import bisect_right
from dataclasses import dataclass, field, replace
from pathlib import Path

from .library import Track, clean, read_tags, search_key
from .settings import write_json

SERVICE = "https://lrclib.net/api/search?"
FITS, NEARLY = 3.0, 8.0  # seconds that the length may differ, for times to be used
ASK_AGAIN = 7 * 24 * 3600  # when nothing was found, seconds until the next try

_STAMP = re.compile(r"\[(\d+):(\d+(?:[.:]\d+)?)\]")
_BRACKETS = re.compile(r"\s*[(\[\u3010][^()\[\]\u3010\u3011]*[)\]\u3011]")
_NOISE = re.compile(
    r"\b(official|oficial|officiel|video|videoclip|audio|lyrics?|letra|clip|visuali[sz]er|"
    r"explicit|clean|hd|hq|4k|mv|remaster(ed)?|records|prod|feat|ft|kondzilla)\b",
    re.IGNORECASE,
)
_GUESTS = re.compile(r"\s+(ft|feat|featuring)\b.*", re.IGNORECASE)
_VERSIONS = {
    "remix", "live", "acoustic", "instrumental", "karaoke", "sped", "slowed", "nightcore", "cover",
}  # fmt: skip


@dataclass
class Lyrics:
    """`lines` is empty until something is found; `message` then says why."""

    lines: list[str] = field(default_factory=list)
    times: list[float] = field(default_factory=list)  # empty if they are not known
    message: str = ""
    shift: float = 0.0  # seconds that the lines come later, set by the user
    file: Path | None = None  # where they are kept

    def line_at(self, position: float) -> int:
        """The line being sung, or -1 before the first one."""
        return bisect_right(self.times, position - self.shift) - 1


def parse(text: str) -> tuple[list[str], list[float]]:
    """Lines and times of LRC text; no times if it is ordinary text."""
    timed, plain = [], []
    for raw in text.splitlines():
        stamps = _STAMP.findall(raw)
        words = clean(re.sub(r"<\d+:[\d.]+>", "", _STAMP.sub("", raw)))
        if stamps:
            for minutes, seconds in stamps:
                timed.append((int(minutes) * 60 + float(seconds.replace(":", ".")), words))
        elif not re.match(r"\s*\[[a-z#]+:.*\]\s*$", raw, re.IGNORECASE):
            plain.append(words)
    if timed:
        timed.sort(key=lambda line: line[0])
        return [words for _, words in timed], [at for at, _ in timed]
    while plain and not plain[-1]:
        plain.pop()
    return (plain if any(plain) else []), []


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", search_key(text))


def _share(some: list[str], of: list[str]) -> float:
    """Which part of `some` is also in `of`."""
    return sum(word in of for word in some) / len(some) if some else 0.0


def simple(title: str) -> str:
    """The title without "(Official Video)", "ft. Someone" and the like."""
    text = re.split(r"\s*[|\uff5c]\s*", title)[0]
    text = _BRACKETS.sub(lambda m: "" if _NOISE.search(m[0]) else m[0], text)
    text = re.sub(r"\.(wav|mp3|flac)$", "", _GUESTS.sub("", text), flags=re.IGNORECASE)
    return text.strip(" -\u2013\u2014") or title


def names(track: Track) -> tuple[str, list[str]]:
    """The title, and the artists as far as they are known."""
    title, artist = track.title, track.artist
    if artist == "Unknown artist":
        artist, dash, rest = re.sub(r"\s[\u2013\u2014]\s", " - ", title, count=1).partition(" - ")
        if not dash:
            return title, []
        title = rest
    artist = _BRACKETS.sub("", artist) or artist
    parts = re.split(r"\s*(?:,|&|\bft\b\.?|\bfeat\b\.?|\s[xX]\s)\s*", artist)
    return title, [part for part in parts if part.strip()] or [artist]


def questions(title: str, artists: list[str]) -> list[dict[str, str]]:
    """What to ask the service, the most precise question first."""
    short = simple(title)
    bare = _BRACKETS.sub("", short).strip() or short
    artist = artists[0] if artists else ""
    asked = [{"track_name": t} | ({"artist_name": artist} if artist else {})
             for t in (title, short, bare)]
    asked.append({"q": f"{artist} {bare}".strip()})
    return [q for at, q in enumerate(asked) if q not in asked[:at]]


def rank(found: dict, title: str, artists: list[str], length: float) -> tuple | None:
    """How well an answer suits the song, smallest is best; None if it is another
    song. The second number is 0 or 1 if its times can be used."""
    their_title, their_artist = str(found.get("trackName")), str(found.get("artistName"))
    ours, theirs = _words(simple(title)), _words(_BRACKETS.sub("", simple(their_title)))
    theirs = [word for word in theirs if word not in _VERSIONS]
    ours_bare = _words(_BRACKETS.sub("", simple(title))) or ours
    all_ours = _words(title) + [w for a in artists for w in _words(a)]
    all_theirs = _words(their_title) + _words(their_artist)
    if _share(ours_bare, all_theirs) < 0.8 or _share(theirs, all_ours) < 0.6:
        return None
    if artists and max(_share(_words(a), all_theirs) for a in artists) < 0.6:
        return None
    try:
        off = abs(float(found.get("duration") or 0) - length)
    except (TypeError, ValueError):
        off = 999.0
    if not artists and off > FITS:
        return None  # many songs share a title; the length has to confirm it
    text = found.get("syncedLyrics")
    kind = 2 if not text or off > NEARLY else 0 if off <= FITS else 1
    if not (text or found.get("plainLyrics") or found.get("instrumental")):
        return None
    versions = (_VERSIONS & set(_words(title))) != (_VERSIONS & set(_words(their_title)))
    return versions, kind, off


def ask(question: dict[str, str]) -> list[dict]:
    request = urllib.request.Request(
        SERVICE + urllib.parse.urlencode(question),
        headers={"User-Agent": "terminal-music-player/1.0"},
    )
    with urllib.request.urlopen(request, timeout=15) as reply:
        answer = json.load(reply)
    return [found for found in answer if isinstance(found, dict)]


def look_up(title: str, artists: list[str], length: float) -> tuple[str, bool]:
    """The lyrics as text, with times if they fit; "" if there are none. False if
    the service failed halfway, so that there may be better ones."""
    best, best_rank, complete = None, None, True
    for question in questions(title, artists):
        try:
            answers = ask(question)
        except (OSError, ValueError, http.client.HTTPException):  # or a broken answer
            if best is None:
                raise
            complete = False
            break
        for found in answers:
            score = rank(found, title, artists, length)
            if score is not None and (best_rank is None or score < best_rank):
                best, best_rank = found, score
        if best_rank is not None and best_rank[:2] == (False, 0):
            break
    if best is None:
        return "", complete
    if best_rank[1] < 2:
        return best["syncedLyrics"], complete
    plain = best.get("plainLyrics") or "\n".join(parse(best.get("syncedLyrics") or "")[0])
    return plain or "(instrumental)", complete


class LyricsFinder:
    """Looks for the lyrics of one song at a time, in the background."""

    def __init__(self, folder: Path | None = None) -> None:
        base = os.environ.get("LOCALAPPDATA") or Path.home()
        self.folder = folder or Path(base, "asciiamp", "lyrics")
        self.lyrics = Lyrics()  # of the song that was asked for last

    def want(self, track: Track | None) -> None:
        self.lyrics = lyrics = Lyrics(message="Looking for lyrics..." if track else "")
        if track is not None:
            args = (replace(track), lyrics)
            threading.Thread(target=self._find, args=args, name="lyrics", daemon=True).start()

    def nudge(self, seconds: float) -> None:
        """Show the lines later, or earlier, and remember it for this song."""
        lyrics = self.lyrics
        lyrics.shift = round(lyrics.shift + seconds, 1)
        if lyrics.file is not None:
            kept = self._kept(lyrics.file) or {}
            self._keep(lyrics.file, {**kept, "shift": lyrics.shift})

    def _find(self, track: Track, lyrics: Lyrics) -> None:
        file = self.folder / (hashlib.sha1(str(track.path).encode()).hexdigest()[:20] + ".json")
        try:
            kept = self._kept(file) or {}
            text = self._beside(track.path) or kept.get("text")
            if not text and time.time() - kept.get("asked", 0) > ASK_AGAIN:
                read_tags(track)
                if self.lyrics is not lyrics:
                    return  # another song by now
                text, complete = look_up(*names(track), track.duration)
                if complete:
                    kept = {"text": text, "asked": time.time(), "shift": kept.get("shift", 0)}
                    self._keep(file, kept)
            lines, lyrics.times = parse(text or "")
            lyrics.shift, lyrics.file = float(kept.get("shift", 0)), file
            lyrics.message = "" if lines else "No lyrics found for this song"
            lyrics.lines = lines  # last, because the interface waits for it
        except urllib.error.HTTPError:
            lyrics.message = "The lyrics service has a problem. Try again later"
        except (OSError, http.client.HTTPException):
            lyrics.message = "No connection to the lyrics service"
        except Exception:
            lyrics.message = "The lyrics could not be read"

    @staticmethod
    def _beside(song: Path) -> str:
        try:
            data = song.with_suffix(".lrc").read_bytes()
        except OSError:
            return ""
        try:
            return data.decode("utf-8-sig")
        except UnicodeDecodeError:  # older files use the Windows alphabet
            return data.decode("cp1252", "replace")

    @staticmethod
    def _kept(file: Path) -> dict | None:
        try:
            kept = json.loads(file.read_text("utf-8"))
            float(kept["shift"]), float(kept["asked"]), str(kept["text"])
            return kept
        except (OSError, ValueError, KeyError, TypeError):
            return None

    @staticmethod
    def _keep(file: Path, kept: dict) -> None:
        write_json(file, {"text": "", "asked": 0, **kept})
