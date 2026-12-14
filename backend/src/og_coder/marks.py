"""Marks on the lines of a couche (CMP-3): the outline of its strokes as negative ink, and
the machine's own notes, markers and coordinates, written along its lines."""

from __future__ import annotations

import math

import numpy as np

from .glyphs import text_line
from .lineops import STROKE_MM, contours, flatten, silhouette
from .model import Line

INK_STYLES = ["Points", "Trait", "Tirets"]
MARKERS = ["Cercle pointé", "Croix", "Aucun"]
MAX_MARKS = 3000  # a long drawing does not turn into a wall of labels
RES = 0.2  # mm per cell of the raster that widens the strokes


def _resample(ln: Line, spacing: float) -> Line:
    """Points every `spacing` mm along a line."""
    seg = np.abs(np.diff(ln))
    run = np.r_[0.0, np.cumsum(seg)]
    if run[-1] < spacing:
        return ln[:0]
    at = np.arange(0.0, run[-1], spacing)
    return np.asarray(np.interp(at, run, ln.real) + 1j * np.interp(at, run, ln.imag))


def negative_ink(
    lines: list[Line],
    extent: tuple[float, float],
    width: float,
    style: int,
    dot: float,
    spacing: float,
    chaos: float,
    rng: np.random.Generator,
) -> list[Line]:
    """The outline of the strokes widened to `width` mm, as a row of dots `dot` mm wide
    every `spacing` mm, as one line, or as dashes; `chaos` moves the dots off the outline.
    The strokes are widened on a raster of the sheet (`extent`, mm), quick on any count."""
    sil = silhouette(lines, extent[0], extent[1], RES, strokes=True, solid=False)
    region = sil.grown(max(width / 2 - STROKE_MM / 2, 0.0))
    out: list[Line] = []
    for outline in contours(region.mask, RES):
        if style == 2:
            out.append(outline)
            continue
        z = _resample(outline, max(spacing, 0.1))
        if len(z) == 0:
            continue
        z = z + chaos * dot * (rng.normal(size=len(z)) + 1j * rng.normal(size=len(z)))
        if style == 3:
            ahead = np.roll(z, -1)
            out += [np.array([a, a + (b - a) * 0.55]) for a, b in zip(z, ahead, strict=True)]
            continue
        r = dot / 2
        if r < 0.2:
            out += [np.array([c, c + 0.1]) for c in z]
        else:
            t = np.exp(1j * np.linspace(0, 2 * math.pi, 9))
            sizes = r * (1 + chaos * 0.5 * rng.uniform(-1, 1, len(z)))
            out += [c + k * t for c, k in zip(z, sizes, strict=True)]
    return out


def coordinates(
    lines: list[Line],
    every: float,
    marker: int,
    marker_size: float,
    labels: bool,
    text_size: float,
    height: float,
) -> list[Line]:
    """Markers every `every` mm of drawn length, counted along the lines one after the
    other, and beside each its position as the machine reads it: X from the left, Y up from
    the bottom of the sheet."""
    pts = flatten(lines, min(every, 1.0))
    if pts is None:
        return []
    seg = np.abs(np.diff(pts.z, prepend=pts.z[:1]))
    seg[np.r_[True, pts.line[1:] != pts.line[:-1]]] = 0  # no length between two lines
    slot = np.floor(np.cumsum(seg) / every).astype(np.int64)
    marked = np.r_[True, slot[1:] != slot[:-1]]
    spots = pts.z[marked][:MAX_MARKS]
    out: list[Line] = []
    r = marker_size / 2
    circle = r * np.exp(1j * np.linspace(0, 2 * math.pi, 17))
    for c in spots:
        if marker == 1:
            out.append(c + circle)
            out.append(np.array([c, c + 0.1]))
        elif marker == 2:
            out.append(np.array([c - r, c + r]))
            out.append(np.array([c - 1j * r, c + 1j * r]))
        if labels:
            text = f"X{c.real:.1f} Y{height - c.imag:.1f}"
            strokes, _ = text_line(text, "futural", text_size)
            at = c + complex(r + text_size * 0.4, -text_size * 0.2)
            out += [at + s for s in strokes]
    return out
