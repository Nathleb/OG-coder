"""What every built-in effect is made of (CMP-2), shared by `effects.py` and the modules of the
library (`chaos.py`, `curves.py`): its declaration, its frame on the sheet, its seed, and the
style that draws a computed grey."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np
import shapely
from pydantic import BaseModel

from .generators import ParamSpec
from .model import Line
from .settings_help import explained
from .sketch import STYLES, Sheet, param, shader_style

P = dict[str, Any]
Draw = Callable[[Sheet, P, np.random.Generator], None]
Frame = tuple[float, float, float, float]


class EffectSpec(BaseModel):
    id: str
    name: str
    category: str
    description: str
    params: list[ParamSpec]
    inks: bool = False  # it draws with several inks, a layer each


@dataclass(frozen=True)
class Effect:
    id: str
    name: str
    category: str
    description: str
    params: list[ParamSpec]
    draw: Draw
    inks: bool = False

    @property
    def spec(self) -> EffectSpec:
        return EffectSpec(
            id=self.id,
            name=self.name,
            category=self.category,
            description=self.description,
            params=explained(self.id, self.params),
            inks=self.inks,
        )


def margin_param(default: float = 10.0) -> ParamSpec:
    return param("margin", "Marge", default, 0, 80, 1, "mm")


def frame_of(sheet: Sheet, m: float) -> Frame:
    m = min(m, sheet.width / 2 - 1, sheet.height / 2 - 1)
    return m, m, sheet.width - m, sheet.height - m


def seed_of(rng: np.random.Generator) -> int:
    return int(rng.integers(1 << 30))


def style_params(default: int, with_outline: bool = False) -> list[ParamSpec]:
    choices = (["Contour net"] if with_outline else []) + STYLES
    return [
        param("style", "Rendu", default, choices=choices, help="Ce qui trace le gris calculé."),
        param("density", "Densité", 1.0, 0.3, 3, 0.05, help="Plus haut : plus de traits."),
    ]


def render_style(
    sheet: Sheet, gray: np.ndarray, step: float, origin: tuple[float, float], p: P
) -> None:
    """Draw a computed grey grid (0 black, 1 white), a cell every `step` mm from `origin`,
    with the style the user chose."""
    technique, settings = shader_style(int(p["style"]), float(p["density"]))
    sheet.render_gray(gray, technique, step, origin, **settings)


def density_gray(hist: np.ndarray, gamma: float, floor: float = 0.0) -> np.ndarray:
    """A count of points per cell as a grey: logarithmic, so that the faint trails show, and
    black from the densest cells (the 99.9th percentile of those reached), so that one hot
    cell does not grey all the rest. Below `floor` (a share of that scale) a cell is white:
    the dust of points around a figure is left out."""
    reached = hist[hist > 0]
    top = float(np.percentile(reached, 99.9)) if len(reached) else 1.0
    t = np.clip(np.log1p(hist) / max(float(np.log1p(top)), 1e-9), 0.0, 1.0)
    if floor > 0:
        t = np.clip((t - floor) / (1.0 - floor), 0.0, 1.0)
    return np.asarray(1.0 - t**gamma)


def grid_over(frame: Frame, step: float) -> tuple[int, int]:
    """Columns and rows of a grid of `step` mm over a frame."""
    x0, y0, x1, y1 = frame
    return max(int((x1 - x0) / step), 1), max(int((y1 - y0) / step), 1)


def fitted(lines: list[Line], frame: Frame, keep: Frame | None = None) -> list[Line]:
    """Lines scaled as one, their proportions kept, and centred in a frame. `keep` gives the
    bounds to fit instead of the lines' own (a figure whose size must not follow its noise)."""
    kept = [ln for ln in lines if len(ln) >= 2 and np.isfinite(ln).all()]
    if not kept:
        return []
    if keep is None:
        pts = np.concatenate(kept)
        bx0, by0, bx1, by1 = pts.real.min(), pts.imag.min(), pts.real.max(), pts.imag.max()
    else:
        bx0, by0, bx1, by1 = keep
    x0, y0, x1, y1 = frame
    k = min((x1 - x0) / max(bx1 - bx0, 1e-9), (y1 - y0) / max(by1 - by0, 1e-9))
    shift = complex((x0 + x1) / 2, (y0 + y1) / 2) - k * complex((bx0 + bx1) / 2, (by0 + by1) / 2)
    return [ln * k + shift for ln in kept]


def clip_box(lines: list[Line], frame: Frame) -> list[Line]:
    """The parts of the lines inside a frame, cut exactly at its edges."""
    kept = [ln for ln in lines if len(ln) >= 2 and np.isfinite(ln).all()]
    if not kept:
        return []
    x0, y0, x1, y1 = frame
    pts = np.concatenate(kept)  # whether each line lies within, for all lines at once
    out_of = (pts.real < x0) | (pts.real > x1) | (pts.imag < y0) | (pts.imag > y1)
    starts = np.cumsum([0] + [len(ln) for ln in kept[:-1]])
    within = ~np.logical_or.reduceat(out_of, starts)
    inside = [ln for ln, w in zip(kept, within, strict=True) if w]
    cross = [ln for ln, w in zip(kept, within, strict=True) if not w]
    if not cross:
        return inside
    geoms = np.array([shapely.LineString(np.column_stack([ln.real, ln.imag])) for ln in cross])
    cut = shapely.intersection(geoms, shapely.box(x0, y0, x1, y1))
    out = list(inside)
    for part in shapely.get_parts(shapely.get_parts(cut)):
        if isinstance(part, shapely.LineString) and not part.is_empty:
            xy = np.asarray(part.coords)
            if len(xy) >= 2:
                out.append(xy[:, 0] + 1j * xy[:, 1])
    return out


def project(xyz: np.ndarray, yaw: float, pitch: float) -> np.ndarray:
    """Points of space (N, 3) seen from the side, turned by `yaw` about the vertical axis z
    and tilted by `pitch` toward a view from above (degrees), as complex points of the page
    (Y down)."""
    a, b = np.radians(yaw), np.radians(pitch)
    x = xyz[:, 0] * np.cos(a) - xyz[:, 1] * np.sin(a)
    y = xyz[:, 0] * np.sin(a) + xyz[:, 1] * np.cos(a)
    up = xyz[:, 2] * np.cos(b) + y * np.sin(b)
    return np.asarray(x - 1j * up, dtype=np.complex128)
