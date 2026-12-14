"""Grey fields over the sheet, shared by the effects that follow a grey.

A field is `shade(x, y)`: numpy arrays of positions in mm in, a grey out, 0 black to 1
white, like an image. The source is the image (the document's, or the one given to the
sketch) or a computed pattern.
Effects declare `FIELD_PARAMS` and read their field with `field_from(sheet, p, seed)`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

import numpy as np

from .generators import ParamSpec, ParamValue

if TYPE_CHECKING:
    from .sketch import Sheet

Shade = Callable[[np.ndarray, np.ndarray], np.ndarray]

SOURCES = [
    "Image",
    "Bruit fractal",
    "Nuages tordus",
    "Anneaux",
    "Dégradé radial",
    "Dégradé linéaire",
    "Interférences",
    "Métaballes",
    "Cellules",
]


def field_params(default: int = 2, scale: float = 70.0) -> list[ParamSpec]:
    from .sketch import param

    return [
        param(
            "field",
            "Gris suivi",
            default,
            choices=SOURCES,
            help="Ce qui donne le gris : l'image (celle du document, ou celle jointe au "
            "sketch ; sans image : des nuages), ou un motif calculé.",
        ),
        param("field_scale", "Échelle du gris", scale, 5, 500, 5, "mm", "Taille des motifs."),
        param("field_contrast", "Contraste du gris", 1.0, 0.1, 5, 0.1),
        param("field_invert", "Inverser le gris", False),
    ]


FIELD_PARAMS = field_params()


def _source(index: int, sheet: Sheet, scale: float, seed: int) -> Shade:
    from .sketch import fbm

    w, h = sheet.width, sheet.height
    cx, cy = w / 2, h / 2
    rng = np.random.default_rng(seed)
    if index == 1:
        if sheet.has_image:
            return sheet.gray
        index = 3  # without an image: the clouds, so that the effect still shows
    if index == 2:
        return lambda x, y: 0.5 + 0.5 * fbm(x / scale, y / scale, 5, seed)
    if index == 3:

        def clouds(x: np.ndarray, y: np.ndarray) -> np.ndarray:
            u, v = x / scale, y / scale
            qx, qy = fbm(u, v, 4, seed), fbm(u + 5.2, v + 1.3, 4, seed + 1)
            return 0.5 + 0.5 * fbm(u + 1.6 * qx, v + 1.6 * qy, 4, seed + 2)

        return clouds
    if index == 4:
        return lambda x, y: 0.5 + 0.5 * np.cos(2 * np.pi * np.hypot(x - cx, y - cy) / scale)
    if index == 5:
        reach = np.hypot(cx, cy)
        return lambda x, y: np.clip(np.hypot(x - cx, y - cy) / reach, 0, 1)
    if index == 6:
        angle = rng.uniform(0, 2 * np.pi)
        ux, uy = np.cos(angle), np.sin(angle)
        span = abs(w * ux) + abs(h * uy)
        return lambda x, y: np.clip(0.5 + ((x - cx) * ux + (y - cy) * uy) / span, 0, 1)
    if index == 7:
        sources = rng.uniform((0, 0), (w, h), (3, 2))

        def waves(x: np.ndarray, y: np.ndarray) -> np.ndarray:
            total = sum(np.cos(2 * np.pi * np.hypot(x - sx, y - sy) / scale) for sx, sy in sources)
            return np.asarray(0.5 + total / 6)

        return waves
    if index == 8:
        balls = rng.uniform((0.15 * w, 0.15 * h), (0.85 * w, 0.85 * h), (7, 2))
        radii = rng.uniform(0.4, 1.0, 7) * scale

        def metaballs(x: np.ndarray, y: np.ndarray) -> np.ndarray:
            total = sum(
                r * r / ((x - bx) ** 2 + (y - by) ** 2 + 1.0)
                for (bx, by), r in zip(balls, radii, strict=True)
            )
            return np.asarray(1 - np.tanh(np.asarray(total) / 2))

        return metaballs
    # cells: distance to the nearest of random points, the F1 of Worley noise
    count = max(4, int(w * h / (scale * scale)))
    points = rng.uniform((0, 0), (w, h), (count, 2))
    from scipy.spatial import cKDTree

    tree = cKDTree(points)

    def cells(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        d, _ = tree.query(np.column_stack([np.ravel(x), np.ravel(y)]))
        return np.asarray(np.clip(d / (0.7 * scale), 0, 1)).reshape(np.shape(x))

    return cells


def field_from(sheet: Sheet, p: dict[str, ParamValue], seed: int) -> Shade:
    """The grey field the `FIELD_PARAMS` of an effect describe."""
    base = _source(int(p["field"]), sheet, float(p["field_scale"]), seed)
    contrast = float(p["field_contrast"])
    invert = bool(p["field_invert"])

    def shade(x: Any, y: Any) -> np.ndarray:
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        g = np.broadcast_to(np.asarray(base(x, y), dtype=np.float64), np.broadcast(x, y).shape)
        g = np.clip(0.5 + (g - 0.5) * contrast, 0.0, 1.0)
        return 1.0 - g if invert else g

    return shade


def sampled(shade: Shade, width: float, height: float, res: float = 1.0) -> Shade:
    """The field computed once on a grid of `res` mm, then read at the nearest cell: fast
    for effects that ask for one point at a time."""
    cols, rows = max(1, int(np.ceil(width / res))), max(1, int(np.ceil(height / res)))
    xs, ys = np.meshgrid((np.arange(cols) + 0.5) * res, (np.arange(rows) + 0.5) * res)
    grid = np.asarray(shade(xs, ys), dtype=np.float64)

    def read(x: Any, y: Any) -> np.ndarray:
        col = np.clip((np.asarray(x) / res).astype(np.int64), 0, cols - 1)
        row = np.clip((np.asarray(y) / res).astype(np.int64), 0, rows - 1)
        return np.asarray(grid[row, col])

    return read
