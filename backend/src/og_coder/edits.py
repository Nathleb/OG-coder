"""Retouching a couche by hand (CMP-10): what the eraser, the lasso and the pencil of the
preview did to it, kept as a list in the order it was done and applied to its lines.

The points are in the couche's own space, before its size, rotation and position, so the
retouches follow the couche when it moves, and a change of its settings keeps them."""

from __future__ import annotations

from collections.abc import Sequence
from itertools import groupby
from typing import Literal

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict, Field, field_validator
from shapely.geometry.base import BaseGeometry

from .model import Line

MAX_NUMBERS = 40_000  # of one gesture's points


class Edit(BaseModel):
    """One gesture."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    # erase: rubs out what the brush covers; strokes: removes each line the brush touches;
    # lasso: rubs out the inside of the outline; draw: adds the line itself
    tool: Literal["erase", "strokes", "lasso", "draw"]
    size: float = Field(2.0, gt=0, le=2000, description="width of the brush, mm")
    points: list[float] = Field(max_length=MAX_NUMBERS)  # flat [x0, y0, x1, y1, ...]

    @field_validator("points")
    @classmethod
    def _pairs(cls, points: list[float]) -> list[float]:
        if len(points) < 2 or len(points) % 2:
            raise ValueError("points: x and y of at least one point")
        return points

    def path(self) -> Line:
        flat = np.asarray(self.points, dtype=np.float64)
        return np.asarray(flat[0::2] + 1j * flat[1::2])

    def area(self) -> BaseGeometry:
        """What a gesture that rubs out covers."""
        z = self.path()
        xy = np.column_stack([z.real, z.imag])
        if self.tool == "lasso":
            if len(z) < 3:
                return shapely.Polygon()
            return shapely.make_valid(shapely.Polygon(xy))
        geom = shapely.LineString(xy) if len(z) > 1 else shapely.Point(xy[0])
        return shapely.buffer(geom, self.size / 2, quad_segs=8)


def _touched(lines: list[Line], area: BaseGeometry) -> tuple[np.ndarray, np.ndarray]:
    """The indices of the lines that meet the area, and their geometries. The boxes sort out
    most of a dense drawing before any geometry is made."""
    counts = np.array([len(ln) for ln in lines])
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    pts = np.concatenate(lines)
    x0, y0, x1, y1 = area.bounds
    near = np.flatnonzero(
        (np.maximum.reduceat(pts.real, starts) >= x0)
        & (np.minimum.reduceat(pts.real, starts) <= x1)
        & (np.maximum.reduceat(pts.imag, starts) >= y0)
        & (np.minimum.reduceat(pts.imag, starts) <= y1)
        & (counts >= 2)
    )
    if not len(near):
        return near, np.array([], dtype=object)
    picked = [lines[i] for i in near]
    z = np.concatenate(picked)
    owner = np.repeat(np.arange(len(near)), counts[near])
    geoms = shapely.linestrings(z.real, z.imag, indices=owner)
    shapely.prepare(area)
    hit = shapely.intersects(area, geoms)
    return near[hit], geoms[hit]


def _pieces(geom: BaseGeometry) -> list[Line]:
    parts = shapely.get_parts(geom)
    parts = parts[(shapely.get_type_id(parts) == 1) & (shapely.length(parts) > 0)]
    out = []
    for part in parts:
        xy = shapely.get_coordinates(part)
        out.append(xy[:, 0] + 1j * xy[:, 1])
    return out


def _rub_out(lines: list[Line], area: BaseGeometry, whole: bool) -> list[Line]:
    """The lines without what the area covers, or without the whole lines it touches."""
    if not lines or area.is_empty:
        return lines
    hit, geoms = _touched(lines, area)
    if not len(hit):
        return lines
    left: dict[int, list[Line]] = {i: [] for i in hit.tolist()}
    if not whole:
        rest = shapely.difference(geoms, area)
        left = {int(i): _pieces(g) for i, g in zip(hit, rest, strict=True)}
    out: list[Line] = []
    for i, ln in enumerate(lines):
        out.extend(left.get(i, [ln]))  # the lines keep their order
    return out


def apply_edits(
    layers: dict[int, list[Line]], edits: Sequence[Edit], new_layer: int = 1
) -> dict[int, list[Line]]:
    """The lines by layer once retouched. Gestures of the same tool that follow each other
    are done at once. A pencil line goes to the couche's first layer, `new_layer` if it has
    none."""
    layers = {k: list(v) for k, v in layers.items()}
    pencil = min((k for k, v in layers.items() if v), default=new_layer)
    kinds = {"erase": "area", "lasso": "area"}
    for kind, run in groupby(edits, key=lambda e: kinds.get(e.tool, e.tool)):
        if kind == "draw":
            drawn = [z for z in (e.path() for e in run) if len(z) >= 2]
            layers.setdefault(pencil, []).extend(drawn)
        else:
            area = shapely.union_all([e.area() for e in run])
            layers = {k: _rub_out(v, area, kind == "strokes") for k, v in layers.items()}
    return layers
