"""Audio engine: decodes one file at a time and plays it without stuttering.

Three threads are involved:

* the caller (UI) thread calls load/play/pause/seek;
* a decoder thread reads the file ahead of time into a queue of chunks;
* PortAudio's callback thread copies chunks to the sound card.

The callback never touches the disk and never takes a lock. Every chunk carries
the "generation" it was decoded for. Loading or seeking bumps the generation,
so chunks from before the jump are simply ignored.
"""

from __future__ import annotations

import os
import threading
import time
from collections import deque
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

import numpy as np
import sounddevice as sd
import soundfile as sf

from .devices import default_output_id

CHANNELS = 2
CHUNK_FRAMES = 2048
BUFFER_SECONDS = 1.0
OUTPUT_LATENCY = 0.1
CALLBACKS_PER_SECOND = 50
REST_SECONDS = 5  # paused for this long: the sound card may sleep
TAP_FRAMES = 1 << 16
MAX_DAMAGE_JUMPS = 8  # attempts in a row to get past a damaged part of a file
SILENT_CARD_SECONDS = 1.5  # no callback for this long: the output has died
LEVEL_PER_SECOND = 0.3  # how fast a new level is taken on during a song


class TrackError(Exception):
    """The file cannot be played."""


class AudioDeviceError(Exception):
    """The sound output cannot be opened."""


@contextmanager
def quiet_decoder():
    """Hide warnings the MP3 decoder prints straight to the terminal.

    It writes to the process's error stream from C code, which would draw over
    the interface. The stream is restored on exit, so real crashes still show.
    """
    try:
        saved = os.dup(2)
    except OSError:  # no error stream at all
        yield
        return
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 2)
    os.close(null)
    try:
        yield
    finally:
        os.dup2(saved, 2)
        os.close(saved)


class Chunk(NamedTuple):
    generation: int
    start: int  # position of the first frame in the file
    data: np.ndarray  # float32, shape (n, 2); empty means end of track


def to_stereo(data: np.ndarray) -> np.ndarray:
    """Turn any channel count into clean stereo."""
    if data.shape[1] == 1:
        data = np.repeat(data, CHANNELS, axis=1)
    elif data.shape[1] > CHANNELS:
        # Front left/right, with the remaining channels mixed in quietly.
        rest = data[:, CHANNELS:].mean(axis=1, keepdims=True)
        data = data[:, :CHANNELS] * 0.7 + rest * 0.3
    # Float files may legally contain NaN/inf, which would be a loud pop.
    if not np.isfinite(data).all():
        data = np.nan_to_num(data, nan=0.0, posinf=0.0, neginf=0.0)
    return data


