"""Single-stroke text for the pen: the Hershey fonts shipped with vpype, and the EMS SVG
fonts of Inkscape's Hershey Text extension (in `fonts/`).

A glyph is drawn in one pass of the pen, unlike an outline font. The Hershey fonts hold
the 95 printable ASCII characters; the SVG fonts add Latin-1 and more, accents included.
A character a font lacks is drawn as its folded form (accents dropped, ligatures split),
or as a space. Sizes are the height of the font's tallest glyph for the Hershey fonts, in
mm; the SVG fonts are scaled so that their capitals are as tall as those of "Bâton". y = 0
is the middle of the line, y down.
"""

from __future__ import annotations

import math
import statistics
import unicodedata
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from functools import cache, lru_cache
from importlib import resources

import numpy as np
from svgelements import Close, Move, Path
from svgelements import Line as SvgLine
from vpype.text import _Font

from .model import Line

# (font id, label in the interface): vpype names, then SVG fonts (files in fonts/).
# Append only: saved settings and compose.EXAMPLES refer to fonts by their 1-based index.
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
    ("EMSReadability", "Lisible (accents)"),
    ("EMSReadabilityItalic", "Lisible italique (accents)"),
    ("EMSTech", "Main d'architecte (accents)"),
    ("EMSOsmotron", "Géométrique (accents)"),
    ("EMSNixish", "Rétro (accents)"),
    ("EMSAllure", "Calligraphie (accents)"),
    ("EMSFelix", "Plume (accents)"),
    ("EMSElfin", "Fantaisie (accents)"),
)
FONT_LABELS = [label for _, label in FONTS]
SVG_FONTS = frozenset(name for name, _ in FONTS if name.startswith("EMS"))

# "Bâton" (futural) at size 1: capitals from y = -12/32 to the baseline at y = 9/32
_CAP = 21 / 32
_BASELINE = 9 / 32
_CAP_LETTERS = "BDEFHIKLNPRTUZ"  # their top is the cap height, without overshoot
_CURVE_STEP = 0.005  # length of a curve segment at size 1: 0.05 mm at 10 mm


def font_name(index: int) -> str:
    """The font id of choice `index` (1-based, as a param with choices gives it)."""
    return FONTS[(int(index) - 1) % len(FONTS)][0]


def clean(text: str) -> str:
    """The text as single characters for `glyph`: composed (e + accent is é), tabs as
    spaces, newlines kept."""
    return unicodedata.normalize("NFC", text).replace("\t", " ")


def fold(text: str) -> str:
    """The text in the ASCII the Hershey fonts hold: accents dropped, ligatures split."""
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


@dataclass(frozen=True)
class _SvgFont:
    paths: dict[str, tuple[str, float]]  # character -> (path data, advance), font units
    missing: float  # advance of the missing glyph, font units
    scale: float  # font units to size 1


@cache
def _svg_font(name: str) -> _SvgFont:
    ns = "{http://www.w3.org/2000/svg}"
    data = (resources.files("og_coder") / "fonts" / f"{name}.svg").read_bytes()
    font = ET.fromstring(data).find(f".//{ns}font")
    if font is None:
        raise ValueError(f"No <font> in {name}.svg")
    default = float(font.get("horiz-adv-x", "500"))
    paths: dict[str, tuple[str, float]] = {}
    for g in font.iter(f"{ns}glyph"):
        ch = g.get("unicode", "")
        if len(ch) == 1 and ch not in paths:
            paths[ch] = (g.get("d", ""), float(g.get("horiz-adv-x", default)))
    missing = font.find(f"{ns}missing-glyph")
    tops = [Path(paths[c][0]).bbox()[3] for c in _CAP_LETTERS if c in paths and paths[c][0].strip()]
    cap = statistics.median(tops) if tops else 700.0
    return _SvgFont(
        paths,
        float(missing.get("horiz-adv-x", default)) if missing is not None else default,
        _CAP / cap,
    )


def _svg_lines(d: str, scale: float) -> tuple[Line, ...]:
    """Path data in font units (y up, baseline at 0) as polylines at size 1 (y down)."""
    lines: list[list[complex]] = []
    for seg in Path(d):
        if isinstance(seg, Move):
            lines.append([complex(seg.end.x, seg.end.y)])
            continue
        if not lines or seg.end is None:
            continue
        if isinstance(seg, SvgLine | Close):
            lines[-1].append(complex(seg.end.x, seg.end.y))
        else:  # a curve: points about _CURVE_STEP apart
            n = max(2, math.ceil(seg.length(error=1e-3) * scale / _CURVE_STEP))
            pts = seg.npoint(np.linspace(0, 1, n + 1)[1:])
            lines[-1] += [complex(x, y) for x, y in pts]
    return tuple(
        (np.asarray(ln, dtype=np.complex128).conj() * scale + 1j * _BASELINE)
        for ln in lines
        if len(ln) >= 2
    )


@lru_cache(maxsize=4096)
def glyph(font: str, ch: str) -> tuple[tuple[Line, ...], float]:
    """The strokes of one character at size 1, starting at x = 0, and its advance."""
    if font in SVG_FONTS:
        f = _svg_font(font)
        if ch in f.paths:
            d, advance = f.paths[ch]
            return _svg_lines(d, f.scale), advance * f.scale
    folded = fold(ch)
    if folded != ch:  # drawn as its folded form, e.g. é as e, œ as oe
        strokes, x = [], 0.0
        for c in folded:
            lines, advance = glyph(font, c)
            strokes += [ln + x for ln in lines]
            x += advance
        return tuple(strokes), x
    if font in SVG_FONTS:
        f = _svg_font(font)
        return (), f.missing * f.scale
    hershey = _Font.get(font)
    index = ord(ch) - 32 if len(ch) == 1 else 0
    if not 0 <= index < len(hershey.glyphs):
        index = 0
    g = hershey.glyphs[index]
    scale = 1.0 / hershey.max_height
    lines = tuple((np.asarray(ln, dtype=np.complex128) - g.lt) * scale for ln in g.lines)
    return lines, (g.rt - g.lt) * scale


def text_width(text: str, font: str, size: float, spacing: float = 0.0) -> float:
    return sum(glyph(font, ch)[1] * size + spacing for ch in clean(text)) - spacing


def text_line(text: str, font: str, size: float, spacing: float = 0.0) -> tuple[list[Line], float]:
    """One line of text from x = 0, and its width; `spacing` is added after each letter, mm."""
    out: list[Line] = []
    x = 0.0
    for ch in clean(text):
        strokes, advance = glyph(font, ch)
        out += [s * size + x for s in strokes]
        x += advance * size + spacing
    return out, max(0.0, x - spacing)


def wrap(text: str, font: str, size: float, width: float) -> list[str]:
    """The text cut into lines no wider than `width` mm, at spaces; newlines kept."""
    if width <= 0:
        return clean(text).split("\n")
    lines: list[str] = []
    for paragraph in clean(text).split("\n"):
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
