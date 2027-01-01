"""How the player looks: themes, own colors and layout choices.

Own colors belong to the theme they were made in. Trying another theme and
coming back therefore never loses them.
"""

from __future__ import annotations

import re
from functools import lru_cache

from textual.color import Color, ColorParseError

from .visualizer import MODES

# What every color is for, with its name in the customize window.
COLORS = {
    "background": "background",
    "text": "text",
    "dim": "quiet text",
    "main": "main color",
    "accent": "accent",
    "selected": "selected song",
    "warning": "warnings",
    "low": "visual bottom",
    "middle": "visual middle",
    "high": "visual top",
    "peak": "visual peaks",
}


def _theme(colors: str) -> dict[str, str]:
    return {name: "#" + color for name, color in zip(COLORS, colors.split(), strict=True)}


# In the order of COLORS.
THEMES = {
    "green": _theme("0b0f0c d5e5d9 7c8c80 5af78e f3c969 21452f ff6b6b 5af78e f3e969 ff5f5f f4fff7"),
    "ocean": _theme("08111c d3e4f5 7189a3 4cc2ff 7df0d0 17406b ff7a85 2f7bff 3fd0ff 9dffe6 f2fbff"),
    "purple": _theme("120c1c e6dcf7 8f80a8 b98cff ff9de2 432a70 ff6b81 7a5cff c77dff ff8fd8 fff2ff"),
    "candy": _theme("1c0d16 fbe0ee a9839a ff7ac0 7de8ff 662347 ff6464 ff5fae ffa3d7 8ff0ff ffffff"),
    "sunset": _theme("1a0e10 f8e3d6 a5857d ff8a5c ffd166 5e2a2c ff5d6c c94b8c ff7a59 ffd76a fff6e0"),
    "amber": _theme("120c02 ffcf7a a67d35 ffb000 ffe0a0 533a08 ff7650 b87400 ffb000 ffe08a fff4d6"),
    "fire": _theme("140807 f7ddd0 a17a6d ff5a36 ffc23d 5c1e14 ff8080 c81e1e ff7a1a ffe14d fffbe0"),
    "neon": _theme("07060f e4e6ff 8080ad 00f0ff ff4fd8 33206e ff5470 00f0ff 9a5cff ff2fc4 f7ff5c"),
    "mono": _theme("0d0d0d dedede 858585 f2f2f2 ffffff 3d3d3d ff8585 7a7a7a b5b5b5 ededed ffffff"),
    "paper": _theme("f6f1e4 2f2b25 7a7264 2f6b4f a34a12 dccfae b3261e 2f7d5b b07a10 b8321f 2f2b25"),
}

# The colors that Left and Right go through; any other can be typed.
BRIGHT = [
    "#ff5f5f", "#ff8a5c", "#ffa62b", "#ffd166", "#f3e969", "#b8f05a", "#5af78e",
    "#2fd6a3", "#3fd0ff", "#4c9bff", "#7a7cff", "#b98cff", "#e07bff", "#ff7ac0",
    "#ffffff", "#d0d0d0", "#8a8a8a", "#2b2b2b",
]
DEEP = [
    "#000000", "#0d0d0d", "#1e1e1e", "#3d3d3d", "#0b1f14", "#21452f", "#08111c",
    "#17406b", "#120c1c", "#432a70", "#1c0d16", "#662347", "#1a0e10", "#5e2a2c",
    "#120c02", "#533a08", "#f6f1e4", "#dccfae", "#ffffff", "#d6e4f5",
]

# The other choices; the first one is the default. The key is also what the
# customize window calls it.
OPTIONS = {
    "visualizer": [*MODES, "off"],
    "visual size": ["medium", "large", "small"],
    "characters": ["ascii", "unicode"],
    "detail": ["classic", "high"],
    "bar style": ["#", "=", "|", "*", "+", "o", ":", "blocks"],
    "frames": ["ascii", "round", "solid", "heavy", "double", "dashed", "blank"],
    "banner": ["on", "off"],
}

ROWS = ["theme", *COLORS, *OPTIONS]  # everything that can be customized

