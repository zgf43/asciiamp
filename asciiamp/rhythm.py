"""Hears the rhythm: drum hits as they happen, and the beat they add up to.

Works on the sound that is audible right now, so it cannot look ahead. It learns
the tempo from the last seconds and from then on knows when a beat is due.
"""

from __future__ import annotations

from typing import NamedTuple

import numpy as np

STEP = 0.01  # seconds between two looks at the sound
MEMORY = 800  # steps that the tempo is taken from
SLOWEST, FASTEST = 0.90, 0.32  # seconds per beat: 67 to 188 beats per minute
BANDS = {"low": (30, 160), "mid": (160, 3000), "high": (5000, 15000)}  # Hz


class Hit(NamedTuple):
    kind: str  # "beat", or a hit between the beats: "low", "mid" or "high"
    strength: float  # 0..1


class Rhythm:
    def __init__(self) -> None:
        self.lead = 0  # show a beat this many steps before it is due
        self._left = 0.0  # time that is not a whole step yet
        self._now = 0  # in steps
        self._loudest = 1e-3
        self._before: np.ndarray | None = None  # the last two spectra
        self._rate = 0
        self._rises = np.zeros((len(BANDS), MEMORY))  # newest last
        self._starts = np.zeros(MEMORY)  # strength of drums, only where they begin
        self._last = dict.fromkeys(BANDS, -1000)  # when each band was last hit
        self._last_beat = -1000
        self.period = 0.0  # steps per beat, 0 while unknown
        self.trust = 0.0  # 0..1: how regular the music is
        self._next = 0.0  # when the next beat is due

    def _prepare(self, rate: int) -> None:
        self._rate, self._before = rate, None
        self._size = 1 << round(np.log2(rate * 0.023))
        self._hop = rate * STEP
        self._window = np.hanning(self._size)
        freqs = np.fft.rfftfreq(self._size, 1 / rate)
        self._bins = [
            slice(max(1, np.searchsorted(freqs, low)), np.searchsorted(freqs, high) + 1)
            for low, high in BANDS.values()
        ]

    def update(self, samples: np.ndarray, rate: int, dt: float) -> list[Hit]:
        """What happened in the last `dt` seconds. `samples` end at this moment."""
        if rate != self._rate:
            self._prepare(rate)
        self._left += dt / STEP
        steps = int(self._left)
        self._left -= steps
        steps = min(steps, int((len(samples) - self._size) / self._hop) + 1)
        if steps < 1:
            return []
        ends = len(samples) - np.round((np.arange(steps)[::-1] + self._left) * self._hop)
        starts = np.maximum(0, ends.astype(int) - self._size)
        pieces = samples[starts[:, None] + np.arange(self._size)]
        spectra = np.abs(np.fft.rfft(pieces * self._window)) / self._window.sum() * 2
        hits: list[Hit] = []
        for spectrum, piece in zip(spectra, pieces):
            hits += self._step(spectrum, bool(np.abs(piece).max() > 1e-3))
        return hits

    def _step(self, spectrum: np.ndarray, audible: bool) -> list[Hit]:
        self._now += 1
        self._loudest = max(1e-3, float(spectrum.max()), self._loudest * 0.998)
        level = np.log1p(60 * spectrum / self._loudest)
        if self._before is None:
            self._before = np.stack([level, level])
        # How much louder every pitch is than two steps ago. Only rises count:
        # a drum starts suddenly, and how it fades says nothing.
        rise = np.maximum(0, level - self._before[0])
        self._before = np.stack([self._before[1], level])
        self._rises[:, :-1] = self._rises[:, 1:].copy()
        self._starts[:-1] = self._starts[1:].copy()
        self._starts[-1] = 0
        # Recordings with a low sample rate have no high sounds at all.
        self._rises[:, -1] = [rise[part].mean() if rise[part].size else 0 for part in self._bins]
        if self._now % 20 == 0:
            self._find_tempo()
        if not audible:
            self._skip_beats()
            return []
        return self._hits()

    @property
    def phase(self) -> float | None:
        """How far it is from one beat (0) to the next (1). None without a steady beat."""
        if self.trust <= 0.3 or not self.period:
            return None
        return 1 - (self._next - self._now - self.lead) / self.period % 1

    # --------------------------------------------------------------- tempo

    def _find_tempo(self) -> None:
        spread = self._rises.std(axis=1, keepdims=True) + 0.02
        pulse = (np.array([[1.0], [0.8], [0.4]]) * self._rises / spread).sum(axis=0)
        pulse = np.convolve(pulse, (0.25, 0.5, 0.25), mode="same")
        pulse = np.maximum(0, pulse - np.convolve(pulse, np.ones(40) / 40, mode="same"))
        # What was heard last counts most, so a new song is picked up quickly.
        recent = np.linspace(0.5, 1, MEMORY)
        pulse *= recent
        # A drum rings on, so its beginning is needed as well to place the beat.
        begin = np.convolve(self._starts * recent, (0.4, 0.8, 1, 0.8, 0.4), mode="same")
        self._pulse = begin + 2 * pulse / (pulse.max() + 1e-9)
        first, last = int(FASTEST / STEP), int(SLOWEST / STEP)
        flat = pulse - pulse.mean()
        spectrum = np.fft.rfft(flat, 2 * MEMORY)
        same = np.fft.irfft(np.abs(spectrum) ** 2)[: 4 * last + 3]
        if same[0] <= 1e-9:
            self.trust, self.period = 0.0, 0.0
            return
        same = same / same[0] * MEMORY / (MEMORY - np.arange(len(same)))
        lags = np.arange(first, last + 1)
        # A beat also repeats after two and four beats, a random match does not.
        double = np.maximum.reduce([same[2 * lags + d] for d in (-1, 0, 1)])
        fourth = np.maximum.reduce([same[4 * lags + d] for d in (-2, -1, 0, 1, 2)])
        score = (same[lags] + double + fourth) / 3
        score *= np.exp(-0.5 * (np.log2(lags * STEP / 0.5) / 0.9) ** 2)
        if self.period:  # stay with the tempo unless another is clearly better
            score *= 1 + 0.2 * (np.abs(lags - self.period) < 2)
        best = int(lags[score.argmax()])
        self.trust = float(np.clip(score.max() * 1.6, 0, 1))
        # The fourth repeat gives the length of one beat four times as exactly.
        near = np.arange(4 * best - 3, 4 * best + 4)
        near = near[near < len(same)]
        self.period = float(near[same[near].argmax()]) / 4
        self._find_beat()

    def _find_beat(self) -> None:
        """Where in time the beats are, from what is known about their distance."""
        count = int(min(12, MEMORY // self.period - 1))
        shifts = np.arange(0, self.period, 0.5)
        back = shifts[:, None] + np.arange(count) * self.period
        at = MEMORY - 1 - back
        score = np.interp(at, np.arange(MEMORY), self._pulse) @ (0.9 ** np.arange(count))
        due = self._now - shifts[score.argmax()] + self.period
        if due < self._next - self.period / 2 and due <= self._now:
            due += self.period
        self._next = due
        if self._next - self._last_beat < 0.5 * self.period:
            self._next += self.period  # that one has already been shown

    def _skip_beats(self) -> None:
        while self.period and self._next <= self._now:
            self._next += self.period

    # ---------------------------------------------------------------- hits

    def _hits(self) -> list[Hit]:
        steady = self.trust > 0.3 and self.period > 0
        now, recent = self._now, self._rises[:, -150:]
        usual, spread = recent.mean(axis=1), recent.std(axis=1)
        struck: dict[str, float] = {}
        for band, kind in enumerate(BANDS):
            rise = self._rises[band, -1]
            limit = max(0.10, usual[band] + 2.0 * spread[band])
            if rise > limit and now - self._last[kind] > (10 if kind == "high" else 16):
                struck[kind] = float(np.clip(0.35 + 0.35 * (rise / limit - 1), 0, 1))
                self._last[kind] = now
        drum = max(struck.get("low", 0), struck.get("mid", 0))
        self._starts[-1] = struck.get("low", 0) + 0.8 * struck.get("mid", 0)

        if steady:
            away = self._next - now - self.lead  # steps until the beat is shown
            early = 0.15 * self.period
            if away <= 0 or (drum and away <= early):
                self._last_beat = now
                self._next += self.period
                self._skip_beats()
                return [Hit("beat", max(0.55, 0.4 + 0.6 * drum))]
            if now - self._last_beat < 0.2 * self.period + self.lead:
                return []  # the drum of the beat that was just shown
        elif drum:
            self._last_beat = now
            return [Hit("beat", max(0.45, drum))]
        return [Hit(kind, strength) for kind, strength in struck.items()]
