"""Drawing model shared by importers, cleanup, stats and export.

Coordinates are millimetres in page space: origin at the top-left corner of the
sheet, Y pointing down (SVG convention). The G-code writer flips Y to machine
space (origin bottom-left, Y up).
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

PX_PER_MM = 96.0 / 25.4

Line = np.ndarray  # 1-D complex128 array: x + 1j * y, in mm


@dataclass
class Layer:
    id: int
    name: str
    lines: list[Line] = field(default_factory=list)
    color: str | None = None  # GEN-12: #rrggbb of a colour layer, shown in the preview
    servo: int | None = None  # S of the M3 that lowers the pen; None: the profile's pen_down
    feed: float | None = None  # drawing speed, mm/min; None: the profile's feed


@dataclass(frozen=True)
class LayerPen:
    """What a layer asks of the pen; None keeps the machine profile's value."""

    servo: int | None = None  # S of the pen-down M3
    feed: float | None = None  # drawing speed, mm/min


@dataclass
class Drawing:
    layers: list[Layer]

    def all_lines(self) -> list[Line]:
        return [ln for la in self.layers for ln in la.lines]

    def bounds(self) -> tuple[float, float, float, float] | None:
        lines = self.all_lines()
        if not lines:
            return None
        pts = np.concatenate(lines)
        return (
            float(pts.real.min()),
            float(pts.imag.min()),
            float(pts.real.max()),
            float(pts.imag.max()),
        )


def line_length(line: Line) -> float:
    if len(line) < 2:
        return 0.0
    return float(np.abs(np.diff(line)).sum())
