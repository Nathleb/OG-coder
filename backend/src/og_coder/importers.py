"""SVG (ENT-2) and G-code (ENT-3) importers."""

from __future__ import annotations

import cmath
import io
import math
import re

import numpy as np
import svgelements
import vpype.io as vpype_io

from .model import PX_PER_MM, Drawing, Layer

SVG_QUANTIZATION_MM = 0.1
_INKSCAPE_LABEL = "{http://www.inkscape.org/namespaces/inkscape}label"


def import_svg(text: str) -> Drawing:
    """Each top-level group becomes a layer, in order; curves become polylines within 0.1 mm.

    vpype's own reader takes a layer's number from the digits of the group's label or id,
    so groups `l0` and `l1` would be merged: its reading of one group is kept, its numbering
    is not. Elements outside any group come first, as a layer of their own."""
    svg = svgelements.SVG.parse(io.StringIO(text))
    quantization = SVG_QUANTIZATION_MM * PX_PER_MM
    parts: list[tuple[svgelements.Group, bool, str | None]] = [(svg, False, None)]
    for elem in svg:
        if isinstance(elem, svgelements.Group):
            parts.append((elem, True, elem.values.get(_INKSCAPE_LABEL)))
    layers: list[Layer] = []
    for group, recursive, label in parts:
        paths, _ = vpype_io._extract_paths(group, recursive)
        lc = vpype_io._flattened_paths_to_line_collection(paths, quantization, False, False)
        lines = [np.asarray(ln, dtype=complex) / PX_PER_MM for ln in lc if len(ln) >= 2]
        if lines:
            n = len(layers) + 1
            layers.append(Layer(n, str(label) if label else f"Calque {n}", lines))
    return Drawing(layers)


_COMMENT = re.compile(r"\(.*?\)|;.*$", re.MULTILINE)
_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
_LAYER_COMMENT = re.compile(r"\(\s*LAYER\s+([^)]*)\)", re.IGNORECASE)
_SPINDLE_ON = re.compile(r"M\s*0*[34](?![\d.])")
ARC_TOLERANCE = 0.01  # mm, the largest gap between an arc and its chords
MAX_ARC_POINTS = 10_000


def _arc(
    start: complex, end: complex, clockwise: bool, offset: complex | None, radius: float | None
) -> list[complex]:
    """The points of a G2 (clockwise) or G3 arc after its start, machine coordinates (Y up):
    its centre at `offset` from the start (I, J) or found from its radius (R, negative for
    more than half a turn), as Grbl does. Same start and end with I, J is a full circle."""
    chord = end - start
    if offset is None:
        if radius is None or chord == 0:
            return [end]
        squared = 4 * radius * radius - abs(chord) ** 2
        h = -math.sqrt(max(squared, 0.0)) / abs(chord)
        if not clockwise:
            h = -h
        if radius < 0:
            h = -h
        offset = 0.5 * chord * (1 + 1j * h)
    centre = start + offset
    r0, r1 = abs(start - centre), abs(end - centre)
    if r0 == 0:
        return [end]
    a0, a1 = cmath.phase(start - centre), cmath.phase(end - centre)
    sweep = a1 - a0
    if clockwise:
        if sweep >= -1e-9:
            sweep -= 2 * math.pi
    elif sweep <= 1e-9:
        sweep += 2 * math.pi
    step = 2 * math.acos(max(1 - ARC_TOLERANCE / max(r0, r1), -1.0))
    n = min(max(math.ceil(abs(sweep) / step), 1), MAX_ARC_POINTS)
    t = [k / n for k in range(1, n)]
    points = [centre + (r0 + (r1 - r0) * f) * cmath.exp(1j * (a0 + sweep * f)) for f in t]
    return [*points, end]


def import_gcode(text: str, sheet_height: float, z_work: float = 0.0) -> Drawing:
    """G1 moves and G2/G3 arcs drawn between M3 and M5 (or at Z <= z_work) become polylines;
    G0 is ignored. Words are read anywhere on a line, comments left out; G20/G21 (inches,
    mm) and G90/G91 (absolute, relative) are followed.

    Machine coordinates (Y up) are converted to page coordinates with the
    sheet height of the machine profile.
    """
    uses_spindle = _SPINDLE_ON.search(_COMMENT.sub("", text.upper())) is not None
    layers: list[Layer] = []
    current_layer = Layer(1, "Calque 1")
    x = y = 0.0
    z = float("inf")
    scale = 1.0
    relative = False
    motion = 0
    spindle_on = False
    poly: list[complex] | None = None

    def pen_down() -> bool:
        return spindle_on if uses_spindle else z <= z_work

    def flush() -> None:
        nonlocal poly
        if poly is not None and len(poly) >= 2:
            pts = np.array(poly, dtype=complex)
            current_layer.lines.append(pts.real + 1j * (sheet_height - pts.imag))
        poly = None

    for raw in text.splitlines():
        layer_match = _LAYER_COMMENT.search(raw)
        if layer_match:
            flush()
            if current_layer.lines:
                layers.append(current_layer)
            label = layer_match.group(1).strip()
            current_layer = Layer(len(layers) + 1, f"Calque {label}" if label else "Calque")
            continue
        code = _COMMENT.sub("", raw).upper()
        words = _WORD.findall(code)
        if not words:
            continue
        coords: dict[str, float] = {}
        for letter, value in words:
            num = float(value)
            if letter == "G":
                g = int(num)
                if g in (0, 1, 2, 3):
                    motion = g
                elif g == 20:
                    scale = 25.4
                elif g == 21:
                    scale = 1.0
                elif g == 90:
                    relative = False
                elif g == 91:
                    relative = True
            elif letter == "M":
                m = int(num)
                if m in (3, 4):
                    spindle_on = True
                elif m in (5, 2, 30):
                    spindle_on = False
                    flush()
            elif letter in "XYZIJR":
                coords[letter] = num * scale
        if not coords:
            continue
        nx = x + coords.get("X", 0.0) if relative else coords.get("X", x)
        ny = y + coords.get("Y", 0.0) if relative else coords.get("Y", y)
        if "Z" in coords:
            z = z + coords["Z"] if relative and z != float("inf") else coords["Z"]
        moved = (nx, ny) != (x, y)
        if motion == 0 or not pen_down():
            flush()
        elif motion in (2, 3) and (moved or "I" in coords or "J" in coords):
            if poly is None:
                poly = [complex(x, y)]
            offset = (
                complex(coords.get("I", 0.0), coords.get("J", 0.0))
                if "I" in coords or "J" in coords
                else None
            )
            poly.extend(_arc(complex(x, y), complex(nx, ny), motion == 2, offset, coords.get("R")))
        elif moved:
            if poly is None:
                poly = [complex(x, y)]
            poly.append(complex(nx, ny))
        x, y = nx, ny
    flush()
    if current_layer.lines or not layers:
        layers.append(current_layer)
    return Drawing(layers)
