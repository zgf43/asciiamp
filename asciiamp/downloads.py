"""Finds and downloads songs with yt-dlp.

The player keeps its own copy of yt-dlp, from the project's official releases,
and keeps it up to date: websites change often, and old versions stop working.

Everything slow happens in threads. The interface only looks at the state of
`Search` and `Downloader` objects, a few times per second.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import queue
import re
import shutil
import tempfile
import threading
import time
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .library import Track, clean, names_from_file, read_tags
from .process import Cancelled, Task

RELEASE = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/"
PROGRAM = "yt-dlp.exe"
CHECK_EVERY = 24 * 3600  # seconds between checks for a newer yt-dlp
RESULTS = 8
NETWORK_ERRORS = (OSError, ValueError, http.client.HTTPException)

# Shared by every call. The user's own yt-dlp settings are left out, because
# they could change where files go or what is printed.
COMMON = [
    "--ignore-config", "--no-colors", "--encoding", "utf-8",
    "--socket-timeout", "15", "--retries", "3", "--no-playlist",
]  # fmt: skip


class DownloadError(Exception):
    """Something went wrong; the text is meant for the user."""


@dataclass
class Result:
    """A song found online."""

    id: str
    url: str
    title: str
    channel: str = ""
    duration: float = 0.0


def is_link(text: str) -> bool:
    return bool(re.match(r"https?://\S+$", text.strip(), re.IGNORECASE))


def explain(errors: str) -> str:
    """The most useful line of yt-dlp's error output, in short."""
    if "getaddrinfo failed" in errors or "Failed to resolve" in errors:
        return "No internet connection"
    lines = [line for line in errors.splitlines() if line.startswith("ERROR:")]
    if not lines:
        return "yt-dlp stopped without saying why"
    text = re.sub(r"^ERROR:\s*(\[[^\]]+\]\s*)?([\w-]{11}:\s)?", "", lines[-1])
    return clean(text.split("; please report")[0].split(". Use --")[0])[:200]


def file_hash(file: Path) -> str:
    with file.open("rb") as data:
        return hashlib.file_digest(data, "sha256").hexdigest()


def receive(
    reply, file: Path, wanted: str, task: Task, report: Callable[[str], None], name: str
) -> None:
    """Save a program that is being downloaded, but only if it arrives whole."""
    fresh = file.with_suffix(".new")
    try:
        with fresh.open("wb") as out:
            total, done = int(reply.headers.get("Content-Length") or 0), 0
            while block := reply.read(1 << 16):
                task.check()
                out.write(block)
                done += len(block)
                percent = f" {100 * done // total}%" if total else ""
                report(f"Getting {name}{percent}")
        if file_hash(fresh) != wanted:
            raise ValueError("the file arrived damaged")
        os.replace(fresh, file)
    finally:
        fresh.unlink(missing_ok=True)


class YtDlp:
    """The player's own copy of yt-dlp."""

    def __init__(self, folder: Path | None = None) -> None:
        base = os.environ.get("LOCALAPPDATA") or Path.home()
        self.exe = (folder or Path(base, "asciiamp")) / PROGRAM
        self.command = [str(self.exe)]
        self._lock = threading.Lock()

    def prepare(
        self, task: Task, report: Callable[[str], None], force: bool = False
    ) -> bool:
        """Fetch yt-dlp if it is missing or outdated. True if it was replaced."""
        with self._lock:
            have = self.exe.is_file()
            if have and not force:
                if time.time() - self.exe.stat().st_mtime < CHECK_EVERY:
                    return False
            try:
                wanted = self._published_hash()
                if have and file_hash(self.exe) == wanted:
                    os.utime(self.exe)  # remember when we last checked
                    return False
                self._install(wanted, task, report)
                return True
            except NETWORK_ERRORS as exc:
                if have:
                    return False  # an older copy is better than none
                raise DownloadError(f"Could not get yt-dlp: {exc}") from exc

    @staticmethod
    def _open(name: str):
        return urllib.request.urlopen(RELEASE + name, timeout=15)

    def _published_hash(self) -> str:
        with self._open("SHA2-256SUMS") as reply:
            for line in reply.read().decode("ascii", "replace").splitlines():
                digest, _, name = line.partition("  ")
                if name.strip() == PROGRAM:
                    return digest.strip().lower()
        raise ValueError("the release has no Windows version")

    def _install(self, wanted: str, task: Task, report: Callable[[str], None]) -> None:
        self.exe.parent.mkdir(parents=True, exist_ok=True)
        with self._open(PROGRAM) as reply:
            receive(reply, self.exe, wanted, task, report, "yt-dlp")

    def run(
        self,
        args: list[str],
        task: Task,
        report: Callable[[str], None],
        on_line: Callable[[str], None],
    ) -> None:
        """Run yt-dlp. If it fails and there is a newer version, try again with that."""
        self.prepare(task, report)
        for last_try in (False, True):
            try:
                code, errors = task.run([*self.command, *COMMON, *args], on_line)
            except OSError as exc:
                raise DownloadError(f"yt-dlp could not be started: {exc}") from exc
            if code == 0:
                return
            if last_try or not self.prepare(task, report, force=True):
                raise DownloadError(explain(errors))


