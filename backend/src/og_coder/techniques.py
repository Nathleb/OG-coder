"""Image techniques: flow lines (GEN-9), waves (GEN-11) and cross-stitch (GEN-13).

The point techniques are in `stipple.py`, the spiral and fills in `fills.py`.

Same contract as the generators of `generators.py`: grey array (0 is black),
zone of the layer, declared parameters; lines in pixel units. `GENERATORS`
lists every technique, in the order the interface offers them.
"""

from __future__ import annotations

import numpy as np
from numba import njit
from scipy import ndimage

from .darkest import DARKEST
from .fills import CONCENTRIC, MARKER, SPIRAL, TONAL
from .generators import (
    CENTERLINE,
    CONTOURS,
    HATCHING,
    LEVELS,
    Generator,
    GeneratorSpec,
    ParamSpec,
    ParamValue,
    runs,
)
from .image import blur_many
from .model import Line
from .stipple import STIPPLE, TSP
from .textures import HALFTONE, MESH, RELIEF, SCRIBBLE, SHAPES_ON_POINTS

# --- GEN-9: flow lines ---------------------------------------------------------------------

STEP = 1.0  # px between two points of a flow line
SEED_GAP = 0.7  # a seed one spacing away from its line must pass the square window test
MIN_LENGTH = 4  # shorter flow lines, in minimum spacings, are dropped: one lift each
FLAT = 0.05  # tensor strength, as a share of the strongest, below which the flow follows the noise
TEST_GAP = 0.5  # lines may close in to half their spacing before they stop (Jobard, Lefer)


def _resize(a: np.ndarray, shape: tuple[int, int], order: int) -> np.ndarray:
    """`a` resampled to exactly `shape`."""
    h, w = shape
    out = ndimage.zoom(a, (h / a.shape[0], w / a.shape[1]), order=order, mode="nearest")[:h, :w]
    return np.pad(out, ((0, h - out.shape[0]), (0, w - out.shape[1])), mode="edge")


