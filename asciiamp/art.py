"""Small helpers for drawing with plain ASCII characters."""

from __future__ import annotations

from rich.cells import cell_len, set_cell_size

BANNER = r"""
   _   ___  ___ ___ ___   _   __  __ ___
  /_\ / __|/ __|_ _|_ _| /_\ |  \/  | _ \
 / _ \\__ \ (__ | | | | / _ \| |\/| |  _/
/_/ \_\___/\___|___|___/_/ \_\_|  |_|_|
""".strip("\n")

BANNER_WIDTH = max(len(line) for line in BANNER.splitlines())


def clock(seconds: float) -> str:
    minutes, secs = divmod(int(max(0, seconds)), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{secs:02}" if hours else f"{minutes:02}:{secs:02}"


def fit(text: str, width: int) -> str:
    """Pad or shorten to exactly `width` cells (some characters are two wide)."""
    if width <= 0:
        return ""
    if cell_len(text) > width > 6:
        text = set_cell_size(text, width - 3).rstrip() + "..."
    return set_cell_size(text, width)


def bar_head(fraction: float, width: int) -> int:
    """Which column of a `width`-wide progress bar the marker is in."""
    return min(max(1, width) - 1, int(min(1.0, max(0.0, fraction)) * width))
