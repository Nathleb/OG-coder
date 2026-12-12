"""SVG (ENT-2) and G-code (ENT-3) importers."""

from __future__ import annotations

import io
import re

import numpy as np
import vpype

from .model import PX_PER_MM, Drawing, Layer

SVG_QUANTIZATION_MM = 0.1


def import_svg(text: str) -> Drawing:
    """Each top-level group becomes a layer; curves become polylines within 0.1 mm."""
    doc = vpype.read_multilayer_svg(
        io.StringIO(text), quantization=SVG_QUANTIZATION_MM * PX_PER_MM, crop=False
    )
    layers = []
    for layer_id, lc in sorted(doc.layers.items()):
        name = lc.property(vpype.METADATA_FIELD_NAME) or f"Calque {layer_id}"
        lines = [np.asarray(ln, dtype=complex) / PX_PER_MM for ln in lc if len(ln) >= 2]
        layers.append(Layer(layer_id, str(name), lines))
    return Drawing(layers)


_COMMENT = re.compile(r"\(.*?\)|;.*$")
_WORD = re.compile(r"([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))")
_LAYER_COMMENT = re.compile(r"\(\s*LAYER\s+([^)]*)\)", re.IGNORECASE)


def import_gcode(text: str, sheet_height: float, z_work: float = 0.0) -> Drawing:
    """G1 moves drawn between M3 and M5 (or at Z <= z_work) become polylines; G0 is ignored.

    Machine coordinates (Y up) are converted to page coordinates with the
    sheet height of the machine profile.
    """
    uses_spindle = re.search(r"^\s*M0?3\b", text, re.MULTILINE | re.IGNORECASE) is not None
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
            elif letter in "XYZ":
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
        elif moved:
            # G1 and arcs (approximated by their end point) while the pen is down.
            if poly is None:
                poly = [complex(x, y)]
            poly.append(complex(nx, ny))
        x, y = nx, ny
    flush()
    if current_layer.lines or not layers:
        layers.append(current_layer)
    return Drawing(layers)