# What the player is drawn with. All of these are one column wide.
SYMBOLS = {
    "ascii": {
        "playing": "|>", "paused": "||", "stopped": "[]", "left": "[", "right": "]",
        "head": ">", "rest": "-", "row": ">", "broken": "x", "track": ":",
        "seek": "<-/->", "less": "<", "more": ">",
    },
    "unicode": {
        "playing": "\u25ba ", "paused": "\u258c\u258c", "stopped": "\u25a0 ", "left": " ", "right": " ",
        "head": "\u25cf", "rest": "\u2500", "row": "\u25ba", "broken": "\u00d7", "track": "\u2502",
        "seek": "\u2190/\u2192", "less": "\u25c4", "more": "\u25ba",
    },
}  # fmt: skip

# The unfinished top of a bar, for the style made of solid blocks.
_BLOCKS = str.maketrans("#.:-=+*", "\u2588\u2581\u2582\u2583\u2584\u2585\u2586")

# Connected lines, for the pictures drawn with characters.
_LINES = str.maketrans("|-=_/\\.*", "\u2502\u2500\u2550\u2581\u2571\u2572\u00b7\u2022")
# What else every picture is made of. Dots and a few symbols it brings itself.
_SYMBOLS = {
    "train": str.maketrans("+#^>", "\u256a\u25a0\u25b2\u25ba"),
    "city": str.maketrans("#o<>", "\u25a0\u25cf\u25c4\u25ba"),
    "sakura": str.maketrans("+", "\u256a"),
    "lanterns": str.maketrans(":%~", "\u2821\u2895\u2248"),
    "lofi": str.maketrans("#@", "\u28b7\u25cf"),
    "cats": str.maketrans(":%#ow*<>", "\u2821\u2895\u28b7\u25cf\u03c9\u25cf\u25c4\u25ba"),
}
# Corners, where a dot or a quote touches a line. A cat's whiskers are three lines.
_ROUND = {
    r"(?<!-)\.(?=-)": "\u256d", r"(?<=-)\.(?!-)": "\u256e",
    r"'(?=-)": "\u2570", r"(?<=-)'": "\u256f",
}  # fmt: skip
_CORNERS = {
    "lanterns": _ROUND,
    "lofi": _ROUND,
    "cats": _ROUND | {r"(?<=\()=(?!=)|(?<!=)=(?=\))": "\u2261"},
}


@lru_cache(maxsize=4096)  # the same few pieces come again and again
def _drawn(text: str, mode: str) -> str:
    for shape, symbol in _CORNERS.get(mode, {}).items():
        text = re.sub(shape, symbol, text)
    return text.translate(_LINES | _SYMBOLS[mode])


def parse_color(text: str) -> str | None:
    """A typed color, such as "orange", "light blue" or "ff8800", as #rrggbb."""
    text = text.strip().lower().replace(" ", "")
    if re.fullmatch(r"[0-9a-f]{3}|[0-9a-f]{6}", text):
        text = "#" + text
    if not re.fullmatch(r"#[0-9a-f]{3}|#[0-9a-f]{6}|[a-z]+", text):
        return None
    try:
        color = Color.parse(text)
    except ColorParseError:
        return None
    # "auto" and "transparent" are valid for Textual, but are not colors.
    return color.hex6.lower() if color.a == 1 and color.ansi is None else None


def contrast(a: str, b: str) -> float:
    """From 1 (the same) to 21 (black on white), as defined for web pages."""

    def light(color: str) -> float:
        parts = [part / 255 for part in bytes.fromhex(color[1:])]
        r, g, b = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    dark, bright = sorted((light(a), light(b)))
    return (bright + 0.05) / (dark + 0.05)


def readable(color: str, background: str) -> str:
    """The color itself, or black or white where it could not be read."""
    if contrast(color, background) >= 2:
        return color
    return max("#000000", "#ffffff", key=lambda c: contrast(c, background))


