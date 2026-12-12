"""Image techniques: flow lines (GEN-9), waves (GEN-11) and cross-stitch (GEN-13).

Same contract as the generators of `generators.py`: grey array (0 is black),
zone of the layer, declared parameters; lines in pixel units. `GENERATORS`
lists every technique, in the order the interface offers them.
"""

from __future__ import annotations

from collections import deque

import numpy as np
from scipy import ndimage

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
from .model import Line

# --- GEN-9: flow lines ---------------------------------------------------------------------

STEP = 1.0  # px between two points of a flow line
SEED_GAP = 0.7  # a seed one spacing away from its line must pass the square window test
MIN_LENGTH = 4  # shorter flow lines, in minimum spacings, are dropped: one lift each
TEST_GAP = 0.5  # lines may close in to half their spacing before they stop (Jobard, Lefer)


def _orientation(
    gray: np.ndarray, edges: float, noise: float, seed: int, sigma: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Unit vectors (ux, uy) of the flow: along the shapes where the image has edges, along a
    smooth noise field elsewhere. Orientations are blended as doubled angles, so a direction
    and its opposite count the same."""
    h, w = gray.shape
    g = ndimage.gaussian_filter(gray.astype(np.float64), sigma)
    gy, gx = ndimage.sobel(g, 0), ndimage.sobel(g, 1)
    jxx = ndimage.gaussian_filter(gx * gx, 2 * sigma)
    jyy = ndimage.gaussian_filter(gy * gy, 2 * sigma)
    jxy = ndimage.gaussian_filter(gx * gy, 2 * sigma)
    # doubled angle of the gradient; the flow is at right angles, hence the minus sign
    ex, ey = -(jxx - jyy), -2 * jxy
    mag = np.hypot(ex, ey)
    scale = float(np.percentile(mag, 99)) or 1.0
    strength = np.clip(mag / scale, 0.0, 1.0) * edges
    safe = np.where(mag > 0, mag, 1.0)
    # smooth noise: a coarse random grid, upscaled
    rng = np.random.default_rng(seed)
    coarse = rng.standard_normal((8, 8))
    field = ndimage.zoom(coarse, (h / 8, w / 8), order=3, mode="reflect")[:h, :w]
    field = np.pad(field, ((0, h - field.shape[0]), (0, w - field.shape[1])), mode="edge")
    psi = noise * np.pi * np.clip(field / 2, -1, 1)
    fx = strength * ex / safe + (1 - strength) * np.cos(2 * psi)
    fy = strength * ey / safe + (1 - strength) * np.sin(2 * psi)
    angle = 0.5 * np.arctan2(fy, fx)
    return np.cos(angle), np.sin(angle), g


class _Flow:
    """Evenly spaced streamlines (Jobard and Lefer), the spacing following the grey."""

    def __init__(self, gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]):
        self.dmin, self.dmax = sorted((float(v["spacing_min"]), float(v["spacing_max"])))
        self.max_half = float(v["length"]) / 2
        self.ux, self.uy, g = _orientation(
            gray, float(v["edges"]) / 100, float(v["noise"]) / 100, int(v["seed"]), self.dmin
        )
        # ink density follows the darkness: spacing in 1 / darkness, within its bounds
        self.sep = np.clip(self.dmin / np.maximum(1.0 - g, 1e-3), self.dmin, self.dmax)
        self.allowed = zone & (gray <= float(v["lightest"]) / 100)
        self.occ = np.zeros(gray.shape, dtype=bool)
        self.h, self.w = gray.shape
        self.rng = np.random.default_rng(int(v["seed"]))

    def free(self, x: float, y: float, r: float) -> bool:
        c, rw, k = int(x), int(y), int(np.ceil(r))
        return not self.occ[max(rw - k, 0) : rw + k + 1, max(c - k, 0) : c + k + 1].any()

    def ok(self, x: float, y: float) -> bool:
        return 0 <= x < self.w and 0 <= y < self.h and bool(self.allowed[int(y), int(x)])

    def direction(self, x: float, y: float, dx: float, dy: float) -> tuple[float, float]:
        r, c = int(y), int(x)
        u, w = float(self.ux[r, c]), float(self.uy[r, c])
        return (u, w) if u * dx + w * dy >= 0 else (-u, -w)

    def half(self, x: float, y: float, dx: float, dy: float) -> list[tuple[float, float]]:
        pts: list[tuple[float, float]] = []
        x0, y0 = x, y
        for i in range(int(self.max_half / STEP)):
            dx, dy = self.direction(x, y, dx, dy)
            mx, my = x + dx * STEP / 2, y + dy * STEP / 2  # midpoint step
            if not self.ok(mx, my):
                break
            dx, dy = self.direction(mx, my, dx, dy)
            nx, ny = x + dx * STEP, y + dy * STEP
            if not self.ok(nx, ny) or not self.free(nx, ny, TEST_GAP * self.sep[int(ny), int(nx)]):
                break
            if i > 4 and abs(nx - x0) + abs(ny - y0) < STEP:  # closed on itself
                break
            x, y = nx, ny
            pts.append((x, y))
        return pts

    def trace(self, x: float, y: float) -> Line | None:
        r, c = int(y), int(x)
        ux, uy = float(self.ux[r, c]), float(self.uy[r, c])
        back = self.half(x, y, -ux, -uy)
        fwd = self.half(x, y, ux, uy)
        pts = [*back[::-1], (x, y), *fwd]
        if len(pts) * STEP < MIN_LENGTH * self.dmin:
            return None
        arr = np.array(pts)
        return arr[:, 0] + 1j * arr[:, 1]

    def seeds_beside(self, line: Line) -> list[tuple[float, float]]:
        out = []
        every = max(1, int(self.dmin / STEP))
        for i in range(0, len(line) - 1, every):
            p, q = line[i], line[i + 1]
            d = q - p
            if d == 0:
                continue
            n = d / abs(d) * 1j
            s = float(self.sep[int(p.imag), int(p.real)])
            for side in (n, -n):
                o = p + side * s
                out.append((o.real, o.imag))
        return out

    def run(self) -> list[Line]:
        lines: list[Line] = []
        grid = max(self.dmin, 2.0)
        ys, xs = np.mgrid[grid / 2 : self.h : grid, grid / 2 : self.w : grid]
        candidates = np.stack([xs.ravel(), ys.ravel()], axis=1)
        candidates = candidates[self.rng.permutation(len(candidates))]
        for cx, cy in candidates:
            queue = deque([(float(cx), float(cy))])
            while queue:
                x, y = queue.popleft()
                if not self.ok(x, y) or not self.free(x, y, SEED_GAP * self.sep[int(y), int(x)]):
                    continue
                line = self.trace(x, y)
                if line is None:
                    continue
                cols = np.clip(line.real.astype(int), 0, self.w - 1)
                rows = np.clip(line.imag.astype(int), 0, self.h - 1)
                self.occ[rows, cols] = True
                lines.append(line)
                queue.extend(self.seeds_beside(line))
        return lines


def _flow_lines(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    return _Flow(gray, zone, v).run()


SEED = ParamSpec(
    name="seed",
    label="Graine",
    type="int",
    default=1,
    min=0,
    max=9999,
    step=1,
    help="GEN-2 : même graine, même dessin. Changer la graine redistribue les lignes.",
)

FLOW = Generator(
    GeneratorSpec(
        id="flow",
        name="Lignes de flux",
        description="GEN-9 : lignes qui suivent les formes de l'image, plus serrées dans les "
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
        description="GEN-11 : lignes parallèles qui ondulent davantage dans les sombres.",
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
        description="GEN-13 : petites croix sur une grille dans les zones sombres. Chaque suite "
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
    g.spec.id: g for g in (CENTERLINE, CONTOURS, HATCHING, LEVELS, FLOW, WAVES, CROSS_STITCH)
}