class AudioEngine:
    def __init__(self, open_device: bool = True) -> None:
        self._open_device = open_device
        self._lock = threading.Lock()  # guards the file and the generation
        self._wake = threading.Event()
        self._closed = False

        self._file: sf.SoundFile | None = None
        self._path = ""
        self._read_pos = 0
        self._jumps = 0
        self._decoded_all = False
        self._chunks: deque[Chunk] = deque()
        self._generation = 0

        self.samplerate = 44100
        self.total_frames = 0
        self._stream: sd.OutputStream | None = None
        self._stream_rate = 0
        self._latency_frames = 0
        self._last_callback = 0.0
        self._device_id = default_output_id() if open_device else None
        self._next_device_check = 0.0
        self._paused_at = 0.0

        # Written by the callback, read by everyone else.
        self._cur: Chunk | None = None
        self._cur_offset = 0
        self._heard_generation = -1
        self._played_to = 0
        self._ended_generation = -1
        self._gain = 0.0
        self.underruns = 0
        self._tap = np.zeros(TAP_FRAMES, np.float32)  # ring of recent output
        self._tap_count = 0  # samples ever written to it
        self._tap_mark: tuple[int, float] | None = None  # (sample, when it plays)

        self._base_frame = 0  # where the current load/seek started
        self._playing = False
        self._volume = 0.8
        self.level = 1.0  # makes songs equally loud; the visualizer ignores it
        self._level_now = 1.0  # follows it slowly; used by the callback

        self._decoder = threading.Thread(
            target=self._decode_loop, name="decoder", daemon=True
        )
        self._decoder.start()

    # ------------------------------------------------------------ controls

    def load(self, path: str | Path, level: float = 1.0) -> None:
        """Open a file, ready to play from the start. Raises TrackError."""
        try:
            new_file = sf.SoundFile(str(path))
        except Exception as exc:
            # libsndfile's own text repeats the full path and is often misleading.
            found = Path(path).is_file()
            reason = "not a readable audio file" if found else "file not found"
            raise TrackError(reason) from exc
        try:
            first = new_file.read(CHUNK_FRAMES, dtype="float32", always_2d=True)
        except Exception as exc:
            new_file.close()
            raise TrackError("damaged audio file") from exc
        if len(first) == 0:
            new_file.close()
            raise TrackError("no audio in file")

        if self._stream_rate != new_file.samplerate:
            self._close_stream()  # never play the new file at the old speed
        with self._lock:
            old, self._file = self._file, new_file
            self._path = str(path)
            self.level = level
            self.samplerate = new_file.samplerate
            self.total_frames = max(new_file.frames, len(first))
            self._start_generation(0)
            self._chunks.append(Chunk(self._generation, 0, to_stereo(first)))
            self._read_pos = len(first)
        if old is not None:
            old.close()
        self._wake.set()

    def unload(self) -> None:
        """Stop and let go of the file, so that Windows can delete it."""
        self._playing = False
        with self._lock:
            old, self._file = self._file, None
            self.total_frames = 0
            self._start_generation(0)
        if old is not None:
            old.close()

    def play(self) -> None:
        """Start or resume. Raises AudioDeviceError if there is no sound output."""
        if self._file is not None:
            self._ensure_stream()
            self._playing = True

    def pause(self) -> None:
        self._playing = False
        self._paused_at = time.monotonic()

    def rest(self) -> None:
        """Call regularly. Lets go of the sound card after a while of silence;
        `play` opens it again."""
        silent = not self._playing and self._gain == 0.0
        if silent and self._stream is not None:
            if time.monotonic() - self._paused_at > REST_SECONDS:
                self._close_stream()

    def seek(self, seconds: float) -> None:
        with self._lock:
            if self._file is None:
                return
            last = max(0, self.total_frames - 1)
            frame = min(max(0, int(seconds * self.samplerate)), last)
            self._start_generation(frame)
            try:
                self._read_pos = self._file.seek(frame)
            except Exception:
                if not self._reopen_at(frame):
                    self._decoded_all = True
                    self._chunks.append(self._end_marker())
        self._wake.set()

    def check_output(self) -> bool:
        """Call regularly. Moves playback to another output if the current one
        disappeared or the user chose a different default. Returns True if it
        did; raises AudioDeviceError if there is nowhere to play."""
        if not self._playing or self._stream is None:
            return False
        if self._output_alive():
            now = time.monotonic()
            if now < self._next_device_check:
                return False
            self._next_device_check = now + 1.0
            if default_output_id() in (None, self._device_id):
                return False
        self.seek(self.position)  # carry on from what was last heard
        self._close_stream()
        self._ensure_stream()
        return True

    def close(self) -> None:
        self._closed = True
        self._playing = False
        self._wake.set()
        self._decoder.join(timeout=2)
        self._close_stream()
        with self._lock:
            if self._file is not None:
                self._file.close()
                self._file = None

    # --------------------------------------------------------------- state

    @property
    def playing(self) -> bool:
        return self._playing

    @property
    def ended(self) -> bool:
        """True once the current track has been played to its end."""
        return self._ended_generation == self._generation

    @property
    def volume(self) -> float:
        return self._volume

    @volume.setter
    def volume(self, value: float) -> None:
        self._volume = min(1.0, max(0.0, value))

    @property
    def duration(self) -> float:
        return self.total_frames / self.samplerate

    @property
    def position(self) -> float:
        """Seconds into the track, as heard (corrected for output delay)."""
        frame = self._base_frame
        if self._heard_generation == self._generation:
            frame = max(frame, self._played_to - self._latency_frames)
        if self.ended:
            frame = self._played_to
        return min(frame, self.total_frames) / self.samplerate

    # --------------------------------------------------- for the visualizer

    def recent(self, count: int) -> np.ndarray:
        """`count` mono samples centred on what the listener hears right now.

        The sound card plays each block a moment after we hand it over. Its
        clock says when, so the picture matches the sound, not the buffer.
        Volume is not applied: quiet listening still gives a lively picture.
        """
        written = self._tap_count
        end = written
        stream, mark = self._stream, self._tap_mark
        if stream is not None and mark is not None:
            block_start, plays_at = mark
            heard = block_start + int((stream.time - plays_at) * self._stream_rate)
            if heard > written + self._stream_rate // 2:
                return np.zeros(count, np.float32)  # the output has stopped
            end = min(written, heard + count // 2)
        end = max(end, written - TAP_FRAMES + count)
        return self._tap[np.arange(end - count, end) % TAP_FRAMES]

    def _record(self, stereo: np.ndarray | None, count: int) -> None:
        """Remember output for `recent`. None means silence."""
        at = self._tap_count % TAP_FRAMES
        first = min(count, TAP_FRAMES - at)
        if stereo is None:
            self._tap[at : at + first] = 0
            self._tap[: count - first] = 0
        else:
            mono = (stereo[:, 0] + stereo[:, 1]) * 0.5
            self._tap[at : at + first] = mono[:first]
            self._tap[: count - first] = mono[first:]
        self._tap_count += count

    # ------------------------------------------------------------- decoder

    def _start_generation(self, frame: int) -> None:
        self._generation += 1
        self._chunks.clear()
        self._base_frame = frame
        self._decoded_all = False
        self._jumps = 0

    def _end_marker(self) -> Chunk:
        return Chunk(
            self._generation, self._read_pos, np.empty((0, CHANNELS), np.float32)
        )

    def _decode_loop(self) -> None:
        while not self._closed:
            if not self._decode_one():
                self._wake.wait(0.1)  # the queue lasts ten times as long
                self._wake.clear()

    def _decode_one(self) -> bool:
        """Decode one chunk. Returns False when there is nothing to do."""
        with self._lock:
            max_chunks = BUFFER_SECONDS * self.samplerate / CHUNK_FRAMES
            if (
                self._file is None
                or self._decoded_all
                or len(self._chunks) >= max_chunks
            ):
                return False
            try:
                data = self._file.read(CHUNK_FRAMES, dtype="float32", always_2d=True)
            except Exception:
                data = np.empty((0, 1), np.float32)
            if len(data) == 0:
                if self._jump_over_damage():
                    return True
                self._decoded_all = True
                self._chunks.append(self._end_marker())
                return False
            self._chunks.append(
                Chunk(self._generation, self._read_pos, to_stereo(data))
            )
            self._read_pos += len(data)
            self._jumps = 0
            return True

    def _jump_over_damage(self) -> bool:
        """Audio stopped before the end: try again a little further on."""
        missing = self.total_frames - self._read_pos
        if missing < self.samplerate // 10 or self._jumps >= MAX_DAMAGE_JUMPS:
            return False
        step = min(self.samplerate // 4 << self._jumps, 4 * self.samplerate)
        self._jumps += 1
        self._read_pos = min(self._read_pos + step, self.total_frames - 1)
        self._reopen_at(self._read_pos)
        return True

    def _reopen_at(self, frame: int) -> bool:
        """After an error libsndfile stays stuck, but a fresh handle may work."""
        fresh = None
        try:
            fresh = sf.SoundFile(self._path)
            self._read_pos = fresh.seek(frame)
        except Exception:
            if fresh is not None:
                fresh.close()
            return False
        self._file.close()
        self._file = fresh
        return True

    # -------------------------------------------------------------- output

    def _ensure_stream(self) -> None:
        if not self._open_device:
            return
        if self._output_alive() and self._stream_rate == self.samplerate:
            return
        self._close_stream()
        if default_output_id() != self._device_id:
            self._refresh_devices()
        try:
            self._open_stream()
        except Exception:
            self._refresh_devices()  # our device list may be out of date
            try:
                self._open_stream()
            except Exception as exc:
                raise AudioDeviceError("No sound output available") from exc

    def _output_alive(self) -> bool:
        return (
            self._stream is not None
            and self._stream.active
            and time.monotonic() - self._last_callback < SILENT_CARD_SECONDS
        )

    def _refresh_devices(self) -> None:
        """PortAudio only looks for sound cards when it starts, so restart it."""
        self._close_stream()
        self._device_id = default_output_id()
        try:
            sd._terminate()
        finally:
            sd._initialize()

    def _open_stream(self) -> None:
        self._last_callback = time.monotonic()
        try:
            self._stream = self._new_stream()
            self._stream.start()
        except Exception:
            self._close_stream()
            raise
        self._stream_rate = self.samplerate
        self._latency_frames = int(self._stream.latency * self.samplerate)

    def _new_stream(self) -> sd.OutputStream:
        options = dict(
            samplerate=self.samplerate,
            channels=CHANNELS,
            dtype="float32",
            latency=OUTPUT_LATENCY,
            blocksize=self.samplerate // CALLBACKS_PER_SECOND,
            callback=self._callback,
        )
        # On Windows prefer WASAPI and let Windows convert the sample rate.
        for api in sd.query_hostapis():
            if "WASAPI" in api["name"] and api["default_output_device"] >= 0:
                try:
                    return sd.OutputStream(
                        device=api["default_output_device"],
                        extra_settings=sd.WasapiSettings(auto_convert=True),
                        **options,
                    )
                except sd.PortAudioError:
                    break
        return sd.OutputStream(**options)

    def _close_stream(self) -> None:
        if self._stream is not None:
            try:
                self._stream.close()
            except Exception:
                pass
            self._stream = None
            self._tap_mark = None

    def _callback(self, outdata, frames, time_info, status) -> None:
        if status.output_underflow:
            self.underruns += 1
        self._last_callback = time.monotonic()
        self._tap_mark = (self._tap_count, time_info.outputBufferDacTime)
        self.render(outdata)

    def render(self, out: np.ndarray) -> None:
        """Fill `out` with the next frames. Runs on the audio thread."""
        out.fill(0.0)
        generation = self._generation
        if generation != self._heard_generation:
            # New track or seek: start silent and fade in, so there is no click.
            self._heard_generation = generation
            self._played_to = self._base_frame
            self._cur = None
            self._gain = 0.0
            self._level_now = self.level

        step = LEVEL_PER_SECOND * len(out) / self.samplerate
        change = self.level - self._level_now
        self._level_now += min(step, max(-step, change))
        target = self._volume**2 * self._level_now if self._playing else 0.0
        paused = not self._playing and self._gain == 0.0
        if paused or self._ended_generation == generation:
            self._record(None, len(out))
            return  # when paused, the queue stays where it is

        filled = 0
        while filled < len(out):
            if self._cur is None:
                try:
                    chunk = self._chunks.popleft()
                except IndexError:
                    # Waiting for the first chunk after a jump is not a dropout.
                    if (
                        self._played_to > self._base_frame
                        and self._generation == generation
                    ):
                        self.underruns += 1
                    break
                if chunk.generation > generation:
                    # A jump happened while we were running: keep its first
                    # chunk for the next call.
                    self._chunks.appendleft(chunk)
                    break
                if chunk.generation < generation:
                    continue
                if len(chunk.data) == 0:
                    self._ended_generation = generation
                    break
                self._cur = chunk
                self._cur_offset = 0
            data = self._cur.data
            count = min(len(out) - filled, len(data) - self._cur_offset)
            out[filled : filled + count] = data[
                self._cur_offset : self._cur_offset + count
            ]
            filled += count
            self._cur_offset += count
            self._played_to = self._cur.start + self._cur_offset
            if self._cur_offset >= len(data):
                self._cur = None

        self._record(out, len(out))
        # Glide between volume levels instead of jumping.
        if self._gain == target:
            out *= target
        else:
            ramp = np.linspace(self._gain, target, len(out), dtype=np.float32)
            out *= ramp[:, None]
        self._gain = target
        np.clip(out, -1.0, 1.0, out=out)