class Look:
    def __init__(self) -> None:
        self.theme = next(iter(THEMES))
        self.changes: dict[str, dict[str, str]] = {}  # own colors, for each theme
        self.options = {name: choices[0] for name, choices in OPTIONS.items()}

    @classmethod
    def load(cls, saved) -> Look:
        """From what `dump` gave. Whatever makes no sense is left at its default."""
        look = cls()
        if not isinstance(saved, dict):
            return look
        if saved.get("theme") in list(THEMES):
            look.theme = saved["theme"]
        for name, choices in OPTIONS.items():
            if saved.get(name) in choices:
                look.options[name] = saved[name]
        changes = saved.get("colors")
        for theme, colors in changes.items() if isinstance(changes, dict) else ():
            if theme in THEMES and isinstance(colors, dict):
                look.changes[theme] = {
                    name: color
                    for name, color in colors.items()
                    if name in COLORS
                    and isinstance(color, str)
                    and re.fullmatch(r"#[0-9a-f]{6}", color)
                }
        return look

    def dump(self) -> dict:
        colors = {theme: own for theme, own in self.changes.items() if own}
        return {"theme": self.theme, **self.options, "colors": colors}

    def __getitem__(self, name: str) -> str:
        """The value of any row, for example look["text"] or look["frames"]."""
        if name == "theme":
            return self.theme
        if name in OPTIONS:
            return self.options[name]
        return self.changes.get(self.theme, {}).get(name) or THEMES[self.theme][name]

    def set_color(self, name: str, color: str) -> None:
        own = self.changes.setdefault(self.theme, {})
        if color == THEMES[self.theme][name]:
            own.pop(name, None)
        else:
            own[name] = color

    def changed(self, name: str) -> bool:
        """Whether `reset` would do something."""
        own = self.changes.get(self.theme, {})
        if name == "theme":
            return bool(own)
        if name in OPTIONS:
            return self.options[name] != OPTIONS[name][0]
        return name in own

    def _choose(self, name: str, value: str) -> None:
        """Set an option, and those that would contradict it."""
        options = self.options
        options[name] = value
        if (name, value) == ("detail", "high") and options["characters"] == "ascii":
            self._choose("characters", "unicode")
        elif (name, value) == ("characters", "unicode"):
            if options["bar style"] == "#":
                options["bar style"] = "blocks"
            if options["frames"] == "ascii":
                options["frames"] = "round"
        elif name == "characters":
            options["detail"] = "classic"
            if options["bar style"] == "blocks":
                options["bar style"] = "#"
            if options["frames"] != "blank":
                options["frames"] = "ascii"

    def reset(self, name: str) -> None:
        """Back to the original. For the theme: all of its colors."""
        if name == "theme":
            self.changes.pop(self.theme, None)
        elif name in OPTIONS:
            self._choose(name, OPTIONS[name][0])
        else:
            self.set_color(name, THEMES[self.theme][name])

    def step(self, name: str, by: int) -> None:
        """The next or previous choice."""
        if name == "theme":
            choices = list(THEMES)
        elif name in OPTIONS:
            choices = OPTIONS[name]
        else:
            swatches = DEEP if name in ("background", "selected") else BRIGHT
            choices = list(dict.fromkeys([THEMES[self.theme][name], *swatches]))
        now = self[name]
        at = choices.index(now) if now in choices else 0
        new = choices[(at + by) % len(choices)]
        if name == "theme":
            self.theme = new
        elif name in OPTIONS:
            self._choose(name, new)
        else:
            self.set_color(name, new)

    # ------------------------------------------------------------- drawing

    @property
    def fill(self) -> str:
        """The character that full bars are made of."""
        style = self.options["bar style"]
        return "\u2588" if style == "blocks" else style

    @property
    def line(self) -> str:
        """The same for the thin bars: how far the song is, and the volume."""
        thin = self.unicode and self.options["bar style"] == "blocks"
        return "\u2501" if thin else self.fill

    @property
    def unicode(self) -> bool:
        return self.options["characters"] == "unicode"

    @property
    def fine(self) -> bool:
        """Whether colors fade, and the sky in pictures glows."""
        return self.unicode and self.options["detail"] == "high"

    def symbol(self, name: str) -> str:
        return SYMBOLS[self.options["characters"]][name]

    def draw_bar(self, text: str) -> str:
        """A piece of a visualizer bar, in the chosen style."""
        if self.options["bar style"] == "blocks":
            return text.translate(_BLOCKS)
        return text.replace("#", self.fill)

    def draw_lines(self, text: str, mode: str) -> str:
        """A piece of a picture that is drawn with characters."""
        return _drawn(text, mode) if self.unicode else text

    def css_variables(self) -> dict[str, str]:
        text, background = self["text"], self["background"]
        return {
            **{f"amp-{name}": self[name] for name in COLORS},
            "amp-frame": self.options["frames"],
            "input-cursor-background": text,
            "input-cursor-foreground": background,
            "input-selection-background": self["selected"],
            "input-selection-foreground": text,
            "scrollbar": self["dim"],
            "scrollbar-hover": self["dim"],
            "scrollbar-active": self["main"],
            "scrollbar-background": background,
            "scrollbar-background-hover": background,
            "scrollbar-background-active": background,
        }
