"""Mirror tiling (CMP-3): the part of a drawing inside one tile, a triangle or a square,
reflected from tile to tile across their shared edges over the whole sheet, as in a
kaleidoscope with three or four mirrors, or a folded paper cut-out."""

from __future__ import annotations

import math

import numpy as np

from .lineops import clip
from .model import Line

TILES = ["Triangles", "Carrés"]


def _place(
    part: list[Line], b0: complex, b1: complex, t0: complex, t1: complex, flip: bool
) -> list[Line]:
    """The lines of the base tile moved onto a tile: b0 to t0, b1 to t1, mirrored if flip."""
    out = []
    for ln in part:
        q = (ln - b0) / (b1 - b0)
        out.append(t0 + (np.conj(q) if flip else q) * (t1 - t0))
    return out


def mirror_tiles(
    lines: list[Line],
    kind: int,
    size: float,
    angle: float,
    centre: complex,
    extent: tuple[float, float],
    folds: bool,
) -> list[Line]:
    """Tiles of `size` mm turned by `angle` degrees, the base tile at `centre`, covering a
    sheet of `extent` (width, height); with `folds`, their edges drawn too."""
    width, height = extent
    rot = np.exp(1j * math.radians(angle))
    reach = math.hypot(width, height) + 2 * size
    out: list[Line] = []
    if kind == 1:
        e1, e2 = size * rot, size * rot * np.exp(1j * math.pi / 3)
        p0 = centre - (e1 + e2) / 3  # the base triangle's centroid is the centre

        def point(i: int, j: int) -> complex:
            return complex(p0 + i * e1 + j * e2)

        base = [point(0, 0), point(1, 0), point(0, 1)]  # labels 0, 1, 2

        def inside(z: np.ndarray) -> np.ndarray:
            # barycentric coordinates in the base triangle
            m = np.array([[e1.real, e2.real], [e1.imag, e2.imag]])
            u, v = np.linalg.solve(m, np.vstack([(z - p0).real, (z - p0).imag]))
            return np.asarray((u >= 0) & (v >= 0) & (u + v <= 1))

        part = clip(lines, inside)
        n = int(reach / size) + 2
        for i in range(-n, n + 1):
            for j in range(-n, n + 1):
                for tri in (
                    [(i, j), (i + 1, j), (i, j + 1)],
                    [(i + 1, j), (i, j + 1), (i + 1, j + 1)],
                ):
                    pts = [point(a, b) for a, b in tri]
                    mid = sum(pts) / 3
                    if not (-size < mid.real < width + size and -size < mid.imag < height + size):
                        continue
                    by_label = {(a - b) % 3: z for (a, b), z in zip(tri, pts, strict=True)}
                    t0, t1, t2 = by_label[0], by_label[1], by_label[2]
                    turn = ((t1 - t0).conjugate() * (t2 - t0)).imag
                    same = ((base[1] - base[0]).conjugate() * (base[2] - base[0])).imag
                    out += _place(part, base[0], base[1], t0, t1, (turn > 0) != (same > 0))
                    if folds:
                        out.append(np.array([*pts, pts[0]]))
        return out
    corner = centre - size * (1 + 1j) / 2 * rot

    def inside_square(z: np.ndarray) -> np.ndarray:
        q = (z - corner) / rot
        return np.asarray((q.real >= 0) & (q.real <= size) & (q.imag >= 0) & (q.imag <= size))

    part = clip(lines, inside_square)
    n = int(reach / size) + 2
    for i in range(-n, n + 1):
        for j in range(-n, n + 1):
            origin = corner + (i + 1j * j) * size * rot
            mid = origin + size * (1 + 1j) / 2 * rot
            if not (-size < mid.real < width + size and -size < mid.imag < height + size):
                continue
            for ln in part:
                q = (ln - corner) / rot
                x = size - q.real if i % 2 else q.real
                y = size - q.imag if j % 2 else q.imag
                out.append(origin + (x + 1j * y) * rot)
            if folds:
                out.append(origin + np.array([0, size, size + 1j * size, 1j * size, 0]) * rot)
    return out