class Search:
    """One search, running in the background from the moment it is created."""

    def __init__(self, text: str, tool: YtDlp) -> None:
        self.results: list[Result] = []
        self.message = "Searching..."  # shown while there are no results
        self.done = False
        self._text = text.strip()
        self._tool = tool
        self._task = Task()
        threading.Thread(target=self._run, name="search", daemon=True).start()

    def cancel(self) -> None:
        self._task.cancel()

    def _report(self, text: str) -> None:
        self.message = text

    def _run(self) -> None:
        try:
            self.results = self._find()
            self.message = "" if self.results else "Nothing found"
        except Cancelled:
            self.message = ""
        except DownloadError as exc:
            self.message = str(exc)
        except Exception as exc:
            self.message = f"Search failed: {exc}"
        self.done = True

    def _find(self) -> list[Result]:
        link = is_link(self._text)
        what = self._text if link else f"ytsearch{RESULTS}:{self._text}"
        lines: list[str] = []
        args = ["--flat-playlist", "--playlist-items", f"1:{RESULTS}", "-J", "--", what]
        self._tool.run(args, self._task, self._report, lines.append)
        found = json.loads(lines[-1]) if lines else {}
        if link and found.get("_type") == "playlist":
            raise DownloadError("That is a whole playlist. Paste a link to one song")
        entries = [found] if link else found.get("entries") or []
        results = [r for entry in entries if entry and (r := self._result(entry))]
        if link and not results:
            raise DownloadError("That is a live stream or not a song")
        return results

    @staticmethod
    def _result(entry: dict) -> Result | None:
        """None for what cannot be saved as a song: live streams, channels."""
        url = entry.get("webpage_url") or entry.get("url") or ""
        live = entry.get("live_status") in ("is_live", "is_upcoming")
        if live or entry.get("is_live") or not is_link(url) or not entry.get("id"):
            return None
        if entry.get("_type") == "url" and not entry.get("duration"):
            return None  # a channel or playlist among the search results
        return Result(
            id=str(entry["id"]),
            url=url,
            title=clean(entry.get("title") or "Untitled"),
            channel=clean(entry.get("channel") or entry.get("uploader") or ""),
            duration=float(entry.get("duration") or 0),
        )


class Download:
    """One song being fetched. `state` moves from queued to saved or failed."""

    def __init__(self, result: Result) -> None:
        self.result = result
        self.state = "queued"
        self.percent = 0
        self.note = ""  # set while yt-dlp itself is being fetched
        self.error = ""
        self.track: Track | None = None

    @property
    def active(self) -> bool:
        return self.state not in ("saved", "failed")

    @property
    def label(self) -> str:
        """Seven characters at most, for the results list."""
        if self.state == "downloading":
            return f"{self.percent}%"
        return self.state


