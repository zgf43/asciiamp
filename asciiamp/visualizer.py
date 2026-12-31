"""Turns audio samples into ASCII pictures. Knows nothing about the interface.

Every mode produces a Frame: one array of character codes and one of palette
indexes. All motion is based on elapsed time, so it looks the same at any
frame rate.
"""

from __future__ import annotations

from functools import lru_cache
from typing import NamedTuple

import numpy as np

from .rhythm import Hit, Rhythm

MODES = (
    "bars", "waveform", "mirror", "stars", "donut", "horizon", "galaxy", "helix",
    "fireworks", "train", "city", "vinyl", "jellyfish", "sakura", "lanterns", "lofi",
)
BAR_MODES = ("bars", "mirror")  # these can be drawn in other bar styles
DRAWN_MODES = ("train", "city", "sakura", "lanterns", "lofi")  # made of characters
# The others can also be made of dots, 2 by 4 in every character. For these it says
# which characters stand for less light, from dark to bright; all others are fully lit.
FINE_MODES = {
    "waveform": b" -",
    "stars": b"",
    "donut": b" .,-~:;=!*#$@",
    "horizon": b" :",
    "galaxy": b" .:+*#@",
    "helix": b" :.",
    "fireworks": b" .:+*#@",
    "vinyl": b" .:-=+*#%@",
    "jellyfish": b" .:-=+*#%@",
}

# Palette: 0 is dim, 1..STEPS run from the low over the middle to the high color,
# then a highlight.
STEPS = 16
DIM_COLOR = 0
HIGHLIGHT = STEPS + 1


def palette(dim: str, low: str, middle: str, high: str, highlight: str) -> list[str]:
    """The colors for every palette index, all written as #rrggbb."""
    stops = np.array([list(bytes.fromhex(c[1:])) for c in (low, middle, high)], float)
    where = np.linspace(0, 2, STEPS)
    rgb = [np.interp(where, (0, 1, 2), stops[:, channel]) for channel in range(3)]
    steps = [f"#{int(r):02x}{int(g):02x}{int(b):02x}" for r, g, b in zip(*rgb)]
    return [dim, *steps, highlight]


LOW_HZ, HIGH_HZ = 40.0, 16000.0
RANGE_DB = 42.0  # distance from an empty bar to a full one
TILT_DB = 3.0  # per octave: music has less energy the higher it goes

SPACE = ord(" ")
PARTIAL = np.frombuffer(b" .:-=+*", np.uint8)  # the unfinished top of a bar
SHADES = np.frombuffer(b" .:-=+*#%@", np.uint8)


class Frame(NamedTuple):
    chars: np.ndarray  # shape (height, width); uint8 for ASCII, uint32 for dots
    colors: np.ndarray  # uint8, same shape

    def runs(self, row: int) -> list[tuple[str, int]]:
        """One row as (text, colour) pieces, as few as possible."""
        chars, colors = self.chars[row], self.colors[row]
        # A space has no colour of its own, so it can join the piece before it.
        last_solid = np.where(chars != SPACE, np.arange(len(chars)), 0)
        colors = colors[np.maximum.accumulate(last_solid)]
        cuts = [0, *(np.flatnonzero(np.diff(colors)) + 1).tolist(), len(chars)]
        text = chars.tobytes().decode("ascii" if chars.dtype == np.uint8 else "utf-32-le")
        return [(text[a:b], int(colors[a])) for a, b in zip(cuts, cuts[1:])]


def blank(width: int, height: int) -> Frame:
    return Frame(
        np.full((height, width), SPACE, np.uint8), np.zeros((height, width), np.uint8)
    )


# Even brightness becomes evenly spread dots (ordered dithering). The pattern stands
# still, so it does not flicker.
_ORDER = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]])
_BITS = np.array([[1, 8], [2, 16], [4, 32], [64, 128]], np.uint32)  # as Unicode has them


@lru_cache(maxsize=len(FINE_MODES))
def _brightness(ramp: bytes) -> np.ndarray:
    """How bright every character is, 0..1. What is there at all is never quite dark."""
    light = np.ones(256)
    light[SPACE] = 0
    if len(ramp) > 1:
        light[list(ramp[1:])] = np.linspace(0.13, 1, len(ramp) - 1) if len(ramp) > 3 else 0.3
    return light