def _orientation(
    gray: np.ndarray, edges: float, noise: float, seed: int, sigma: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Unit vectors (ux, uy) of the flow: along the shapes where the image has edges, along a
    smooth noise field elsewhere. Orientations are blended as doubled angles, so a direction
    and its opposite count the same. The field is smooth at the scale of `sigma`: it is
    computed on the image reduced to about sigma / 2 px a pixel, then enlarged."""
    h, w = gray.shape
    g = ndimage.gaussian_filter(gray.astype(np.float32), sigma)
    q = max(1, int(sigma // 2))
    small = g[::q, ::q]
    sh, sw = small.shape
    # smooth noise: a coarse random grid, upscaled
    rng = np.random.default_rng(seed)
    coarse = rng.standard_normal((8, 8))
    psi = noise * np.pi * np.clip(_resize(coarse, (sh, sw), 3) / 2, -1, 1)
    if edges <= 0:  # the noise alone: the structure tensor would weigh nothing
        fx, fy = np.cos(2 * psi), np.sin(2 * psi)
    else:
        gy, gx = ndimage.sobel(small, 0), ndimage.sobel(small, 1)
        jxx, jyy, jxy = blur_many([gx * gx, gy * gy, gx * gy], 2 * sigma / q)
        # doubled angle of the gradient; the flow is at right angles, hence the minus sign
        ex, ey = -(jxx - jyy), -2 * jxy
        mag = np.hypot(ex, ey)
        scale = float(np.percentile(mag, 99)) or 1.0
        # follow the shapes wherever the image has a slope, not only along its sharpest edges
        strength = mag / (mag + FLAT * scale) * edges
        safe = np.where(mag > 0, mag, 1.0)
        fx = strength * ex / safe + (1 - strength) * np.cos(2 * psi)
        fy = strength * ey / safe + (1 - strength) * np.sin(2 * psi)
    if q > 1:  # doubled-angle vectors blend linearly
        fx, fy = _resize(fx, (h, w), 1), _resize(fy, (h, w), 1)
    angle = 0.5 * np.arctan2(fy, fx)
    return np.cos(angle), np.sin(angle), g.astype(np.float64)


@njit(cache=True)
def _free(occ: np.ndarray, x: float, y: float, r: float) -> bool:
    c, rw, k = int(x), int(y), int(np.ceil(r))
    return not occ[max(rw - k, 0) : rw + k + 1, max(c - k, 0) : c + k + 1].any()


@njit(cache=True)
def _ok(allowed: np.ndarray, x: float, y: float) -> bool:
    h, w = allowed.shape
    return 0 <= x < w and 0 <= y < h and bool(allowed[int(y), int(x)])


@njit(cache=True)
def _direction(
    ux: np.ndarray, uy: np.ndarray, x: float, y: float, dx: float, dy: float
) -> tuple[float, float]:
    r, c = int(y), int(x)
    u, w = ux[r, c], uy[r, c]
    return (u, w) if u * dx + w * dy >= 0 else (-u, -w)


@njit(cache=True)
def _half(
    ux: np.ndarray,
    uy: np.ndarray,
    sep: np.ndarray,
    allowed: np.ndarray,
    occ: np.ndarray,
    max_half: float,
    x: float,
    y: float,
    dx: float,
    dy: float,
) -> list[tuple[float, float]]:
    """One half of a streamline, from the seed, until it leaves the zone, comes too close to
    a line already drawn, closes on itself or reaches the maximum length."""
    pts = [(x, y)][:0]
    x0, y0 = x, y
    for i in range(int(max_half / STEP)):
        dx, dy = _direction(ux, uy, x, y, dx, dy)
        mx, my = x + dx * STEP / 2, y + dy * STEP / 2  # midpoint step
        if not _ok(allowed, mx, my):
            break
        dx, dy = _direction(ux, uy, mx, my, dx, dy)
        nx, ny = x + dx * STEP, y + dy * STEP
        if not _ok(allowed, nx, ny) or not _free(occ, nx, ny, TEST_GAP * sep[int(ny), int(nx)]):
            break
        if i > 4 and abs(nx - x0) + abs(ny - y0) < STEP:  # closed on itself
            break
        x, y = nx, ny
        pts.append((x, y))
    return pts


@njit(cache=True)
def _flow_kernel(
    ux: np.ndarray,
    uy: np.ndarray,
    sep: np.ndarray,
    allowed: np.ndarray,
    candidates: np.ndarray,
    dmin: float,
    max_half: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Evenly spaced streamlines (Jobard and Lefer), the spacing following the grey.

    Returns the points of all lines, one after the other, and the index where each line
    ends: compiled, as a pure Python loop took seconds on large images."""
    h, w = allowed.shape
    occ = np.zeros((h, w), dtype=np.bool_)
    xs = [0.0][:0]
    ys = [0.0][:0]
    ends = [0][:0]
    every = max(1, int(dmin / STEP))
    for ci in range(len(candidates)):
        queue = [(candidates[ci, 0], candidates[ci, 1])]
        head = 0
        while head < len(queue):
            x, y = queue[head]
            head += 1
            if not _ok(allowed, x, y) or not _free(occ, x, y, SEED_GAP * sep[int(y), int(x)]):
                continue
            r, c = int(y), int(x)
            u0, w0 = ux[r, c], uy[r, c]
            back = _half(ux, uy, sep, allowed, occ, max_half, x, y, -u0, -w0)
            fwd = _half(ux, uy, sep, allowed, occ, max_half, x, y, u0, w0)
            n = len(back) + 1 + len(fwd)
            if n * STEP < MIN_LENGTH * dmin:
                continue
            lx = np.empty(n)
            ly = np.empty(n)
            for i in range(len(back)):
                lx[i], ly[i] = back[len(back) - 1 - i]
            lx[len(back)], ly[len(back)] = x, y
            for i in range(len(fwd)):
                lx[len(back) + 1 + i], ly[len(back) + 1 + i] = fwd[i]
            for i in range(n):
                occ[min(max(int(ly[i]), 0), h - 1), min(max(int(lx[i]), 0), w - 1)] = True
                xs.append(lx[i])
                ys.append(ly[i])
            ends.append(len(xs))
            # seeds one local spacing away on both sides, every minimum spacing
            for i in range(0, n - 1, every):
                ddx, ddy = lx[i + 1] - lx[i], ly[i + 1] - ly[i]
                if ddx == 0 and ddy == 0:
                    continue
                d = np.hypot(ddx, ddy)
                nx, ny = -(ddy / d), ddx / d
                s = sep[int(ly[i]), int(lx[i])]
                queue.append((lx[i] + nx * s, ly[i] + ny * s))
                queue.append((lx[i] - nx * s, ly[i] - ny * s))
    pts = np.empty((len(xs), 2))
    for i in range(len(xs)):
        pts[i, 0], pts[i, 1] = xs[i], ys[i]
    return pts, np.array(ends, dtype=np.int64)


def _flow_lines(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    dmin, dmax = sorted((float(v["spacing_min"]), float(v["spacing_max"])))
    seed = int(v["seed"])
    ux, uy, g = _orientation(gray, float(v["edges"]) / 100, float(v["noise"]) / 100, seed, dmin)
    # ink density follows the darkness: spacing in 1 / darkness, within its bounds
    sep = np.clip(dmin / np.maximum(1.0 - g, 1e-3), dmin, dmax)
    allowed = zone & (gray <= float(v["lightest"]) / 100)
    h, w = gray.shape
    grid = max(dmin, 2.0)
    ys, xs = np.mgrid[grid / 2 : h : grid, grid / 2 : w : grid]
    candidates = np.stack([xs.ravel(), ys.ravel()], axis=1)
    candidates = candidates[np.random.default_rng(seed).permutation(len(candidates))]
    pts, ends = _flow_kernel(
        np.ascontiguousarray(ux, dtype=np.float64),
        np.ascontiguousarray(uy, dtype=np.float64),
        np.ascontiguousarray(sep, dtype=np.float64),
        np.ascontiguousarray(allowed, dtype=np.bool_),
        np.ascontiguousarray(candidates, dtype=np.float64),
        dmin,
        float(v["length"]) / 2,
    )
    z = pts[:, 0] + 1j * pts[:, 1]
    return np.split(z, ends[:-1]) if len(ends) else []


SEED = ParamSpec(
    name="seed",
    label="Graine",
    type="int",
    default=1,
    min=0,
    max=9999,
    step=1,
    help="Même graine, même dessin. Changer la graine redistribue les lignes.",
)

FLOW = Generator(
    GeneratorSpec(
        id="flow",
        name="Lignes de flux",
        description="Lignes qui suivent les formes de l'image, plus serrées dans les "
        "sombres. Calcul plus long que les autres techniques.",
        params=[
            ParamSpec(
                name="spacing_min",
                label="Espacement min",
                type="float",
                default=4,
                min=1,
                max=50,
                step=0.5,
                unit="px",
                help="Écart entre deux lignes dans le noir.",
            ),
            ParamSpec(
                name="spacing_max",
                label="Espacement max",
                type="float",
                default=16,
                min=1,
                max=100,
                step=0.5,
                unit="px",
                help="Écart entre deux lignes dans le blanc.",
            ),
            ParamSpec(
                name="length",
                label="Longueur max",
                type="float",
                default=600,
                min=10,
                max=5000,
                step=10,
                unit="px",
                help="Longueur maximale d'une ligne. Des lignes longues font moins de levées.",
            ),
            ParamSpec(
                name="edges",
                label="Poids des contours",
                type="float",
                default=80,
                min=0,
                max=100,
                step=5,
                unit="%",
                help="À quel point les lignes longent les bords des formes. 0 : elles ne "
                "suivent que le bruit.",
            ),
            ParamSpec(
                name="noise",
                label="Bruit",
                type="float",
                default=30,
                min=0,
                max=100,
                step=5,
                unit="%",
                help="Ondulation des lignes là où l'image n'a pas de bord. 0 : lignes "
                "horizontales.",
            ),
            ParamSpec(
                name="lightest",
                label="Blanc laissé vide",
                type="float",
                default=92,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="Aucune ligne là où le gris est plus clair. 100 : tout le calque est couvert.",
            ),
            SEED,
        ],
    ),
    _flow_lines,
)

# --- GEN-11: waves -------------------------------------------------------------------------


def _waves(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    h, w = gray.shape
    spacing, amp = float(v["spacing"]), float(v["amplitude"])
    f = float(v["frequency"]) / 100  # periods per px
    a = np.deg2rad(float(v["angle"]))
    u = complex(np.cos(a), np.sin(a))  # along the lines
    n = u * 1j  # across the lines
    centre = complex(w / 2, h / 2)
    half = float(np.hypot(w, h)) / 2
    step = float(np.clip(1 / (10 * f), 0.5, 2.0))  # about ten points per period
    t = np.arange(-half, half, step)
    lines: list[Line] = []
    for k in range(int(-half // spacing), int(half // spacing) + 1):
        base = centre + n * (k * spacing) + u * t
        col, row = np.floor(base.real).astype(int), np.floor(base.imag).astype(int)
        inside = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        if not inside.any():
            continue
        dark = np.zeros(len(t))
        dark[inside] = 1.0 - gray[row[inside], col[inside]]
        draw = np.zeros(len(t), dtype=bool)
        draw[inside] = zone[row[inside], col[inside]]
        if v["by_frequency"]:
            offset = amp * np.sin(2 * np.pi * f * np.cumsum(dark) * step)
        else:
            offset = amp * dark * np.sin(2 * np.pi * f * t)
        pts = base + n * offset
        for start, end in runs(draw):
            if end - start >= 2:
                lines.append(pts[start:end])
    return lines


WAVES = Generator(
    GeneratorSpec(
        id="waves",
        name="Ondulations",
        description="Lignes parallèles qui ondulent davantage dans les sombres.",
        params=[
            ParamSpec(
                name="spacing",
                label="Pas",
                type="float",
                default=6,
                min=1,
                max=100,
                step=0.5,
                unit="px",
                help="Écart entre deux lignes.",
            ),
            ParamSpec(
                name="amplitude",
                label="Amplitude",
                type="float",
                default=2.5,
                min=0,
                max=50,
                step=0.5,
                unit="px",
                help="Écart maximal de l'onde, dans le noir. Au-delà de la moitié du pas, les "
                "lignes voisines se touchent.",
            ),
            ParamSpec(
                name="frequency",
                label="Fréquence",
                type="float",
                default=15,
                min=1,
                max=50,
                step=1,
                unit="/100 px",
                help="Nombre d'ondes sur 100 px, dans le noir.",
            ),
            ParamSpec(
                name="by_frequency",
                label="La fréquence suit le gris",
                type="bool",
                default=False,
                help="Coché : l'amplitude reste fixe et les ondes se resserrent dans les "
                "sombres. Décoché : la fréquence reste fixe et l'amplitude suit le gris.",
            ),
            ParamSpec(
                name="angle",
                label="Angle",
                type="float",
                default=0,
                min=-180,
                max=180,
                step=5,
                unit="°",
                help="Direction des lignes : 0 horizontal, 90 vertical.",
            ),
        ],
    ),
    _waves,
)

# --- GEN-13: cross-stitch ------------------------------------------------------------------


def _cross_stitch(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    m = int(v["mesh"])
    h, w = gray.shape
    rows, cols = h // m, w // m
    if rows == 0 or cols == 0:
        return []
    cells = gray[: rows * m, : cols * m].reshape(rows, m, cols, m).mean(axis=(1, 3))
    inside = zone[: rows * m, : cols * m].reshape(rows, m, cols, m).mean(axis=(1, 3)) > 0.5
    on = (cells < float(v["threshold"]) / 100) & inside
    lines: list[Line] = []
    for i in range(rows):
        y0, y1 = i * m, (i + 1) * m
        for start, end in runs(on[i]):
            # a run of crosses is two zigzags: each draws one diagonal of every cell
            xs = (start + np.arange(end - start + 1)) * m
            top_first = np.where(np.arange(len(xs)) % 2 == 0, y0, y1)
            bottom_first = np.where(np.arange(len(xs)) % 2 == 0, y1, y0)
            lines.append(xs + 1j * top_first)
            lines.append(xs + 1j * bottom_first)
    return lines


CROSS_STITCH = Generator(
    GeneratorSpec(
        id="cross_stitch",
        name="Point de croix",
        description="Petites croix sur une grille dans les zones sombres. Chaque suite "
        "de croix d'une rangée se trace en deux lignes continues.",
        params=[
            ParamSpec(
                name="mesh",
                label="Maille",
                type="int",
                default=12,
                min=2,
                max=200,
                step=1,
                unit="px",
                help="Côté d'une case de la grille.",
            ),
            ParamSpec(
                name="threshold",
                label="Seuil",
                type="float",
                default=50,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="Une case reçoit une croix si son gris moyen est plus sombre.",
            ),
        ],
    ),
    _cross_stitch,
)

GENERATORS: dict[str, Generator] = {
    g.spec.id: g
    for g in (
        CENTERLINE,
        CONTOURS,
        HATCHING,
        TONAL,
        LEVELS,
        CONCENTRIC,
        MARKER,
        FLOW,
        WAVES,
        SPIRAL,
        RELIEF,
        HALFTONE,
        STIPPLE,
        TSP,
        SCRIBBLE,
        DARKEST,
        SHAPES_ON_POINTS,
        MESH,
        CROSS_STITCH,
    )
}


def warm_up() -> None:
    """skan and the numba kernels compile on first use (seconds): run every technique once
    on a small image, ahead of the first real computation."""
    gray = np.pad(np.zeros((16, 16), dtype=np.float32), 8, constant_values=1)
    for gen in GENERATORS.values():
        gen.generate(gray, {"spurs": 1})
    from .cleanup import remove_overlaps, sort_lines  # NET-4, OPT-1, OPT-2, compiled too
    from .network import merge_network

    square = np.array([0, 1, 1 + 1j, 1j, 0])
    lines = [square, square + 3, np.array([5, 6 + 1j]), np.array([0.5 - 1j, 0.5 + 0.5j])]
    sort_lines(lines, 0j, True)
    remove_overlaps([*lines, square], 0.1)
    merge_network(lines, 0.1)
