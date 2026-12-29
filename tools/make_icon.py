"""Draws the app icon: spectrum bars in the player's colours.

Usage: python tools/make_icon.py asciiamp.ico
"""

from __future__ import annotations

import struct
import sys
import zlib
from pathlib import Path

import numpy as np

SIZES = (16, 24, 32, 48, 64, 128, 256)
BARS = (0.45, 0.8, 0.6, 1.0, 0.7)
STOPS = np.array([(90, 247, 142), (243, 233, 105), (255, 95, 95)], float)


def draw(size: int) -> np.ndarray:
    """RGBA pixels, drawn four times larger and averaged for smooth edges."""
    big = size * 4
    y, x = np.mgrid[0:big, 0:big] + 0.5
    image = np.zeros((big, big, 4))
    # Rounded dark square.
    radius = big * 0.2
    dx = np.maximum(np.maximum(radius - x, x - (big - radius)), 0)
    dy = np.maximum(np.maximum(radius - y, y - (big - radius)), 0)
    image[np.hypot(dx, dy) <= radius] = (16, 26, 20, 255)
    # Bars made of blocks, like the rows of a terminal.
    left, floor, full = big * 0.16, big * 0.82, big * 0.64
    slot = (big - 2 * left) / len(BARS)
    blocks = 5 if size <= 32 else 8
    for number, level in enumerate(BARS):
        start = left + number * slot + slot * 0.12
        inside = (x >= start) & (x < start + slot * 0.76)
        for block in range(round(level * blocks)):
            bottom = floor - block * full / blocks
            gap = 0 if size <= 24 else full / blocks * 0.22
            rows = (y < bottom) & (y >= bottom - full / blocks + gap)
            where = 2 * block / (blocks - 1)
            color = [np.interp(where, (0, 1, 2), STOPS[:, c]) for c in range(3)]
            image[inside & rows] = (*color, 255)
    small = image.reshape(size, 4, size, 4, 4)
    alpha = small[..., 3:].sum(axis=(1, 3))
    rgb = (small[..., :3] * small[..., 3:]).sum(axis=(1, 3)) / np.maximum(alpha, 1)
    return np.concatenate([rgb, alpha / 16], axis=2).round().astype(np.uint8)


def png(pixels: np.ndarray) -> bytes:
    size = len(pixels)

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    rows = b"".join(b"\0" + row.tobytes() for row in pixels)
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(rows, 9))
        + chunk(b"IEND", b"")
    )


def ico() -> bytes:
    images = [png(draw(size)) for size in SIZES]
    out = struct.pack("<HHH", 0, 1, len(SIZES))
    offset = 6 + 16 * len(SIZES)
    for size, data in zip(SIZES, images):
        out += struct.pack(
            "<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset
        )
        offset += len(data)
    return out + b"".join(images)


if __name__ == "__main__":
    Path(sys.argv[1]).write_bytes(ico())