class Downloader:
    """Fetches songs one after the other into the music folder."""

    def __init__(self, folder: Path, tool: YtDlp | None = None) -> None:
        self.folder = folder
        self.tool = tool or YtDlp()
        self.downloads: dict[str, Download] = {}  # by song id
        self.finished: queue.SimpleQueue[Download] = queue.SimpleQueue()
        self._waiting: queue.SimpleQueue[Download | None] = queue.SimpleQueue()
        self._task = Task()
        self._thread: threading.Thread | None = None

    @property
    def active(self) -> list[Download]:
        return [d for d in self.downloads.values() if d.active]

    @property
    def summary(self) -> str:
        """What is going on, for the status line."""
        active = self.active
        if not active:
            return ""
        now = active[0]
        text = now.note or f"Downloading {now.result.title}  {now.percent}%"
        if now.state == "saving":
            text = f"Saving {now.result.title}"
        return text + (f"  (+{len(active) - 1} waiting)" if len(active) > 1 else "")

    def add(self, result: Result) -> None:
        old = self.downloads.get(result.id)
        if old is not None and old.state != "failed":
            return
        self.downloads.pop(result.id, None)  # so that a retry goes to the end
        download = self.downloads[result.id] = Download(result)
        self._waiting.put(download)
        if self._thread is None:
            self._thread = threading.Thread(target=self._work, daemon=True)
            self._thread.start()

    def forget(self, track: Track) -> None:
        """This song was deleted, so it may be downloaded again."""
        for key, download in list(self.downloads.items()):
            if download.track is track:
                del self.downloads[key]

    def close(self) -> None:
        """Stop, and remove half-finished files."""
        self._task.cancel()
        self._waiting.put(None)
        if self._thread is not None:
            self._thread.join(3)

    def _work(self) -> None:
        while (download := self._waiting.get()) is not None:
            if self._task.cancelled:
                return
            try:
                download.track = self._fetch(download)
                download.state = "saved"
            except Cancelled:
                return
            except DownloadError as exc:
                download.error, download.state = str(exc), "failed"
            except Exception as exc:
                download.error, download.state = f"{exc}", "failed"
            self.finished.put(download)

    def _fetch(self, download: Download) -> Track:
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg is None:
            raise DownloadError("ffmpeg is needed: winget install Gyan.FFmpeg")
        saved: list[str] = []

        def on_line(line: str) -> None:
            kind, _, rest = line.partition(" ")
            if kind == "FILE":
                saved.append(rest)
            elif kind == "GOT":
                done, *totals = (float(n) if n != "NA" else 0 for n in rest.split())
                total = next((n for n in totals if n), 0)
                download.state = "downloading"
                download.percent = min(100, int(100 * done / total)) if total else 0
            elif kind == "CONVERT":
                download.state = "saving"

        def report(text: str) -> None:
            download.note = text

        # Official uploads are often called just "Title"; the artist, if known,
        # then goes in front: "Artist - Title [id].opus".
        artist = "" if " - " in download.result.title else "%(artists.0&{} - |)s"
        # Unfinished files stay out of the music folder.
        work = tempfile.mkdtemp(prefix="asciiamp-")
        got = "GOT %(progress.downloaded_bytes)s %(progress.total_bytes)s"
        try:
            args = [
                "--format", "bestaudio[acodec=opus]/bestaudio/best",
                "--extract-audio", "--audio-format", "opus",
                "--ffmpeg-location", ffmpeg,
                "--paths", str(self.folder), "--paths", f"temp:{work}",
                "--output", artist + "%(title).120B [%(id)s].%(ext)s",
                "--quiet", "--progress", "--newline",
                "--progress-template",
                f"download:{got} %(progress.total_bytes_estimate)s",
                "--progress-template", "postprocess:CONVERT",
                "--print", "after_move:FILE %(filepath)s",
                "--", download.result.url,
            ]  # fmt: skip
            download.state = "downloading"
            try:
                self.tool.run(args, self._task, report, on_line)
            finally:
                download.note = ""
        finally:
            shutil.rmtree(work, ignore_errors=True)
        if not saved or not Path(saved[-1]).is_file():
            raise DownloadError("the song could not be saved")
        path = Path(saved[-1])
        artist, title = names_from_file(path.stem)
        track = Track(path, title, artist or "Unknown artist")
        read_tags(track)
        return track
