"""Slices (CMP-2): the sheet cut into pieces, Voronoi cells, bands or wedges, and the
same grey drawn in each piece by another technique of the image steps, chosen at random,
each piece on its own pen if asked."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from scipy.spatial import cKDTree

from .lineops import Raster, clip, contours, grid
from .shading import field_from
from .sketch import STYLES, Sheet, shader_style

P = dict[str, Any]

CUTS = ["Cellules", "Bandes", "Rayons autour du centre"]
RES = 0.5  # mm per cell of the grey grid and of the slice masks


def _labels(z: np.ndarray, p: P, rng: np.random.Generator, box: tuple[float, ...]) -> np.ndarray:
    """The slice of each point of the grid, from 0."""
    x0, y0, x1, y1 = box
    count = max(2, int(p["count"]))
    kind = int(p["cut"])
    if kind == 1:
        seeds = rng.uniform(x0, x1, count) + 1j * rng.uniform(y0, y1, count)
        _, idx = cKDTree(np.column_stack([seeds.real, seeds.imag])).query(
            np.column_stack([z.real.ravel(), z.imag.ravel()])
        )
        return np.asarray(idx).reshape(z.shape)
    angle = math.radians(float(p["angle"]))
    centre = complex((x0 + x1) / 2, (y0 + y1) / 2)
    if kind == 2:
        along = ((z - centre) * np.exp(-1j * angle)).imag
        reach = math.hypot(x1 - x0, y1 - y0) / 2
        # uneven bands: cuts drawn at random
        cuts = np.sort(rng.uniform(-reach, reach, count - 1))
        return np.asarray(np.searchsorted(cuts, along))
    turn = (np.angle((z - centre) * np.exp(-1j * angle)) + math.pi) / (2 * math.pi)
    return np.asarray(np.minimum((turn * count).astype(np.int64), count - 1))


def draw_slices(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    m = min(float(p["margin"]), sheet.width / 2 - 1, sheet.height / 2 - 1)
    box = (m, m, sheet.width - m, sheet.height - m)
    z = grid(sheet.width, sheet.height, RES)
    inside = (z.real >= box[0]) & (z.real <= box[2]) & (z.imag >= box[1]) & (z.imag <= box[3])
    labels = np.where(inside, _labels(z, p, rng, box), -1)
    shade = field_from(sheet, p, int(rng.integers(1 << 30)))
    gray = np.clip(np.asarray(shade(z.real, z.imag), dtype=np.float64), 0.0, 1.0)
    pens = max(1, int(p["pens"]))
    density = float(p["density"])
    styles = list(range(1, len(STYLES) + 1))
    for k in np.unique(labels[labels >= 0]):
        mask = labels == k
        rows, cols = np.nonzero(mask)
        r0, r1, c0, c1 = rows.min(), rows.max() + 1, cols.min(), cols.max() + 1
        if (r1 - r0) < 3 or (c1 - c0) < 3:
            continue
        technique, settings = shader_style(int(rng.choice(styles)), density)
        part = Sheet(sheet.width, sheet.height)
        part.render_gray(gray[r0:r1, c0:c1], technique, RES, (c0 * RES, r0 * RES), **settings)
        lines = [ln for group in part._layers.values() for ln in group]
        sheet.layer(int(rng.integers(1, pens + 1)) if pens > 1 else 1)
        sheet.lines(clip(lines, Raster(mask, RES)))
    if p["outline"]:
        sheet.layer(1)  # two neighbours share a border: the overlap cleanup keeps one
        for k in np.unique(labels[labels >= 0]):
            sheet.lines(contours(labels == k, RES))