def dots(frame: Frame, ramp: bytes) -> Frame:
    """A picture made of dots, from one with 2 by 4 characters for each of its own."""
    height, width = frame.chars.shape[0] // 4, frame.chars.shape[1] // 2
    order = np.tile((_ORDER + 0.5) / 16, (height, width // 2 + 1))[:, : 2 * width]
    lit = (_brightness(ramp)[frame.chars] > order).reshape(height, 4, width, 2)
    chars = (lit * _BITS[:, None]).sum(axis=(1, 3), dtype=np.uint32)
    colors = (lit * frame.colors.reshape(lit.shape)).max(axis=(1, 3))
    return Frame(np.where(chars, chars + 0x2800, SPACE).astype("<u4"), colors)


def window_size(rate: int) -> int:
    """About 0.09 s of audio, as a power of two: enough detail for the bass."""
    return 1 << max(8, round(np.log2(rate * 0.093)))


class Spectrum:
    """Loudness of log-spaced frequency bands, 0..1, with a smooth falloff."""

    def __init__(self) -> None:
        self.live = False  # whether the newest sound is all there is
        self._table_key: tuple | None = None
        self.levels = np.zeros(0)
        self.peaks = np.zeros(0)
        self._peak_speed = np.zeros(0)
        self._loudest = -20.0  # slow automatic gain, in dB

    def _prepare(self, count: int, rate: int, size: int) -> None:
        if self._table_key == (count, rate, size):
            return
        self._table_key = (count, rate, size)
        if len(self.levels) != count:
            self.levels = np.zeros(count)
            self.peaks = np.zeros(count)
            self._peak_speed = np.zeros(count)
        self.edges = np.geomspace(LOW_HZ, min(HIGH_HZ, rate * 0.475), count + 1)
        self.centers = np.sqrt(self.edges[:-1] * self.edges[1:])
        self._window = np.hanning(size)
        if self.live:  # look at the end of the sound instead of its middle
            rise = size * 5 // 6
            self._window = np.concatenate(
                [np.hanning(2 * rise)[:rise], np.hanning(2 * (size - rise))[size - rise :]]
            )
        self._scale = 2 / self._window.sum()  # a full-scale sine reads 0 dB
        self._freqs = np.fft.rfftfreq(size, 1 / rate)
        bins = np.searchsorted(self._freqs, self.edges)
        self._slices = np.column_stack([bins[:-1], bins[1:]]).ravel()
        self._has_bins = bins[1:] > bins[:-1]
        self._tilt = TILT_DB * np.log2(self.centers / 1000)

    def update(self, samples: np.ndarray, rate: int, count: int, dt: float) -> None:
        self._prepare(count, rate, len(samples))
        magnitude = np.abs(np.fft.rfft(samples * self._window)) * self._scale
        # The strongest bin in each band. Bass bands can be narrower than one
        # bin; those read between the neighbouring bins instead.
        strongest = np.maximum.reduceat(magnitude, self._slices)[::2]
        between = np.interp(self.centers, self._freqs, magnitude)
        value = np.where(self._has_bins, np.maximum(strongest, between), between)
        db = 20 * np.log10(value + 1e-9) + self._tilt

        # Follow the overall loudness: up quickly, down slowly.
        top = float(db.max())
        if top > self._loudest:
            self._loudest += (top - self._loudest) * (1 - np.exp(-dt / 0.05))
        else:
            self._loudest = max(-42.0, top, self._loudest - 3 * dt)
        target = np.clip((db - self._loudest - 2) / RANGE_DB + 1, 0, 1)

        rising = self.levels + (target - self.levels) * (1 - np.exp(-dt / 0.02))
        falling = np.maximum(target, self.levels - dt * (0.35 + 2.2 * self.levels))
        self.levels = np.where(target > self.levels, rising, falling)

        # Peak markers hang for a moment, then drop faster and faster.
        self._peak_speed += 1.4 * dt
        dropped = self.peaks - self._peak_speed * dt
        pushed = self.levels >= dropped
        self.peaks = np.where(pushed, self.levels, dropped)
        self._peak_speed[pushed] = 0


def row_colors(height: int) -> np.ndarray:
    """Palette index per row: the low color at the bottom, the high one on top."""
    up = np.arange(height)[::-1] / max(1, height - 1)
    return (1 + np.round(up * (STEPS - 1))).astype(np.uint8)


class Picture:
    """What the pictures that can be made of dots have in common."""

    fine = False  # whether 2 by 4 points make one character

    @property
    def tall(self) -> float:
        """How many times higher than wide a point is."""
        return 1.0 if self.fine else 2.0

    @property
    def down(self) -> int:
        """Points for every row of characters."""
        return 4 if self.fine else 1


class Bars:
    MAX_BANDS = 48

    def __init__(self) -> None:
        self.spectrum = Spectrum()

    @classmethod
    def layout(cls, width: int) -> tuple[int, int]:
        """Number of bars, and columns per bar including the gap."""
        step = 2 if width < 30 else max(3, -(-(width + 1) // cls.MAX_BANDS))
        return max(1, (width + 1) // step), step

    def _order(self, count: int) -> np.ndarray:
        """Which frequency band every bar shows."""
        return np.arange(count)

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        count, step = self.layout(width)
        order = self._order(count)
        self.spectrum.update(samples, rate, int(order.max()) + 1, dt)
        levels, peaks = self.spectrum.levels[order], self.spectrum.peaks[order]

        up = np.arange(height)[::-1, None]  # row number counted from the bottom
        filled = levels * height
        whole = filled.astype(int)
        top = PARTIAL[((filled - whole) * len(PARTIAL)).astype(int)]
        cells = np.where(up < whole, ord("#"), np.where(up == whole, top, SPACE))
        colors = np.broadcast_to(row_colors(height)[:, None], cells.shape).copy()

        cap = np.minimum((peaks * height).astype(int), height - 1)
        caps = (up == cap) & (cells == SPACE) & (peaks > 0.02)
        cells[caps] = ord("-")
        colors[caps] = HIGHLIGHT
        floor = (up == 0) & (cells == SPACE)
        cells[floor] = ord("_")
        colors[floor] = DIM_COLOR

        frame = blank(width, height)
        used = min(width, count * step - 1)
        left = (width - used) // 2
        for column in range(step - 1):
            at = left + column + np.arange(count) * step
            keep = at < width
            frame.chars[:, at[keep]] = cells[:, keep]
            frame.colors[:, at[keep]] = colors[:, keep]
        return frame


class Waveform(Picture):
    SECONDS = 0.03

    def __init__(self) -> None:
        self._loudest = 0.05

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        length = min(int(rate * self.SECONDS), len(samples) // 2)
        blur = max(1, length // width)
        smooth = np.convolve(samples, np.ones(blur) / blur, mode="same")
        # Start where the wave crosses zero upwards, so it does not jitter.
        first = (len(samples) - length) // 2
        search = smooth[first - length // 2 : first + length // 2]
        crossings = np.flatnonzero((search[:-1] < 0) & (search[1:] >= 0))
        if len(crossings):
            first += crossings[np.abs(crossings - length // 2).argmin()] - length // 2
        points = np.interp(
            np.linspace(0, length - 1, width), np.arange(length),
            smooth[first : first + length],
        )

        peak = float(np.abs(points).max())
        fade = np.exp(-dt / (0.03 if peak > self._loudest else 1.5))
        self._loudest = max(0.05, peak + (self._loudest - peak) * fade)
        rows = (0.5 - points / self._loudest * 0.48) * height
        rows = np.clip(rows.astype(int), 0, height - 1)

        frame = blank(width, height)
        middle = height // 2
        frame.chars[middle] = ord("-")
        before = np.concatenate([rows[:1], rows[:-1]])
        y = np.arange(height)[:, None]
        # Join each point to the previous one with a vertical stroke.
        stroke = ((y > before) & (y < rows)) | ((y < before) & (y > rows))
        distance = np.abs(y - (height - 1) / 2) / max(1, height / 2)
        shade = (1 + np.clip(distance, 0, 1) * (STEPS - 1)).astype(np.uint8)
        shade = np.broadcast_to(shade, stroke.shape)
        frame.chars[stroke] = ord("|")
        frame.chars[rows, np.arange(width)] = ord("*")
        solid = stroke | (y == rows)
        if self.fine:  # a single line of dots is too thin
            solid[1:] |= solid[:-1].copy()
            solid[:, 1:] |= solid[:, :-1].copy()
            frame.chars[solid] = ord("*")
        frame.colors[solid] = shade[solid]
        return frame


class Mirror(Bars):
    """Bars with the bass in the middle and the treble at both sides."""

    def _order(self, count: int) -> np.ndarray:
        return np.abs(2 * np.arange(count) - (count - 1)) // 2


class Stars(Picture):
    """Flying through space. The music is the engine, and silence stops it."""

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._rng = np.random.default_rng()
        self._stars = np.zeros((0, 3))  # sideways, up, distance

    def _new(self, count: int) -> np.ndarray:
        stars = self._rng.uniform(-1, 1, (count, 3))
        stars[:, 2] = self._rng.uniform(0.05, 1, count)
        return stars

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        count = int(np.clip(width * height / (40 if self.fine else 9), 4, 600 if self.fine else 400))
        if len(self._stars) != count:
            self._stars = self._new(count)
        self.spectrum.update(samples, rate, 32, dt)
        levels = self.spectrum.levels
        bass, loud = float(levels[:6].mean()), float(levels.mean())
        stars = self._stars
        stars[:, 2] -= dt * (0.25 * loud + 0.9 * bass**2)
        x = stars[:, 0] / np.maximum(stars[:, 2], 0.01)
        y = stars[:, 1] / np.maximum(stars[:, 2], 0.01)
        gone = (stars[:, 2] < 0.04) | (np.abs(x) > 1) | (np.abs(y) > 1)
        if bass or loud:  # those that flew past come back far away
            stars[gone] = self._new(int(gone.sum()))
            stars[gone, 2] = self._rng.uniform(0.7, 1, int(gone.sum()))

        frame = blank(width, height)
        order = np.flatnonzero(~gone)
        order = order[np.argsort(-stars[order, 2])]  # the nearest are drawn last
        column = np.round((x[order] + 1) / 2 * (width - 1)).astype(int)
        row = np.round((y[order] + 1) / 2 * (height - 1)).astype(int)
        near = 1 - stars[order, 2]
        looks = np.frombuffer(b"..:+*#@", np.uint8)
        frame.chars[row, column] = looks[np.clip(near * 7.5, 0, 6).astype(int)]
        colors = 1 + np.clip(near * 1.2, 0, 1) * (STEPS - 1)
        colors = np.where(near < 0.15, DIM_COLOR, colors)
        frame.colors[row, column] = colors
        if self.fine:  # the nearer, the larger
            for down, right, least in ((0, 1, 0.5), (1, 0, 0.6), (1, 1, 0.6), (0, 2, 0.8), (1, 2, 0.8)):
                large = near > least
                put(frame, row[large] + down, column[large] + right, ord("#"), colors[large])
        return frame


class Donut(Picture):
    """A donut in 3D. The bass spins it, and it bulges where the music is loud."""

    LIGHT = np.frombuffer(b".,-~:;=!*#$@", np.uint8)  # from dark to bright
    BANDS = 24
    DISTANCE = 5.0

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._tilt, self._roll = 0.9, 0.4

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self.spectrum.update(samples, rate, self.BANDS, dt)
        levels = self.spectrum.levels
        bass, loud = float(levels[:5].mean()), float(levels.mean())
        self._tilt += dt * (0.6 * loud + 1.6 * bass**2)
        self._roll += dt * (0.5 * loud + 0.5 * bass)

        size = min(height / 2, width / (2.4 * self.tall))  # in rows
        around = np.linspace(0, 2 * np.pi, int(np.clip((8 if self.fine else 16) * size, 40, 480 if self.fine else 240)), False)
        tube = np.linspace(0, 2 * np.pi, int(np.clip((3 if self.fine else 9) * size, 24, 160 if self.fine else 120)), False)[:, None]
        # Bass on one side of the ring, treble on the other.
        place = np.abs(np.pi - around) / np.pi * (self.BANDS - 1)
        level = np.interp(place, np.arange(self.BANDS), levels[::-1])
        thick = 0.30 + 0.04 * bass + 0.16 * level

        # The surface, and which way every point of it faces.
        out, up = np.cos(tube), np.sin(tube)
        facing = np.stack([out * np.cos(around), out * np.sin(around),
                           np.broadcast_to(up, (len(tube), len(around)))])
        point = facing * thick
        point[0] += np.cos(around)
        point[1] += np.sin(around)
        a, b = np.cos(self._tilt), np.sin(self._tilt)
        c, d = np.cos(self._roll), np.sin(self._roll)
        turn = np.array([[c, -d, 0], [d, c, 0], [0, 0, 1]]) @ np.array(
            [[1, 0, 0], [0, a, -b], [0, b, a]]
        )
        x, y, z = turn @ point.reshape(3, -1)
        light = np.array([0.35, 0.65, -0.67]) @ turn @ facing.reshape(3, -1)

        zoom = size * self.DISTANCE / 1.5 / (self.DISTANCE + z)
        column = np.round((width - 1) / 2 + 1.1 * self.tall * x * zoom).astype(int)
        row = np.round((height - 1) / 2 - y * zoom).astype(int)
        inside = (column >= 0) & (column < width) & (row >= 0) & (row < height)
        order = np.flatnonzero(inside)
        order = order[np.argsort(-z[order])]  # the nearest are drawn last
        at = row[order], column[order]
        bright = np.clip(light[order], 0, 0.999)
        loudness = np.broadcast_to(level, (len(tube), len(around))).ravel()[order]
        frame = blank(width, height)
        frame.chars[at] = self.LIGHT[(bright * len(self.LIGHT)).astype(int)]
        frame.colors[at] = 1 + (0.55 * bright + 0.45 * loudness) * (STEPS - 1)
        return frame


class Horizon(Picture):
    """A drive towards a sun that beats, between mountains made of the music."""

    BANDS = 32

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._driven = 0.0

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self.spectrum.update(samples, rate, self.BANDS, dt)
        levels = self.spectrum.levels
        bass, loud = float(levels[:6].mean()), float(levels.mean())
        self._driven += dt * (2.0 * loud + 2.5 * bass)

        frame = blank(width, height)
        horizon = int(height * 0.62) // self.down * self.down  # the first row of the ground
        self._draw_sun(frame, horizon, bass)
        self._draw_mountains(frame, horizon, levels)
        self._draw_ground(frame, horizon)
        return frame

    def _draw_sun(self, frame: Frame, horizon: int, bass: float) -> None:
        width = frame.chars.shape[1]
        size = max(1.0, horizon * (0.74 + 0.26 * bass))
        across = (np.arange(width) - (width - 1) / 2) / (1.05 * self.tall)
        up = horizon - 0.5 - np.arange(horizon)[:, None]
        disc = np.hypot(across, up) < size
        # Dark stripes sink through the lower half.
        stripe = (up / self.down + self._driven * 1.5) % 3 < 1
        disc &= ~(stripe & (up < size * 0.55))
        color = STEPS - np.clip(up / size, 0, 1) * (STEPS * 0.55)
        frame.chars[:horizon][disc] = ord("#")
        frame.colors[:horizon][disc] = np.broadcast_to(color, disc.shape)[disc]

    def _draw_mountains(self, frame: Frame, horizon: int, levels: np.ndarray) -> None:
        width = frame.chars.shape[1]
        x = np.arange(width)
        side = np.abs(x - (width - 1) / 2) / (width / 2)
        rough = np.interp(side * (self.BANDS - 1), np.arange(self.BANDS), levels)
        # Lower in the middle, where the road and the sun are.
        tall = (0.12 + 0.88 * rough) * np.clip(side * 1.9 - 0.12, 0, 1) * horizon * 0.95
        spread = max(1, width // 40)
        window = np.hanning(2 * spread + 3)[1:-1]
        tall = np.convolve(
            np.pad(tall, spread, mode="edge"), window / window.sum(), mode="valid"
        )
        up = horizon - 1 - np.arange(horizon)[:, None]
        rows = np.floor(tall).astype(int)
        behind = up < rows
        frame.chars[:horizon][behind] = SPACE
        there = np.flatnonzero((tall > 0.5) & (rows < horizon))
        after = np.append(rows[1:], rows[-1:])
        mark = np.select([after > rows, after < rows], [ord("/"), ord("\\")], ord("_"))
        top = horizon - 1 - rows[there]
        color = 1 + np.clip(tall / max(1, horizon), 0, 1) * (STEPS // 2)
        frame.chars[top, there] = mark[there]
        frame.colors[top, there] = color[there]
        # A few lines on the slopes, so that they look solid.
        ridge = behind & ((x + 2 * up) % 9 == 0)
        frame.chars[:horizon][ridge] = ord(":")
        frame.colors[:horizon][ridge] = DIM_COLOR

    def _draw_ground(self, frame: Frame, horizon: int) -> None:
        height, width = frame.chars.shape
        deep = height - horizon
        if deep < 1:
            return
        x = np.arange(width) - (width - 1) / 2
        gap = max(6.0, width / 9)  # between the lines, at the bottom
        for row in range(deep):
            near = (row + 0.6) / deep  # 0 at the horizon, 1 at the viewer
            apart = gap * (0.12 + 0.88 * near) * 1.6
            line = x / apart
            nearest = np.round(line)
            wide = 0.5
            if self.fine:  # slanted lines reach the next row; where they crowd, there are none
                slant = np.abs(nearest) * gap * 0.7 / deep
                wide = np.where(slant < 0.2 * apart, np.maximum(slant, 0.5), -1)
            on = np.abs(line - nearest) * gap * (0.12 + 0.88 * near) * 1.6 <= wide
            # Lines across the road, closer together far away, coming nearer.
            far, close = 1.6 / near, 1.6 / (near + 1 / deep)
            crossed = np.floor(far + self._driven) > np.floor(close + self._driven)
            if self.fine:  # so far away the lines would run together
                crossed &= far - close < 0.3
            at = frame.chars[horizon + row], frame.colors[horizon + row]
            if crossed or row == 0:
                at[0][:] = ord("_")
                at[1][:] = 1 + near * (STEPS // 3)
            mark = np.select([nearest < 0, nearest > 0], [ord("/"), ord("\\")], ord("|"))
            at[0][on] = mark[on]
            at[1][on] = 1 + near * (STEPS // 3)


class Galaxy(Picture):
    """A spiral of stars. Bass lights up the core, treble the outer arms."""

    ARMS = 2

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._rng = np.random.default_rng()
        self._turn = 0.0
        self._stars = np.zeros((4, 0))  # radius, angle, brightness, height

    def _prepare(self, count: int) -> None:
        if self._stars.shape[1] == count:
            return
        rng = self._rng
        radius = rng.uniform(0.05, 1, count)
        arm = rng.integers(0, self.ARMS, count) * 2 * np.pi / self.ARMS
        angle = arm + 5.0 * radius + rng.normal(0, 0.2, count)
        core = rng.random(count) < 0.22  # a round, dense middle
        radius[core] = np.abs(rng.normal(0, 0.11, core.sum()))
        angle[core] = rng.uniform(0, 2 * np.pi, core.sum())
        self._stars = np.stack(
            [radius, angle, rng.uniform(0.25, 1, count) ** 2, rng.normal(0, 1, count)]
        )

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self._prepare(int(np.clip(width * height * 0.8, 20, 7000 if self.fine else 2500)))
        self.spectrum.update(samples, rate, 32, dt)
        levels = self.spectrum.levels
        bass, loud = float(levels[:6].mean()), float(levels.mean())
        self._turn += dt * (0.9 * loud + 0.9 * bass**2)

        radius, angle, bright, lift = self._stars
        level = np.interp(radius * 31, np.arange(32), levels)
        out = radius * (0.86 + 0.18 * bass)
        angle = angle - self._turn
        # Seen from the side, with a slight lean.
        flat, deep = np.cos(angle) * out, np.sin(angle) * out
        x = flat
        y = deep * 0.98 + flat * 0.10 + lift * (0.02 + 0.06 * level)
        column = np.round((x + 1) / 2 * (width - 1)).astype(int)
        row = np.round((y + 1) / 2 * (height - 1)).astype(int)
        inside = (column >= 0) & (column < width) & (row >= 0) & (row < height)
        cell = (row * width + column)[inside]
        glow = (bright * (0.2 + 1.1 * level**1.5) * (1.25 - 0.6 * radius))[inside]
        total = np.bincount(cell, glow, width * height).reshape(height, width)
        far = np.bincount(cell, (glow * radius[inside]), width * height)
        far = far.reshape(height, width) / np.maximum(total, 1e-9)

        looks = np.frombuffer(b" .:+*#@", np.uint8)
        light = 1 - np.exp(-1.5 * total)
        light = np.where(total > 0.04, np.maximum(light, 0.15), 0)
        chars = looks[(np.clip(light, 0, 0.999) * len(looks)).astype(int)]
        colors = (1 + far * (STEPS - 1)).astype(np.uint8)
        colors[light < 0.2] = DIM_COLOR
        colors[(light > 0.85) & (far < 0.2)] = HIGHLIGHT
        return Frame(chars, colors)


class Helix(Picture):
    """A turning double helix. Each part is as wide as its pitch is loud."""

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._turn = 0.0

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self.spectrum.update(samples, rate, 32, dt)
        levels = self.spectrum.levels
        bass, loud = float(levels[:6].mean()), float(levels.mean())
        self._turn += dt * (2.2 * loud + 3.0 * bass**2)

        x = np.arange(width)
        middle = np.abs(x - (width - 1) / 2) / (width / 2)  # the bass is in the middle
        level = np.interp(middle * 31, np.arange(32), levels)
        smooth = np.ones(7) / 7
        level = np.convolve(np.pad(level, 3, mode="edge"), smooth, mode="valid")
        reach = (height - 1) / 2 * (0.35 + 0.65 * level)
        angle = x * np.pi / max(6.0, height * 0.95 * self.tall) + self._turn
        center = (height - 1) / 2
        rows = np.stack([center + np.sin(angle) * reach, center - np.sin(angle) * reach])
        near = np.stack([np.cos(angle), -np.cos(angle)])

        frame = blank(width, height)
        y = np.arange(height)[:, None]
        low, high = np.sort(rows, axis=0)
        rung = (y > low) & (y < high) & (x // (self.down // 2 or 1) % 4 == int(width // 2) % 4)
        frame.chars[rung] = np.where(y < center, ord("|"), ord(":")).repeat(width, 1)[rung]
        frame.colors[rung] = np.where(
            level > 0.6, 1 + level * (STEPS - 1), DIM_COLOR
        ).astype(np.uint8)[None].repeat(height, 0)[rung]

        looks = np.frombuffer(b".:=*#@", np.uint8)
        shade = np.clip((near + 1) / 2, 0, 0.999)
        for strand in np.argsort(near, axis=0):  # the one behind first
            row, light = rows[strand, x], shade[strand, x]
            before = np.concatenate([row[:1], row[:-1]])
            # Tall enough to join its neighbour, and thicker in front.
            grow = (0.35 + 0.45 * light) * (0.6 * self.down if self.fine else 1)
            top, bottom = np.minimum(row, before) - grow, np.maximum(row, before) + grow
            solid = (y >= top) & (y <= bottom)
            solid[np.clip(np.round(row), 0, height - 1).astype(int), x] = True
            mark = looks[(light * len(looks)).astype(int)]
            color = np.where(light < 0.2, DIM_COLOR, 1 + level * (STEPS - 1))
            color = np.where(light > 0.93, HIGHLIGHT, color).astype(np.uint8)
            frame.chars[solid] = np.broadcast_to(mark, solid.shape)[solid]
            frame.colors[solid] = np.broadcast_to(color, solid.shape)[solid]
        return frame


class Fireworks(Picture):
    """One for every beat, smaller ones for the drums in between, over a city."""

    MOST = 1200  # sparks at the same time

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._rng = np.random.default_rng()
        self._size: tuple[int, int] | None = None
        self._rhythm = Rhythm()
        self._beats = 0
        self._flash = 0.0  # the windows light up with the beat

    def _explode(self, hit: Hit) -> None:
        """Sparks in every direction. Positions and speeds are in rows."""
        rng, (width, height), power = self._rng, self._size, hit.strength
        beat, glitter = hit.kind == "beat", hit.kind == "high"
        if beat:
            self._beats += 1
            self._flash = 1.0
            # Left and right take turns, which makes the beat easy to see.
            x = rng.uniform(0.14, 0.44)
            x = 1 - x if self._beats % 2 else x
            count, reach, life = int(60 + 60 * power), 1.5 + 1.1 * power, (0.6, 1.2)
        elif glitter:  # cymbals: a short sparkle
            x, count, reach, life = rng.uniform(0.05, 0.95), 7, 0.5, (0.15, 0.4)
        else:  # another drum
            x = rng.uniform(0.1, 0.9)
            count, reach, life = int(18 + 20 * power), 0.7 + 0.5 * power, (0.35, 0.7)
        x *= width / self.tall
        y = rng.uniform(0.08, 0.6) * height if glitter else rng.uniform(0.2, 0.48) * height
        around = rng.uniform(0, 2 * np.pi, count)
        if not beat or self._beats % 4 == 0:  # a ring
            speed = np.full(count, 1.0)
        else:  # a ball, seen from outside
            speed = np.sqrt(1 - rng.uniform(-1, 1, count) ** 2)
        speed *= height * reach
        new = np.empty((count, 7))
        new[:, 0], new[:, 1] = x, y
        new[:, 2], new[:, 3] = np.cos(around) * speed, np.sin(around) * speed
        new[:, 4] = 0  # age
        new[:, 5] = rng.uniform(*life, count)  # lifetime
        new[:, 6] = HIGHLIGHT if glitter else rng.integers(1, STEPS + 1)
        self._sparks = np.concatenate([self._sparks, new])[-self.MOST :]

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        if self._size != (width, height):
            self._size = (width, height)
            self._sparks = np.zeros((0, 7))
            self._glow = np.zeros((height, width))
            self._color = np.zeros((height, width), np.uint8)
        self.spectrum.update(samples, rate, 32, dt)
        levels = self.spectrum.levels
        self._flash *= np.exp(-dt / 0.12)
        for hit in self._rhythm.update(samples, rate, dt):
            self._explode(hit)

        sparks = self._sparks
        self._glow *= np.exp(-dt / 0.13)
        parts = max(1, round(dt * (180 if self.fine else 90)))  # small steps, so that trails have no gaps
        for _ in range(parts if len(sparks) else 0):
            sparks[:, 2:4] *= np.exp(-dt / parts * 4.5)
            sparks[:, 3] += height * 0.35 * dt / parts
            sparks[:, :2] += sparks[:, 2:4] * dt / parts
            sparks[:, 4] += dt / parts
            left = np.clip(1 - sparks[:, 4] / sparks[:, 5], 0, 1)
            column = np.round(sparks[:, 0] * self.tall).astype(int)
            row = np.round(sparks[:, 1]).astype(int)
            seen = (column >= 0) & (column < width) & (row >= 0) & (row < height)
            seen &= left > 0
            at = row[seen], column[seen]
            brighter = left[seen] ** 0.6 > self._glow[at]
            at = at[0][brighter], at[1][brighter]
            self._glow[at] = left[seen][brighter] ** 0.6
            young = sparks[seen, 4][brighter] < 0.12
            self._color[at] = np.where(young, HIGHLIGHT, sparks[seen, 6][brighter])
        self._sparks = sparks[sparks[:, 4] < sparks[:, 5]]

        looks = np.frombuffer(b" .:+*#@", np.uint8)
        light = np.where(self._glow > 0.08, np.maximum(self._glow, 0.15), 0)
        chars = looks[(np.clip(light, 0, 0.999) * len(looks)).astype(int)]
        colors = np.where(light < 0.3, DIM_COLOR, self._color).astype(np.uint8)
        self._draw_skyline(chars, colors, levels)
        return Frame(chars, colors)

    def _draw_skyline(self, chars, colors, levels: np.ndarray) -> None:
        height, width = chars.shape
        across = np.arange(width) // (2 if self.fine else 1)
        house = across // 4
        place = (house * 7 % 32).astype(int)  # neighbours differ, as in a city
        tall = (0.4 + levels[place]) * height * 0.2
        up = np.arange(height)[::-1, None]
        wall = across % 4 != 3
        solid = (up < np.floor(tall)) & wall
        chars[solid] = ord("|")
        colors[solid] = DIM_COLOR
        ground = (up == 0) & ~solid
        chars[ground] = ord("_")
        colors[ground] = DIM_COLOR
        window = solid & (up // self.down % 2 == 0) & (across % 4 == 1)
        lit = self._flash > 0.25
        chars[window] = ord("#") if lit else SPACE if self.fine else ord("o")
        colors[window] = HIGHLIGHT if lit else DIM_COLOR


def put(frame: Frame, row, column, char, color) -> None:
    """Draw points wherever they fall; those outside the picture are left out."""
    height, width = frame.chars.shape
    row, column = np.rint(row).astype(int), np.rint(column).astype(int)
    seen = (row >= 0) & (row < height) & (column >= 0) & (column < width)
    if not (seen.size and seen.all()):  # rarely, so that it is worth asking
        row, column, char, color = (
            np.broadcast_to(values, seen.shape)[seen] for values in (row, column, char, color)
        )
    frame.chars[row, column] = char
    frame.colors[row, column] = color


class Train:
    """A night train. The song draws the hills it passes, and lights its windows."""

    # The engine and a wagon, small and large. "o" are wheels, "w" are windows.
    SMALL = (
        (
            r"  ____      _  ",
            r" |[] |_____|_| ",
            r" |___|________)",
            r"-(o)--(o)-(o)=>",
        ),
        (
            r" __________ ",
            r" |w w w w | ",
            r" |________| ",
            r"-(o)----(o)-",
        ),
    )
    LARGE = (
        (
            r"  _________          ___  ",
            r"  \  ___  /   __     \_/  ",
            r"   ||   ||___(__)____|_|_ ",
            r"   ||___||  .  .  .  .   )",
            r"  _|_____|__:__:__:__:___)",
            r"-(o)=(o)===(o)==(o)==(o)\_>",
        ),
        (
            r"   ________________   ",
            r"  /________________\  ",
            r"  | ww  ww  ww  ww |  ",
            r"  |----------------|  ",
            r"  |________________|  ",
            r"--(o)-(o)----(o)-(o)--",
        ),
    )
    SMOKE = 2.4  # seconds until a puff is gone

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._rhythm = Rhythm()
        self._speed = 0.0  # columns per second
        self._gone = 0.0  # columns travelled
        self._bass = self._treble = 0.0  # smooth, for the hills
        self._far = self._near = np.zeros(0)  # height of the hills in every column
        self._puffs: list[list[float]] = []  # age, and how big
        self._sky: Frame | None = None  # always the same, so it is drawn once
        self._steam = 0.0  # seconds since the last small puff

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self.spectrum.update(samples, rate, 32, dt)
        levels = self.spectrum.levels
        playing, loud = bool(levels.any()), float(levels.mean())
        self._speed += (playing * (8 + 10 * loud) - self._speed) * (1 - np.exp(-dt / 0.4))
        if not playing and self._speed < 0.1:
            self._speed = 0.0
        ease = 1 - np.exp(-dt / 0.35)
        self._bass += (float(levels[:8].mean()) - self._bass) * ease
        self._treble += (float(levels[12:].mean()) - self._treble) * ease
        if len(self._far) != width:
            land = self._land(np.arange(-width, 0) + 1, 0.0)  # before the song
            self._far = self._near = land
        before, self._gone = self._gone, self._gone + self._speed * dt
        # What is near passes faster than what is far away.
        self._far = self._pass(self._far, before * 0.4, self._gone * 0.4, self._treble)
        self._near = self._pass(self._near, before * 0.7, self._gone * 0.7, self._bass)

        for puff in self._puffs:
            puff[0] += dt
        self._puffs = [puff for puff in self._puffs if puff[0] < self.SMOKE]
        for hit in self._rhythm.update(samples, rate, dt):
            if hit.kind == "beat":
                self._puffs.append([0.0, 0.55 + 0.45 * hit.strength])
        self._steam += dt
        if playing and self._steam > 0.45:  # a little steam all the time
            self._steam = 0.0
            self._puffs.append([0.0, 0.22])

        if self._sky is None or self._sky.chars.shape != (height, width):
            self._sky = blank(width, height)
            self._draw_sky(self._sky)
        frame = Frame(self._sky.chars.copy(), self._sky.colors.copy())
        rail = height - 1
        engine, wagon = self.LARGE if height >= 13 and width >= 60 else self.SMALL
        roofs = min(len(engine), rail // 2)  # the land behind the train starts there
        free = rail - roofs
        self._draw_hills(frame, self._far, 0.6 * free, free, 1, int(self._gone * 0.4))
        self._draw_hills(
            frame, self._near, 0.5 * free, free + 1, STEPS // 3, int(self._gone * 0.7), True
        )
        x = np.arange(width)
        passed = x + int(self._gone)
        if height >= 8:
            for column in np.flatnonzero(passed % 34 == 0):  # telegraph poles
                put(frame, rail - np.arange(1, roofs + 3), column, ord("|"), DIM_COLOR)
                put(frame, rail - roofs - 2, column + np.arange(-2, 3), ord("-"), DIM_COLOR)
        put(frame, rail, x, np.where(passed % 6 == 0, ord("+"), ord("=")), DIM_COLOR)
        self._draw_train(frame, rail, levels, engine, wagon)
        return frame

    @staticmethod
    def _pass(hills: np.ndarray, before: float, now: float, level: float) -> np.ndarray:
        """Move on; what comes into view on the right is as high as the music."""
        new = np.arange(int(before), int(now)) + 1
        if not len(new):
            return hills
        return np.concatenate([hills, Train._land(new, level)])[-len(hills) :]

    @staticmethod
    def _land(at: np.ndarray, level: float) -> np.ndarray:
        """It rolls a little by itself, so that a quiet part is not flat."""
        return 0.12 + 0.07 * np.sin(at / 5.0) + 0.05 * np.sin(at / 2.3) + 0.8 * level

    def _draw_sky(self, frame: Frame) -> None:
        height, width = frame.chars.shape
        rng = np.random.default_rng(3)  # the same stars every time
        stars = max(1, width * height // 60)
        put(frame, rng.integers(0, max(1, height * 2 // 3), stars),
            rng.integers(0, width, stars), np.where(np.arange(stars) % 6, ord("."), ord("+")),
            DIM_COLOR)
        size = min(height * 0.16, width * 0.05)
        y = np.arange(height)[:, None] - size - 0.5
        x = (np.arange(width) - width * 0.14) / 2.1
        moon = np.hypot(x, y) < size
        shadow = np.hypot(x - size * 0.7, y + size * 0.25) < size  # makes it a crescent
        frame.chars[moon] = SPACE
        frame.chars[moon & ~shadow] = ord("#")
        frame.colors[moon & ~shadow] = HIGHLIGHT

    def _draw_hills(
        self, frame: Frame, hills, tall: float, ground: int, color: int, passed: int, trees=False
    ) -> None:
        height, width = frame.chars.shape
        smooth = np.convolve(np.pad(hills, 3, mode="edge"), np.ones(7) / 7, mode="valid")
        top = ground - 1 - smooth * tall
        row = np.floor(top).astype(int)
        x, y = np.arange(width), np.arange(height)[:, None]
        behind = y > row
        frame.chars[behind] = SPACE  # a hill hides what is behind it
        # Grass, thinner further down. It belongs to the land, so it moves along.
        at = x + passed
        grass = behind & ((at * 7 + y * 11) % (9 + 4 * np.clip(y - row, 0, 5)) == 0)
        grass &= y < ground + (2 if trees else 0)
        frame.chars[grass] = ord(",") if trees else ord(".")
        frame.colors[grass] = color if trees else DIM_COLOR
        marks = np.frombuffer(b"'~-_", np.uint8)[((top - row) * 4).astype(int)]
        shade = color + np.clip(smooth * 1.3, 0, 1) * (STEPS // 2)
        put(frame, row, x, marks, shade)
        if trees and height >= 10:
            tree = np.flatnonzero((at % 23 == 0) | (at % 37 == 5))
            put(frame, row[tree] - 1, tree, ord("^"), color)
            put(frame, row[tree], tree + np.arange(-1, 2)[:, None],
                np.frombuffer(b"/|\\", np.uint8)[:, None], color)

    def _draw_smoke(self, frame: Frame, row: float, column: float) -> None:
        """Soft clouds, which grow and thin out while the train leaves them."""
        if not self._puffs:
            return
        height, width = frame.chars.shape
        age, big = np.array(self._puffs).T[:, :, None]
        old = age / self.SMOKE
        size = (0.6 + 1.5 * old) * big
        y = np.arange(height) - row + 0.3 * height * old**0.7
        x = (np.arange(width) - column + self._speed * 0.8 * age) / 2.1
        tall = np.exp(-((y / size) ** 2)) * (1 - old) ** 1.3
        cloud = tall.T @ np.exp(-((x / (size * 1.5)) ** 2))  # all puffs together
        looks = np.frombuffer(b" .:+oO@", np.uint8)
        light = np.clip(cloud * 1.1, 0, 0.999)
        seen = light > 0.15
        frame.chars[seen] = looks[(light * len(looks)).astype(int)][seen]
        frame.colors[seen] = np.where(light < 0.5, DIM_COLOR, HIGHLIGHT)[seen]

    def _draw_train(self, frame: Frame, rail: int, levels: np.ndarray, engine, wagon) -> None:
        height, width = frame.chars.shape
        large = engine is self.LARGE[0]
        long, step = max(map(len, engine)), len(wagon[0])
        wagons = max(1, int((width * 0.78 - long) // step))
        front = (width + wagons * step + long) // 2
        left = front - long
        roof = rail - len(engine)
        self._draw_smoke(frame, roof - 0.8, left + engine[0].rindex("_") - (1 if large else 0))

        # The headlight, on whatever lies ahead.
        reach = np.arange(1, min(22, max(2, width - front)))
        lamp = rail - 3 if large else rail - 2
        for up in (-1, 0, 1):
            beam = reach[(reach > 5 * abs(up)) & ((reach + up) % 2 == 0)]
            beam = beam[front + beam < width]
            open_air = frame.chars[lamp + up, front + beam] == SPACE if 0 <= lamp + up < height else []
            put(frame, lamp + up, (front + beam)[open_air], ord("-" if up == 0 else "."),
                STEPS // 2 if up == 0 else DIM_COLOR)

        # All cars side by side, one row at a time. NUL is where one can look through.
        wheel = "|/-\\"[int(self._gone / 2) % 4]
        start = left - wagons * step
        for number, (car, last) in enumerate(zip(wagon, engine)):
            line = "".join(
                part[: len(part) - len(part.lstrip())].replace(" ", "\0")
                + part.strip()
                + part[len(part.rstrip()) :].replace(" ", "\0")
                for part in [car] * wagons + [last]
            )
            low = number == len(engine) - 1
            chars = np.frombuffer((line.replace("o", wheel) if low else line).encode(), np.uint8)
            solid = np.flatnonzero(chars)
            # Roofs catch the moonlight; the wheels are in the dark.
            color = STEPS // 3 if low else STEPS if number < 2 else STEPS * 3 // 4
            put(frame, roof + number, start + solid, chars[solid], color)
            if "w" in line:
                panes = roof + number, start + np.flatnonzero(chars == ord("w"))[::-1]
        # Every window is a pitch: bass at the engine, treble at the end.
        row, columns = panes
        pane = np.arange(len(columns)) // (2 if large else 1)
        level = levels[pane * 32 // (pane[-1] + 1)]
        mark = np.select([level > 0.65, level > 0.35], [ord("#"), ord("o")], ord("."))
        color = np.where(level > 0.65, HIGHLIGHT, np.where(level > 0.35, STEPS // 2 + 1, DIM_COLOR))
        put(frame, row, columns, mark, color)


class City:
    """A skyline at night: every building is a pitch, every beat brings a car."""

    CROSSING = 2.5  # seconds a car needs

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._rhythm = Rhythm()
        self._size: tuple[int, int] | None = None
        self._cars: list[list[float]] = []  # how far (0..1), and direction
        self._beats = 0

    def _prepare(self, width: int, height: int) -> None:
        if self._size == (width, height):
            return
        self._size = (width, height)
        rng = np.random.default_rng(7)  # the same city every time
        # A building ends in a wall, so its columns are counted from the left one.
        wide = rng.choice([6, 8, 10], width // 6 + 1)
        ends = np.cumsum(wide)
        x = np.arange(width)
        self._house = np.searchsorted(ends, x, side="right")
        self._inside = x - (ends - wide)[self._house]
        self._wide = wide[self._house]
        self._count = int(self._house[-1]) + 1
        self._share = rng.uniform(0.7, 1, self._count)
        self._tall = np.zeros(self._count)
        self._curtain = rng.uniform(0.1, 1, (height, width))
        self._stars = rng.random((height, width)) < 0.025

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self._prepare(width, height)
        self.spectrum.update(samples, rate, self._count, dt)
        # Houses are heavier than bars, so they move more slowly.
        self._tall += (self.spectrum.levels - self._tall) * (1 - np.exp(-dt / 0.09))
        for car in self._cars:
            car[0] += dt / self.CROSSING
        self._cars = [car for car in self._cars if car[0] < 1]
        for hit in self._rhythm.update(samples, rate, dt):
            if hit.kind == "beat":
                self._beats += 1
                self._cars.append([0.0, 1 if self._beats % 2 else -1])

        frame = blank(width, height)
        frame.chars[self._stars] = ord(".")
        road = 2 if height >= 6 else 0
        ground = height - road
        level = self._tall[self._house]
        rows = np.floor((0.18 + 0.82 * level * self._share[self._house]) * (ground - 1))
        up = ground - 1 - np.arange(height)[:, None]
        solid = (up >= 0) & (up < rows) & (self._inside < self._wide - 1)
        edge = (self._inside == 0) | (self._inside == self._wide - 2)
        paint = np.broadcast_to((1 + level * (STEPS - 1)).astype(np.uint8), solid.shape)
        frame.chars[solid] = SPACE
        wall = solid & edge
        frame.chars[wall] = ord("|")
        frame.colors[wall] = paint[wall]
        roof = (up == rows) & (self._inside < self._wide - 1) & ~edge
        frame.chars[roof] = ord("_")
        frame.colors[roof] = paint[roof]
        window = solid & ~edge & (self._inside % 2 == 0) & (up % 2 == 1)
        lit = window & (self._curtain < level)
        frame.chars[window] = ord(".")
        frame.chars[lit] = ord("o")
        frame.colors[lit] = HIGHLIGHT
        if road:
            frame.chars[ground] = ord("=")
            for gone, way in self._cars:
                shape = np.frombuffer(b"o=o>" if way > 0 else b"<o=o", np.uint8)
                at = gone * (width + 8) - 4
                at = at if way > 0 else width - 4 - at
                put(frame, height - 1, round(at) + np.arange(4), shape, HIGHLIGHT)
        return frame


class Vinyl(Picture):
    """A record. The needle cuts the music into it, bass near the label."""

    BANDS = 24
    SLOTS = 120  # around the record
    LABEL = 0.3

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._rhythm = Rhythm()
        self._groove = np.zeros((self.BANDS, self.SLOTS))
        self._turn = 0.0  # in slots
        self._speed = 0.0  # 0..1
        self._nod = 0.0

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self.spectrum.update(samples, rate, self.BANDS, dt)
        levels = self.spectrum.levels
        playing = bool(levels.any())
        self._speed += (playing - self._speed) * (1 - np.exp(-dt / 0.25))
        if not playing and self._speed < 0.02:
            self._speed = 0.0
        before, self._turn = self._turn, self._turn + dt * self._speed * self.SLOTS / 2.4
        self._nod *= np.exp(-dt / 0.12)
        if any(hit.kind == "beat" for hit in self._rhythm.update(samples, rate, dt)):
            self._nod = 1.0

        size = max(0.5, min(height / 2, width / (2.7 * self.tall)))  # in rows
        middle, center = (height - 1) / 2, (width - 1) / 2 - size * 0.35
        y = np.arange(height)[:, None] - middle
        x = (np.arange(width) - center) / (1.05 * self.tall)
        far = np.hypot(x, y) / size
        slot = np.arctan2(y, x) / (2 * np.pi) * self.SLOTS
        # The needle stands still at slot 0 while the record passes under it.
        passed = np.arange(int(before), int(self._turn) + 1) % self.SLOTS
        self._groove[:, -passed % self.SLOTS] = levels[:, None]
        place = (slot - self._turn).astype(int) % self.SLOTS

        frame = blank(width, height)
        band = (far - self.LABEL) / (1 - self.LABEL) * self.BANDS
        level = self._groove[np.clip(band, 0, self.BANDS - 1).astype(int), place]
        disc = far <= 1
        light = np.clip(0.12 + 0.85 * level, 0, 0.999)
        frame.chars[disc] = SHADES[(light * len(SHADES)).astype(int)][disc]
        color = np.where(level < 0.08, DIM_COLOR, 1 + level * (STEPS - 1))
        frame.colors[disc] = color[disc]
        label = far < self.LABEL
        half = place < self.SLOTS // 2  # two halves, so that it is seen turning
        frame.chars[label] = np.where(half, ord("#"), ord("="))[label]
        frame.colors[label] = np.where(half, HIGHLIGHT, STEPS)[label]
        put(frame, middle, center, ord("o"), DIM_COLOR)

        # The arm: from its base beside the record down to the needle.
        base = -0.85 * size, 1.32 * size
        needle = 0.0, (0.72 - 0.12 * self._nod) * size
        way = np.linspace(0, 1, 2 * height + 2)
        row = middle + base[0] + (needle[0] - base[0]) * way
        column = center + 1.05 * self.tall * (base[1] + (needle[1] - base[1]) * way)
        put(frame, row, column, ord("/"), HIGHLIGHT)
        if self.fine:
            blob = np.arange(-2, 3)
            for near in blob:  # a thicker arm, its base and the needle
                put(frame, row, column + near / 2, ord("/"), HIGHLIGHT)
                put(frame, row[0] + near, column[0] + 1.5 * blob, ord("/"), HIGHLIGHT)
                put(frame, row[-1] + near / 2, column[-1] + blob, ord("/"), HIGHLIGHT)
            return frame
        put(frame, row[0], column[0] + np.arange(-1, 2), np.frombuffer(b"(@)", np.uint8), HIGHLIGHT)
        put(frame, row[-1], column[-1] + np.arange(-1, 1), ord("#"), HIGHLIGHT)
        return frame


class Jellyfish(Picture):
    """They swim with the beat, and every tentacle waves to its own pitch."""

    ARMS = 7

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._rhythm = Rhythm()
        rng = np.random.default_rng()
        self._specks = rng.random((2, 400))  # what floats in the water
        self._swum = 0.0
        self._wave = 0.0
        self._pulse = 0.0
        self._lift = 0.0

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self.spectrum.update(samples, rate, 32, dt)
        levels = self.spectrum.levels
        bass, loud = float(levels[:6].mean()), float(levels.mean())
        for hit in self._rhythm.update(samples, rate, dt):
            if hit.kind == "beat":
                self._pulse = 1.0
        self._pulse *= np.exp(-dt / 0.22)
        self._lift += (self._pulse - self._lift) * (1 - np.exp(-dt / 0.25))
        self._wave += dt * (3.0 * loud + 3.0 * bass)
        self._swum += dt * (0.10 * loud + 0.25 * bass**2)

        frame = blank(width, height)
        count = int(np.clip(width * height / (45 * self.down * 2 / self.tall), 1, self._specks.shape[1]))
        x, y = self._specks[:, :count]
        put(frame, (y + self._swum) % 1 * height - 0.5, x * width - 0.5,
            np.where(np.arange(count) % 5, ord("."), ord("o")), DIM_COLOR)
        if width > 2.5 * self.tall * height:  # room for two smaller ones, further away
            for side, share in ((-0.33, 0.62), (0.33, 0.5)):
                self._draw_one(frame, (0.5 + side) * width, share, levels, 2 * side)
        self._draw_one(frame, (width - 1) / 2, 1.0, levels, 0.0)
        return frame

    def _draw_one(self, frame, center, share: float, levels, late: float) -> None:
        height, width = frame.chars.shape
        size = max(1.0, min(height * 0.42, width / (2.5 * self.tall)) * share)  # height of the bell
        # On the beat it closes, which pushes it up.
        wide = size * (1.25 - 0.3 * self._pulse)
        center = center + np.sin(self._wave * 0.2 + late * 5) * size * 0.5
        rim = height * (0.55 + 0.1 * late) - self._lift * height * 0.16
        loud = float(levels.mean())

        # Tentacles first, so that the bell covers where they begin.
        down = np.arange(max(2, int(size * 1.7)))[:, None]
        reach = down / (len(down) - 1)
        arm = np.arange(self.ARMS)
        level = levels[: self.ARMS * 4].reshape(self.ARMS, 4).mean(axis=1)
        side = (arm - (self.ARMS - 1) / 2) / (self.ARMS / 2)
        swing = (0.12 + 0.55 * level) * self.tall / 2 * size * reach**0.7
        column = center + 1.05 * self.tall * side * wide * 0.85 * (1 - 0.25 * reach)
        column = column + np.sin(self._wave - down / self.down * 0.9 + arm * 1.3) * swing
        slope = np.gradient(column, axis=0)
        mark = np.select([slope > 0.35, slope < -0.35], [ord("\\"), ord("/")], ord("|"))
        color = np.where(level > 0.05, 1 + level * (STEPS - 1), DIM_COLOR)
        mark[reach > 0.7 + 0.3 * (arm % 2)] = 0  # every other one is shorter
        row = np.where(mark > 0, rim + 1 + down, -1)
        put(frame, row, column, mark, color)

        y = rim - np.arange(height)[:, None]
        x = (np.arange(width) - center) / (1.05 * self.tall)
        out = np.hypot(x / wide, np.maximum(y, 0) / size)
        bell = (out <= 1) & (y > -0.5)
        glow = np.clip(0.25 + 0.75 * out**3 + 0.5 * self._pulse * (1 - out), 0, 1)
        light = np.clip(glow * (0.45 + 0.75 * loud), 0, 0.999)
        frame.chars[bell] = SHADES[1:][(light * (len(SHADES) - 1)).astype(int)][bell]
        frame.colors[bell] = (1 + np.clip(0.3 * out + loud, 0, 1) * (STEPS - 1))[bell]
        hem = bell & (y <= 0.5 * self.down)
        frame.chars[hem] = np.where(np.arange(width) % 2, ord("~"), ord("-"))[None].repeat(height, 0)[hem]
        spot = bell & (out < 0.75) & ~hem
        spot &= (np.round(x * 2 / self.down).astype(int) % 5 == 0)
        spot &= np.round(y / self.down).astype(int) % (3 if self.fine else 2) == 0
        frame.chars[spot] = ord("@" if self.fine else "*")
        frame.colors[spot] = HIGHLIGHT


@lru_cache(maxsize=512)
def _points(lines: tuple[str, ...]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Row, column and character of everything in a small picture but its spaces."""
    dots = [(y, x, SPACE if c == "`" else ord(c))
            for y, line in enumerate(lines) for x, c in enumerate(line) if c != " "]  # fmt: skip
    return tuple(np.array(dots, int).reshape(-1, 3).T)


def stamp(frame: Frame, top: int, left: int, lines: tuple[str, ...], color) -> None:
    """Draw a small picture. Spaces let through what is behind; "`" is an empty spot."""
    row, column, char = _points(lines)
    put(frame, top + row, left + column, char, color)


class Scene:
    """What the quiet pictures share: pitches, beats, and a pace set by the music."""

    BANDS = 24

    def __init__(self) -> None:
        self.spectrum = Spectrum()
        self._rhythm = Rhythm()
        self._size: tuple[int, int] | None = None
        self._pace = 0.0  # 0 in silence, about 1 in loud music
        self._pulse = 0.0  # 1 on the beat, then fading
        self._time = 0.0  # goes on only while there is music
        self._glow = np.zeros(self.BANDS)  # the pitches, but slower: calm for the eyes

    def _listen(self, samples, rate: int, dt: float) -> list[Hit]:
        """Follow the music. Returns the beats."""
        self.spectrum.update(samples, rate, self.BANDS, dt)
        loud = min(1.0, 2.2 * float(self.spectrum.levels.mean()))
        self._pace += (loud - self._pace) * (1 - np.exp(-dt / 0.5))
        self._time += dt * self._pace
        self._glow += (self.spectrum.levels - self._glow) * (1 - np.exp(-dt / 0.35))
        self._pulse *= np.exp(-dt / 0.25)
        beats = [hit for hit in self._rhythm.update(samples, rate, dt) if hit.kind == "beat"]
        if beats:
            self._pulse = 1.0
        return beats


class Sakura(Scene):
    """A cherry tree in bloom at night. Every beat shakes some petals loose."""

    PETALS = 220
    GATE = (
        ".___________________.",
        "'==================='",
        "    ||`````|`````||  ",
        "  ==++=====+=====++==",
        "    ||           ||  ",
    )

    def __init__(self) -> None:
        super().__init__()
        self._rng = np.random.default_rng(4)
        self._petals = np.full((3, self.PETALS), -9.0)  # row, column, flutter
        self._next = 0

    def _prepare(self, width: int, height: int) -> None:
        if self._size == (width, height):
            return
        self._size = (width, height)
        self._petals[:] = -9
        rng = np.random.default_rng(11)
        x, y = np.arange(width), np.arange(height)[:, None]
        self._ground = np.round(
            height - 1.5 - height * 0.09 * (1 + np.sin(x / max(1, width) * 5.5 + 3.6))
        ).astype(int)
        size = max(1.0, min(height * 0.3, width / 9))
        root = 0.70 * width
        top, middle = 0.36 * height, root - 0.6 * size
        blobs = ((0, 0, 1), (-1.0, 0.25, 0.65), (1.0, 0.2, 0.7), (-0.4, -0.45, 0.65),
                 (0.5, -0.45, 0.7), (-1.65, 0.6, 0.42), (1.6, 0.6, 0.45))  # fmt: skip
        clouds = np.array([
            np.hypot((x - middle) / 2.1 - bx * size, (y - top) * 1.15 - by * size) / (share * size)
            for bx, by, share in blobs
        ])  # fmt: skip
        far, cloud = clouds.min(axis=0), clouds.argmin(axis=0)
        _, deep, share = np.array(blobs)[cloud].transpose(2, 0, 1)
        # Every cloud of blossoms is lit by the moon from above, on the left.
        lower = ((y - top) * 1.15 - deep * size) / (share * size)
        self._shade = 0.34 * np.clip(lower + 0.25 * (x - middle) / (4 * size), -1, 1)
        self._bloom = far + rng.uniform(-0.16, 0.16, far.shape) < 1
        self._grain = rng.random(far.shape)
        # Low sounds light up the lower branches, high ones the top.
        up = np.clip((top + size - y) / (2.1 * size), 0, 0.999)
        self._band = np.broadcast_to((up * self.BANDS).astype(int), far.shape)
        self._twigs = np.argwhere(self._bloom & (y > top - 0.2 * size)).astype(float)
        base = int(self._ground[min(width - 1, int(root))])
        tall = np.arange(int(top), base + 1)
        bend = np.clip((tall - top) / max(1, base - top), 0, 1)
        self._trunk = []
        for row, share in zip(tall, bend):
            center = middle + (root - middle) * share**0.6
            half = size * (0.16 + 0.22 * share**3)
            self._trunk.append((row, round(center - half), max(1, round(2 * half))))
        self._stars = rng.random(far.shape) < 0.012
        self._moon = np.hypot((x - 0.37 * width) / 2.1, y - 0.27 * height) / min(
            max(0.6, height * 0.15), max(0.6, width / 16)
        )

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self._prepare(width, height)
        beats = self._listen(samples, rate, dt)
        for beat in beats:
            count = int((4 + 7 * beat.strength) * min(1, len(self._twigs) / 150)) + 1
            if len(self._twigs):
                spots = self._twigs[self._rng.integers(len(self._twigs), size=count)]
                slots = (self._next + np.arange(count)) % self.PETALS
                self._petals[:, slots] = [*spots.T, self._rng.uniform(0, 6.28, count)]
                self._next += count
        row, column, flutter = self._petals
        landed = row >= self._ground[np.clip(column, 0, width - 1).astype(int)]
        fly = ~landed * dt * self._pace
        row += fly * height * (0.10 + 0.03 * np.sin(flutter))
        column -= fly * width * (0.055 + 0.05 * np.sin(self._time * 1.3 + flutter) ** 2)
        flutter += fly * 3

        frame = blank(width, height)
        frame.chars[self._stars] = ord(".")
        moon = self._moon < 1
        frame.chars[moon] = np.where(self._moon < 0.72, ord(":"), ord("o"))[moon]
        frame.colors[moon] = np.where(self._moon < 0.72, STEPS // 2, HIGHLIGHT)[moon]
        x = np.arange(width)
        put(frame, self._ground, x, np.where(x % 7 == 3, ord(","), ord("_")), 2)
        below = np.arange(height)[:, None] > self._ground
        frame.chars[below] = SPACE
        if height >= 11 and width >= 56:
            stand = int(0.12 * width)
            floor = int(self._ground[stand + 4 : stand + 18].min())
            legs = max(1, min(6, height // 4) - 3)
            lines = (*self.GATE, *self.GATE[-1:] * legs)
            stamp(frame, floor - len(lines) + 1, stand, lines, STEPS - 1)
        for at, left, wide in self._trunk:
            put(frame, np.full(wide, at), left + np.arange(wide),
                np.frombuffer(b"(" + b"|:" * wide, np.uint8)[:wide], 5)  # fmt: skip
            put(frame, at, left + wide - 1, ord(")"), 5)

        level = self._glow[self._band]
        light = 0.42 + 0.42 * level + 0.05 * self._pulse + 0.3 * (self._grain - 0.5) - self._shade
        light = np.clip(light, 0, 0.999)
        marks = np.frombuffer(b".:*o%&@", np.uint8)
        bloom = self._bloom
        frame.chars[bloom] = marks[(light * len(marks)).astype(int)][bloom]
        frame.colors[bloom] = (10 + np.clip(light * 1.1, 0, 1) * (STEPS - 10))[bloom]
        frame.colors[bloom & (light > 0.9)] = HIGHLIGHT
        turn = (flutter * 0.8).astype(int) % 3
        mark = np.where(landed, ord("."), np.frombuffer(b"*',", np.uint8)[turn])
        put(frame, np.minimum(row, height - 1), column, mark, np.where(landed, 11, STEPS - turn))
        return frame


class Lanterns(Scene):
    """Paper lanterns rise over a lake. A new one leaves on every beat."""

    LARGE = (" .---. ", "/`````\\", "|`````|", " \\```/ ", "  '*'  ")
    MIDDLE = (" .-. ", "(```)", " '*' ")
    SMALL = ("(*)",)

    def __init__(self) -> None:
        super().__init__()
        rng = np.random.default_rng(3)
        # Across and up (0..1), size (0..2), and the pitch each one listens to.
        self._sky = [
            [x, y, kind, rng.integers(self.BANDS)]
            for x, y, kind in ((0.12, 0.5, 1), (0.3, 0.85, 0), (0.52, 0.68, 0),
                               (0.7, 0.4, 0), (0.86, 0.75, 1), (0.42, 0.2, 0))
        ]  # fmt: skip
        self._count = 0

    def _prepare(self, width: int, height: int) -> None:
        if self._size == (width, height):
            return
        self._size = (width, height)
        rng = np.random.default_rng(8)
        self._shore = max(1, round(height * 0.74))
        x = np.arange(width)
        away = np.maximum(0, abs(x - 0.58 * width) - 0.035 * width) / max(1, width)
        rise = np.exp(-away * 6.5) - np.exp(-0.58 * 6.5)
        self._slope = self._shore - rise * height * 0.52
        self._stars = rng.random((height, width)) < 0.02
        self._snow = self._shore - height * 0.52 * (0.64 + 0.07 * (np.abs(x % 6 - 3) / 3))

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self._prepare(width, height)
        beats = self._listen(samples, rate, dt)
        levels = self._glow
        for beat in beats:
            self._count += 1
            across = 0.04 + 0.92 * (self._count * 0.618) % 0.92
            kind = (2, 0, 1, 0, 1)[self._count % 5]
            self._sky.append([across, 0.0, kind, (self._count * 7) % self.BANDS])
        for one in self._sky:  # large ones are nearer, so they seem faster
            one[1] += dt * self._pace * (0.075 + 0.03 * one[2])
        self._sky = [one for one in self._sky if one[1] < 1.35][-28:]

        frame = blank(width, height)
        frame.chars[self._stars] = ord(".")
        y, x = np.arange(height)[:, None], np.arange(width)
        top = np.round(self._slope).astype(int)
        frame.chars[(y >= top) & (y < self._shore)] = SPACE
        tilt = np.gradient(self._slope) if width > 1 else np.zeros(width)
        side = np.select([tilt < -0.3, tilt > 0.3], [ord("/"), ord("\\")], ord("_"))
        snow = (y > top) & (y < self._snow) & (y < self._shore)
        frame.chars[snow] = np.where((x + y) % 3, ord(":"), ord("'")).astype(np.uint8)[snow]
        frame.colors[snow] = HIGHLIGHT
        put(frame, top, x, side, np.where(top < self._snow, HIGHLIGHT, 4))

        # The lake: ripples that drift, brighter where the music is.
        lake = np.broadcast_to(y >= self._shore, frame.chars.shape)
        wave = np.sin(x * 0.55 + y * 2.1 + self._time * 1.6) + np.sin(x * 0.23 - y - self._time)
        frame.chars[lake] = np.where(wave > 0.9, ord("~"), np.where(wave > 0.2, ord("-"), SPACE))[lake]
        frame.colors[lake] = np.broadcast_to(2, lake.shape)[lake]
        put(frame, np.full(width, self._shore), x, np.where(x % 9 == 4, ord("."), ord("_")), 4)

        arts = [self.SMALL, self.MIDDLE, self.LARGE]
        if height < 16 or width < 50:
            arts = [self.SMALL, self.SMALL, self.MIDDLE]
        shine: list[tuple[int, int, str, int]] = []
        for across, up, kind, band in sorted(self._sky, key=lambda one: one[2]):
            lines, level = arts[kind], float(levels[band])
            flare = self._pulse * max(0.0, 1 - 5 * up)  # only those that just left
            sway = np.sin(self._time * 0.9 + across * 40) * (0.6 + 0.5 * kind)
            left = round(across * (width - 1) + sway - len(lines[0]) / 2)
            row = round(self._shore - 1 - up * self._shore) - len(lines) + 1
            warm = 9 + round(6 * min(1.0, 0.25 + 0.6 * level + 0.5 * flare))
            glow = "%" if level + flare > 0.75 else ":" if level > 0.25 else "."
            shown = tuple(line.replace("`", glow) for line in lines[: self._shore - row])
            stamp(frame, row, left, shown, warm)
            flame = lines[-1].index("*")
            if row + len(lines) <= self._shore:
                put(frame, row + len(lines) - 1, left + flame, ord("*"), HIGHLIGHT)
            # Its light on the water, longer the lower it hangs.
            for step in range(round((height - self._shore - 1) * (1 - 1.3 * up) * (kind + 1) / 3)):
                half = kind if step % 2 else max(0, kind - 1)
                for beside in range(-half, half + 1):
                    shine.append((self._shore + 1 + step, left + flame + beside, "=~"[step % 2], warm - 2))
        if shine:
            row, column, mark, color = zip(*shine)
            put(frame, row, column, [ord(m) for m in mark], color)
        return frame


class Lofi(Scene):
    """A girl by the window at night, nodding along, and a cat that does not care."""

    GIRL = (
        "         .-=========-.         ",
        "       .'/`,-~~~~~-.`\\'.       ",
        "      //`/`````|````\\`\\\\      ",
        "     ||`/`/`/``|`\\``\\`\\`||     ",
        "    [##]|/``\\__|__/``\\|[##]    ",
        "    [##]|`EEEE```EEEE`|[##]    ",
        "    [##]|`EEEE```EEEE`|[##]    ",
        "     ||`\\`'''``.``'''`/`||     ",
        "     ||``'.````MM```.'``||     ",
        "     ||`|``'-.___.-'``|`||     ",
        "     |/`|```.-|`|-.```|`\\|     ",
        "     /``/.-'`\\\\`//`'-.\\``\\     ",
        "    (`.'``````\\V/``````'.`)    ",
        "     /`````````|`````````\\     ",
    )
    OPEN, SHUT = (("/@@\\", "\\@'/"), ("````", "\\__/"))
    FACE = (" .-~~~-. ", "[|/`|`\\|]", "[|EE`EE|]", " \\``u``/ ", "  '---'  ")
    CAT = ("  /\\_/\\       ", " (`-.-`)____  ", "  \\`'`/`````) ", "  (_(__)___.' ")
    MOON = ("  _..", ".' .'", "|  | ", "'. '.", "  '``")
    CUP = ("._____.", "|`````|)", "'-----'")

    def _prepare(self, width: int, height: int) -> None:
        if self._size == (width, height):
            return
        self._size = (width, height)
        rng = np.random.default_rng(21)
        self._stars = rng.random((height, width)) < 0.03
        ends = np.cumsum(rng.choice([4, 5, 6, 7], width // 4 + 1))
        x = np.arange(width)
        self._house = np.searchsorted(ends, x, side="right")
        self._share = rng.uniform(0.45, 1, self._house[-1] + 1)[self._house]
        self._pitch = rng.integers(0, self.BANDS, self._house[-1] + 1)[self._house]
        self._wall = np.diff(self._house, append=-1) != 0
        self._curtain = rng.random((height, width))
        self._tall = np.zeros(self.BANDS)

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        self._prepare(width, height)
        self._listen(samples, rate, dt)
        levels = self.spectrum.levels
        self._tall += (levels - self._tall) * (1 - np.exp(-dt / 0.12))
        y, x = np.arange(height)[:, None], np.arange(width)
        big = height >= 17 and width >= 60
        desk = height - (3 if big else 1)
        sill = max(1, desk - (2 if big else 0))

        frame = blank(width, height)
        frame.chars[self._stars] = ord(".")
        if big:
            stamp(frame, 2, int(0.82 * width), self.MOON, HIGHLIGHT)
        # The city outside. Every building is a pitch.
        level = self._tall[self._pitch]
        roof = sill - np.round((0.12 + 0.62 * level) * self._share * sill).astype(int)
        inside = (y > roof) & (y < sill)
        frame.chars[inside] = SPACE
        window = inside & ((x + y * 3) % 2 == 0) & ~self._wall
        lit = window & (self._curtain < 0.12 + 0.55 * level)
        frame.chars[lit] = ord(".")
        frame.colors[lit] = np.broadcast_to(STEPS // 2 + 1, lit.shape)[lit]
        edge = inside & self._wall
        frame.chars[edge] = ord("|")
        frame.colors[edge] = np.broadcast_to((2 + level * 7).astype(np.uint8), edge.shape)[edge]
        put(frame, roof, x, np.where(self._wall, SPACE, ord("_")), (2 + level * 7).astype(int))
        if big:  # the window frame, and the desk
            frame.chars[0], frame.colors[0] = ord("="), DIM_COLOR
            for post in (1, width // 4, width - 1 - width // 4, width - 2):
                frame.chars[1:sill, post], frame.colors[1:sill, post] = ord("|"), DIM_COLOR
            frame.chars[sill], frame.colors[sill] = ord("="), DIM_COLOR
            frame.chars[sill + 1 :] = SPACE
        frame.chars[desk:] = SPACE
        frame.chars[desk], frame.colors[desk] = ord("_"), 6

        # She nods with the beat: lowest right on it.
        phase = self._rhythm.phase
        if phase is None or self._pace < 0.05:
            nod = int(self._pulse > 0.45)
        else:
            nod = int(phase < 0.3 or phase > 0.88)
        art = self.GIRL if big else self.FACE
        left = (width - len(art[0])) // 2
        top = desk - len(art) + (1 if big else 0)
        self._girl(frame, art, top, left, nod, big)
        if big:
            self._table(frame, desk, left, width)
        return frame

    def _girl(self, frame, art, top: int, left: int, nod: int, big: bool) -> None:
        awake = self._time % 9 > 5.2 and self._time % 1.9 > 0.12  # mostly she just listens
        eyes = self.OPEN if awake else self.SHUT
        seen = 0
        for number, line in enumerate(art):
            if big and "EEEE" in line:
                line, seen = line.replace("EEEE", eyes[seen]), seen + 1
            line = line.replace("EE", "@@" if awake else "--").replace("MM", "__" if nod else "u`")
            body = big and number >= len(art) - 4
            row = top + number + (0 if body else nod)
            color = 13 if not body else 3
            stamp(frame, row, left, (line,), color)
            if not body:  # skin and headphones stand out from the hair
                for part in ("[##]", "[|", "|]", *eyes, "@@", "=========", "'''"):
                    at = line.find(part)
                    while part.strip("`") and at >= 0:
                        paint = HIGHLIGHT if "@" in part or "_" in part else STEPS if part == "'''" else 5
                        stamp(frame, row, left + at, (part,), paint)
                        at = line.find(part, at + 1)

    def _table(self, frame, desk: int, left: int, width: int) -> None:
        cat = left + 33
        stamp(frame, desk - 3, cat, self.CAT, 9)
        tail = "~" if self._pulse > 0.4 else "_"
        stamp(frame, desk, cat + 13, (tail + "~" + ("'" if tail == "~" else ","),), 9)
        cup = left - 12
        stamp(frame, desk - 2, cup, self.CUP, 6)
        for step in range(3):  # steam
            sway = np.sin(self._time * 1.7 - step * 1.1)
            put(frame, desk - 3 - step, cup + 3 + sway * (0.5 + 0.4 * step),
                ord("(") if sway < 0 else ord(")"), DIM_COLOR)  # fmt: skip


class Visualizer:
    """All pictures. `live` is for sound that is heard the moment it arrives.

    The player knows a little of what comes next; there the sound is centred on
    what is heard. Live there is no such thing, so beats are shown ahead of time.
    """

    LEAD = 6  # steps: what it takes to notice a beat and to draw it

    def __init__(self, live: bool = False) -> None:
        self.mode = MODES[0]
        self.fine = False  # made of dots, where that is possible
        kinds = (
            Bars, Waveform, Mirror, Stars, Donut, Horizon, Galaxy, Helix, Fireworks,
            Train, City, Vinyl, Jellyfish, Sakura, Lanterns, Lofi,
        )
        self._modes = {mode: kind() for mode, kind in zip(MODES, kinds, strict=True)}
        for picture in self._modes.values() if live else ():
            if spectrum := getattr(picture, "spectrum", None):
                spectrum.live = True
            if rhythm := getattr(picture, "_rhythm", None):
                rhythm.lead = self.LEAD

    def draw(self, samples, rate: int, width: int, height: int, dt: float) -> Frame:
        picture = self._modes[self.mode]
        if self.mode not in FINE_MODES:
            return picture.draw(samples, rate, width, height, dt)
        picture.fine = self.fine
        if not self.fine:
            return picture.draw(samples, rate, width, height, dt)
        frame = picture.draw(samples, rate, 2 * width, 4 * height, dt)
        return dots(frame, FINE_MODES[self.mode])
