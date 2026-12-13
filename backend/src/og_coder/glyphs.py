"""Single-stroke text for the pen: the Hershey fonts shipped with vpype.

A glyph is drawn in one pass of the pen, unlike an outline font. The fonts hold the 95
printable ASCII characters: accented letters are drawn without their accent, other
characters as a space. Sizes are the height of the font's tallest glyph, in mm; y = 0 is
the middle of the line, y down.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache

import numpy as np
from vpype.text import _Font

from .model import Line

# (vpype name, label in the interface)
FONTS: tuple[tuple[str, str], ...] = (
    ("futural", "Bâton"),
    ("futuram", "Bâton double"),
    ("rowmans", "Romain"),
    ("rowmand", "Romain double"),
    ("rowmant", "Romain triple"),
    ("timesr", "Times"),
    ("timesi", "Times italique"),
    ("timesrb", "Times gras"),
    ("scripts", "Script"),
    ("scriptc", "Script double"),
    ("cursive", "Cursive"),
    ("gothiceng", "Gothique anglaise"),
    ("gothicger", "Gothique allemande"),
    ("gothicita", "Gothique italienne"),
    ("greek", "Grec"),
    ("symbolic", "Symboles"),
    ("markers", "Marqueurs"),
    ("astrology", "Astrologie"),
    ("music", "Musique"),
    ("mathupp", "Maths"),
)
FONT_LABELS = [label for _, label in FONTS]


def font_name(index: int) -> str:
    """The vpype font of choice `index` (1-based, as a param with choices gives it)."""
    return FONTS[(int(index) - 1) % len(FONTS)][0]


def fold(text: str) -> str:
    """The text in the characters the fonts hold: accents dropped, ligatures split."""
    out = []
    for ch in unicodedata.normalize("NFKD", text):
        if ch in "\n\t":
            out.append(" " if ch == "\t" else ch)
        elif " " <= ch <= "~":
            out.append(ch)
        elif unicodedata.category(ch) == "Mn":
            continue  # a combining accent
        else:
            out.append({"œ": "oe", "Œ": "OE", "æ": "ae", "Æ": "AE", "\u2019": "'"}.get(ch, " "))
    return "".join(out)


@lru_cache(maxsize=4096)
def glyph(font: str, ch: str) -> tuple[tuple[Line, ...], float]:
    """The strokes of one character at size 1, starting at x = 0, and its advance."""
    f = _Font.get(font)
    index = ord(ch) - 32 if len(ch) == 1 else 0
    if not 0 <= index < len(f.glyphs):
        index = 0
    g = f.glyphs[index]
    scale = 1.0 / f.max_height
    lines = tuple((np.asarray(ln, dtype=np.complex128) - g.lt) * scale for ln in g.lines)
    return lines, (g.rt - g.lt) * scale


def text_width(text: str, font: str, size: float, spacing: float = 0.0) -> float:
    return sum(glyph(font, ch)[1] * size + spacing for ch in fold(text)) - spacing


def text_line(text: str, font: str, size: float, spacing: float = 0.0) -> tuple[list[Line], float]:
    """One line of text from x = 0, and its width; `spacing` is added after each letter, mm."""
    out: list[Line] = []
    x = 0.0
    for ch in fold(text):
        strokes, advance = glyph(font, ch)
        out += [s * size + x for s in strokes]
        x += advance * size + spacing
    return out, max(0.0, x - spacing)


def wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """The text cut into lines no wider than `width` mm, at spaces; newlines kept."""
    if width <= 0:
        return fold(text).split("\n")
    lines: list[str] = []
    for paragraph in fold(text).split("\n"):
        current = ""
        for word in paragraph.split(" "):
            candidate = f"{current} {word}" if current else word
            if current and text_width(candidate, font, size) > width:
                lines.append(current)
                current = word
            else:
                current = candidate
        lines.append(current)
    return lines
