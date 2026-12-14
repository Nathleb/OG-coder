"""Grid effects of the composition (CMP-2), after the grid sketches of generative design
books: squares that fall into disorder, turning arcs, quarter circles, isometric cubes and
ribbons, a mesh that pulses from its centre and a wave surface seen in perspective.

Filled pieces are hatched: a pen plotter has no solid colour."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import shapely

from .model import Line
from .sketch import Sheet, fbm

P = dict[str, Any]

GRIDS = [
    "Carrés qui se dérèglent",
    "Arcs tournants",
    "Quarts de cercle",
    "Cubes isométriques",
    "Rubans isométriques",
    "Maillage pulsé",
    "Surface en vagues",
]


def hatched(poly: Line, spacing: float, angle: float) -> list[Line]:
    """Parallel lines `spacing` mm apart filling a closed polygon (complex points)."""
    if spacing <= 0 or len(poly) < 3:
        return []
    shape = shapely.Polygon(np.column_stack([poly.real, poly.imag]))
    if not shape.is_valid:
        shape = shapely.make_valid(shape)
    c = complex(poly.mean())
    reach = float(np.abs(poly - c).max()) + spacing
    rot = np.exp(1j * math.radians(angle))
    ks = np.arange(-reach, reach + spacing / 2, spacing)
    a = c + rot * (-reach + 1j * ks)
    b = c + rot * (reach + 1j * ks)
    rays = shapely.linestrings(
        np.stack([np.column_stack([a.real, a.imag]), np.column_stack([b.real, b.imag])], axis=1)
    )
    out: list[Line] = []
    for part in shapely.get_parts(shapely.intersection(rays, shape)):
        for seg in shapely.get_parts(part):
            if isinstance(seg, shapely.LineString) and not seg.is_empty:
                xy = shapely.get_coordinates(seg)
                if len(xy) >= 2:
                    out.append(xy[:, 0] + 1j * xy[:, 1])
    return out


def _arc(c: complex, r: float, a0: float, a1: float) -> Line:
    n = max(8, int(abs(a1 - a0) * r / 0.4))
    return c + r * np.exp(1j * np.linspace(a0, a1, n))


def _squares(sheet: Sheet, p: P, rng: np.random.Generator, box: tuple[float, ...]) -> None:
    """Rows of squares, more and more turned and shifted downwards (after Georg Nees)."""
    x0, y0, x1, y1 = box
    s, chaos = float(p["cell"]), float(p["chaos"])
    cols, rows = max(1, int((x1 - x0) / s)), max(1, int((y1 - y0) / s))
    ox, oy = x0 + (x1 - x0 - cols * s) / 2, y0 + (y1 - y0 - rows * s) / 2
    square = s * 0.45 * np.array([-1 - 1j, 1 - 1j, 1 + 1j, -1 + 1j, -1 - 1j])
    for r in range(rows):
        t = chaos * r / max(rows - 1, 1)
        for c in range(cols):
            centre = complex(ox + (c + 0.5) * s, oy + (r + 0.5) * s)
            centre += t * s * 0.35 * complex(rng.normal(), rng.normal())
            turn = np.exp(1j * t * math.pi / 4 * rng.normal())
            sheet.line(centre + turn * square)


def _arcs(sheet: Sheet, p: P, rng: np.random.Generator, box: tuple[float, ...]) -> None:
    """In each cell a thick half ring, hatched, turned by a quarter at random."""
    x0, y0, x1, y1 = box
    s, chaos, fill = float(p["cell"]), float(p["chaos"]), float(p["fill"])
    cols, rows = max(1, int((x1 - x0) / s)), max(1, int((y1 - y0) / s))
    ox, oy = x0 + (x1 - x0 - cols * s) / 2, y0 + (y1 - y0 - rows * s) / 2
    big, small = s * 0.48, s * 0.22
    for r in range(rows):
        for c in range(cols):
            centre = complex(ox + (c + 0.5) * s, oy + (r + 0.5) * s)
            quarter = int(rng.integers(4)) if rng.random() < chaos else (r + c) % 4
            a0 = quarter * math.pi / 2
            ring = np.concatenate(
                [_arc(centre, big, a0, a0 + math.pi), _arc(centre, small, a0 + math.pi, a0)]
            )
            ring = np.append(ring, ring[:1])
            sheet.line(ring)
            sheet.lines(hatched(ring, fill, 45 + 90 * quarter))


def _quarters(sheet: Sheet, p: P, rng: np.random.Generator, box: tuple[float, ...]) -> None:
    """Quarter discs anchored in a corner of their cell, some whole discs, some empty."""
    x0, y0, x1, y1 = box
    s, chaos, fill = float(p["cell"]), float(p["chaos"]), float(p["fill"])
    cols, rows = max(1, int((x1 - x0) / s)), max(1, int((y1 - y0) / s))
    ox, oy = x0 + (x1 - x0 - cols * s) / 2, y0 + (y1 - y0 - rows * s) / 2
    corners = [0, 1, 1 + 1j, 1j]  # top left, top right, bottom right, bottom left
    for r in range(rows):
        for c in range(cols):
            if rng.random() < chaos * 0.4:
                continue
            cell = complex(ox + c * s, oy + r * s)
            if rng.random() < 0.15:
                centre = cell + s * (0.5 + 0.5j)
                disc = _arc(centre, s * 0.42, 0, 2 * math.pi)
                sheet.line(disc)
                sheet.lines(hatched(disc, fill, 45))
                continue
            k = int(rng.integers(4))
            pivot = cell + s * corners[k]
            start = k * math.pi / 2  # the quarter opens towards the inside of the cell
            piece = np.concatenate([[pivot], _arc(pivot, s, start, start + math.pi / 2)])
            piece = np.append(piece, pivot)
            sheet.line(piece)
            sheet.lines(hatched(piece, fill, 45 + 90 * (k % 2)))


def _cubes(sheet: Sheet, p: P, rng: np.random.Generator, box: tuple[float, ...]) -> None:
    """Stacked isometric cubes: the top face blank, the left one hatched, the right one
    hatched closer; some cubes missing with disorder."""
    x0, y0, x1, y1 = box
    s, chaos, fill = float(p["cell"]), float(p["chaos"]), float(p["fill"])
    w = s * math.sqrt(3)  # width of a cube
    up = complex(0, -s)
    right = complex(w / 2, -s / 2)
    left = complex(-w / 2, -s / 2)
    rows = int((y1 - y0) / (1.5 * s)) + 1
    cols = int((x1 - x0) / w) + 1
    for r in range(rows):
        for c in range(cols):
            if rng.random() < chaos * 0.5:
                continue
            base = complex(x0 + c * w + (w / 2 if r % 2 else 0), y0 + (r + 1) * 1.5 * s)
            if base.real + w / 2 > x1 or base.imag > y1 or base.real - w / 2 < x0:
                continue
            top = base + up
            faces = [
                np.array([top, top + left, top + left + right, top + right, top]),
                np.array([base, base + left, base + left + up, top, base]),
                np.array([base, top, top + right, base + right, base]),
            ]
            for face in faces:
                sheet.line(face)
            sheet.lines(hatched(faces[1], fill * 2, 90))
            sheet.lines(hatched(faces[2], fill, 30))


def _ribbons(sheet: Sheet, p: P, rng: np.random.Generator, box: tuple[float, ...]) -> None:
    """A grid of triangles, hatched by pairs: ribbons of an isometric pattern; with
    disorder, the blank ones are outlined."""
    x0, y0, x1, y1 = box
    s, chaos, fill = float(p["cell"]), float(p["chaos"]), float(p["fill"])
    h = s * math.sqrt(3) / 2
    rows, cols = int((y1 - y0) / h), int((x1 - x0) / (s / 2)) - 1
    for r in range(rows):
        dark_pairs = rng.random(cols // 2 + 1) < 0.5
        for c in range(cols):
            pointing_up = (r + c) % 2 == 0
            ax = x0 + c * s / 2
            top, bottom = y0 + r * h, y0 + (r + 1) * h
            if pointing_up:
                tri = np.array(
                    [complex(ax, bottom), complex(ax + s, bottom), complex(ax + s / 2, top)]
                )
            else:
                tri = np.array(
                    [complex(ax, top), complex(ax + s, top), complex(ax + s / 2, bottom)]
                )
            tri = np.append(tri, tri[:1])
            if dark_pairs[c // 2]:  # two neighbours make a rhombus, rows of them ribbons
                sheet.lines(hatched(tri, fill, 60))
            elif rng.random() < chaos:
                sheet.line(tri)


def _pulse(sheet: Sheet, p: P, rng: np.random.Generator, box: tuple[float, ...]) -> None:
    """A square mesh whose points are pushed from the centre in rings that fade outwards."""
    x0, y0, x1, y1 = box
    s, chaos, amp = float(p["cell"]), float(p["chaos"]), float(p["amplitude"])
    centre = complex((x0 + x1) / 2, (y0 + y1) / 2)
    sigma = min(x1 - x0, y1 - y0) / 4
    seed = int(rng.integers(1 << 30))

    def bend(z: np.ndarray) -> np.ndarray:
        d = z - centre
        r = np.abs(d) + 1e-9
        push = amp * np.sin(2 * math.pi * r / max(s, 0.5)) * np.exp(-((r / sigma) ** 2) / 2)
        noise = chaos * amp * (fbm(z.real / 40, z.imag / 40, 3, seed) - 0.5)
        return z + d / r * (push + noise)

    xs = np.arange(x0, x1 + 1e-6, s)
    ys = np.arange(y0, y1 + 1e-6, s)
    fine = 0.5
    for y in ys:
        sheet.line(bend(np.arange(x0, x1 + 1e-6, fine) + 1j * y))
    for x in xs:
        sheet.line(bend(x + 1j * np.arange(y0, y1 + 1e-6, fine)))


def _surface(sheet: Sheet, p: P, rng: np.random.Generator, box: tuple[float, ...]) -> None:
    """A wavy surface as a wire mesh, seen from above at an angle."""
    x0, y0, x1, y1 = box
    s, chaos, amp = float(p["cell"]), float(p["chaos"]), float(p["amplitude"])
    seed = int(rng.integers(1 << 30))
    n = 41
    u = np.linspace(0, 1, n)
    gu, gv = np.meshgrid(u, u)
    waves = np.sin(gu * 2 * math.pi * 1.5 + gv * 3) * np.cos(gv * 2 * math.pi * 1.2)
    height = amp * ((1 - chaos) * waves + chaos * 2 * (fbm(gu * 3, gv * 3, 4, seed) - 0.5))
    span = min(x1 - x0, (y1 - y0) * 1.4) * 0.7
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    # isometric view: x to the right and down, y to the left and down, height up
    px = cx + (gu - gv) * span * 0.6
    py = cy + (gu + gv - 1) * span * 0.35 - height
    z = px + 1j * py
    step = max(1, round(s / (span / n)))
    for k in range(0, n, step):
        sheet.line(z[k, :])
        sheet.line(z[:, k])


def draw_grid(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    m = min(float(p["margin"]), sheet.width / 2 - 1, sheet.height / 2 - 1)
    box = (m, m, sheet.width - m, sheet.height - m)
    kinds = [_squares, _arcs, _quarters, _cubes, _ribbons, _pulse, _surface]
    kinds[(int(p["kind"]) - 1) % len(kinds)](sheet, p, rng, box)
