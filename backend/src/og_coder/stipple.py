"""Point techniques: stippling and the single line through the points (TSP art).

Same contract as `generators.py`: grey array (0 is black), zone of the layer,
declared parameters; lines in pixel units. The points are spread by weighted
Voronoi stippling (Secord 2002): random points drawn with the darkness as
density, then moved a few times to the ink centroid of their Voronoi cell, which
spaces them evenly while keeping the density of the grey. A 1-bit dithered image
works well once blurred a little in the image step.
"""

from __future__ import annotations

import numpy as np
from numba import njit, prange
from scipy import ndimage
from scipy.spatial import cKDTree

from .generators import Generator, GeneratorSpec, ParamSpec, ParamValue
from .model import Line

WORK_SIDE = 800  # px on the long side of the grid the points are relaxed on
NEIGHBOURS = 10  # candidate neighbours of each point for the tour improvement
MAX_SWEEPS = 60  # 2-opt sweeps over all points at most; deterministic, unlike a time limit


def _weights(gray: np.ndarray, zone: np.ndarray, lightest: float, gamma: float) -> np.ndarray:
    """Ink density of each pixel: darkness to the power gamma, none outside the zone."""
    dark = np.clip(1.0 - gray.astype(np.float64), 0.0, 1.0) ** gamma
    return np.where(zone & (gray <= lightest), dark, 0.0)


@njit(cache=True, parallel=True)
def _owners(
    px: np.ndarray, py: np.ndarray, cx: np.ndarray, cy: np.ndarray, size: float
) -> np.ndarray:
    """The nearest point to each cell (the Voronoi owner), searched over a grid of buckets
    of `size` px, ring by ring until no nearer point can be left; the same owners as a k-d
    tree, many times faster on a grid of cells."""
    n = len(px)
    gw = int(cx.max() / size) + 2 if len(cx) else 1
    gh = int(cy.max() / size) + 2 if len(cy) else 1
    gw = max(gw, int(px.max() / size) + 2)
    gh = max(gh, int(py.max() / size) + 2)
    bucket = np.empty(n, np.int64)
    for i in range(n):
        bx = min(max(int(px[i] / size), 0), gw - 1)
        by = min(max(int(py[i] / size), 0), gh - 1)
        bucket[i] = by * gw + bx
    order = np.argsort(bucket, kind="mergesort")
    start = np.zeros(gw * gh + 1, np.int64)
    for i in range(n):
        start[bucket[i] + 1] += 1
    for b in range(gw * gh):
        start[b + 1] += start[b]
    owner = np.empty(len(cx), np.int64)
    for c in prange(len(cx)):
        x, y = cx[c], cy[c]
        bx = min(max(int(x / size), 0), gw - 1)
        by = min(max(int(y / size), 0), gh - 1)
        best, best_d = -1, np.inf
        r = 0
        while True:
            for gy in range(by - r, by + r + 1):
                if gy < 0 or gy >= gh:
                    continue
                edge = gy == by - r or gy == by + r
                step = 1 if edge else 2 * r
                gx = bx - r
                while gx <= bx + r:
                    if 0 <= gx < gw:
                        b = gy * gw + gx
                        for k in range(start[b], start[b + 1]):
                            i = order[k]
                            d = (px[i] - x) ** 2 + (py[i] - y) ** 2
                            if d < best_d or (d == best_d and i < best):
                                best_d, best = d, i
                    gx += step if step > 0 else 1
            # no point beyond this ring can be nearer than the square's border
            border = min(
                x - (bx - r) * size,
                (bx + r + 1) * size - x,
                y - (by - r) * size,
                (by + r + 1) * size - y,
            )
            if best >= 0 and best_d <= border * border:
                break
            if bx - r <= 0 and by - r <= 0 and bx + r >= gw - 1 and by + r >= gh - 1:
                break
            r += 1
        owner[c] = best
    return owner


def stipple_points(
    gray: np.ndarray,
    zone: np.ndarray,
    count: int,
    iterations: int,
    lightest: float,
    gamma: float,
    seed: int,
) -> np.ndarray:
    """`count` points (complex, pixel units) spread with the darkness as density."""
    h, w = gray.shape
    weights = _weights(gray, zone, lightest, gamma)
    f = max(1, int(np.ceil(max(h, w) / WORK_SIDE)))
    if f > 1:  # relax on a coarser grid: same density, far fewer pixels
        ph, pw = -h % f, -w % f
        padded = np.pad(weights, ((0, ph), (0, pw)))
        weights = padded.reshape(padded.shape[0] // f, f, padded.shape[1] // f, f).mean(axis=(1, 3))
    rows, cols = np.nonzero(weights > 0)
    if not len(rows) or count < 1:
        return np.empty(0, dtype=complex)
    mass = weights[rows, cols]
    cells = np.column_stack([cols + 0.5, rows + 0.5])
    rng = np.random.default_rng(seed)
    pick = rng.choice(len(mass), size=count, p=mass / mass.sum())
    pts = cells[pick] + rng.uniform(-0.5, 0.5, size=(count, 2))
    # buckets of about two points each
    size = max(1.0, float(np.sqrt(2.0 * len(cells) / count)))
    cx, cy = np.ascontiguousarray(cells[:, 0]), np.ascontiguousarray(cells[:, 1])
    for _ in range(iterations):
        owner = _owners(
            np.ascontiguousarray(pts[:, 0]), np.ascontiguousarray(pts[:, 1]), cx, cy, size
        )
        total = np.bincount(owner, mass, minlength=count)
        sx = np.bincount(owner, mass * cells[:, 0], minlength=count)
        sy = np.bincount(owner, mass * cells[:, 1], minlength=count)
        has = total > 0
        pts[has, 0], pts[has, 1] = sx[has] / total[has], sy[has] / total[has]
    pts *= f
    return pts[:, 0] + 1j * pts[:, 1]


def _dot(centre: complex, radius: float) -> Line:
    sides = int(np.clip(np.ceil(2 * np.pi * radius / 0.5), 6, 24))
    a = np.linspace(0, 2 * np.pi, sides + 1)
    return centre + radius * np.exp(1j * a)


POINTS = ParamSpec(
    name="points",
    label="Points",
    type="int",
    default=12000,
    min=50,
    max=60000,
    step=50,
    help="Nombre de points. Ils se resserrent dans les sombres.",
)
RELAX = ParamSpec(
    name="iterations",
    label="Régularité",
    type="int",
    default=8,
    min=0,
    max=40,
    step=1,
    help="Passes qui espacent les points régulièrement (pointillé de Voronoi). 0 : points "
    "tirés au hasard, plus granuleux.",
)
GAMMA = ParamSpec(
    name="gamma",
    label="Contraste",
    type="float",
    default=1.5,
    min=0.3,
    max=4,
    step=0.1,
    help="Au-dessus de 1, les points quittent les gris clairs pour les sombres.",
)
LIGHTEST = ParamSpec(
    name="lightest",
    label="Blanc laissé vide",
    type="float",
    default=95,
    min=0,
    max=100,
    step=1,
    unit="%",
    help="Aucun point là où le gris est plus clair.",
)
SEED = ParamSpec(
    name="seed",
    label="Graine",
    type="int",
    default=1,
    min=0,
    max=9999,
    step=1,
    help="Même graine, même dessin.",
)


def _values_points(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> np.ndarray:
    return stipple_points(
        gray,
        zone,
        int(v["points"]),
        int(v["iterations"]),
        float(v["lightest"]) / 100,
        float(v["gamma"]),
        int(v["seed"]),
    )


MARKS = ["Cercle", "Tiret"]
ORIENTATIONS = ["Suit les contours", "Angle fixe", "Au hasard"]
FLAT = 1e-6  # structure tensor energy below which the grey has no direction: the fixed angle


def _sample(field: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """The value of a grid at each point (complex x + iy, pixels), nearest cell."""
    h, w = field.shape
    x = np.clip(np.rint(pts.real).astype(np.int64), 0, w - 1)
    y = np.clip(np.rint(pts.imag).astype(np.int64), 0, h - 1)
    return field[y, x]


def _dash_turns(gray: np.ndarray, pts: np.ndarray, v: dict[str, ParamValue]) -> np.ndarray:
    """The direction of each dash, a unit complex: along the contours of the grey (across
    its gradient, read from the structure tensor so that it holds steady), a fixed angle,
    or at random. Where the grey is flat, the contours have no direction: the fixed angle."""
    fixed = np.exp(1j * np.radians(float(v["angle"])))  # the same sense as the hatching
    orient = int(v["orient"])
    if orient == 2:
        # a stream of its own: the seed's first draws placed the points, and the same draws
        # would turn each dash with where its point started
        rng = np.random.default_rng([int(v["seed"]), 1])
        return np.exp(1j * rng.uniform(0, np.pi, len(pts)))
    if orient == 1 or len(pts) == 0:
        return np.full(len(pts), fixed)
    # smoothed over about the gap between points, so neighbours lean the same way
    gap = np.sqrt(gray.size / max(len(pts), 1))
    g = ndimage.gaussian_filter(gray.astype(np.float64), max(gap / 2, 1.0))
    gy, gx = ndimage.sobel(g, 0), ndimage.sobel(g, 1)
    sigma = max(gap, 2.0)
    jxx = ndimage.gaussian_filter(gx * gx, sigma)
    jyy = ndimage.gaussian_filter(gy * gy, sigma)
    jxy = ndimage.gaussian_filter(gx * gy, sigma)
    a, b, c = _sample(jxx, pts), _sample(jyy, pts), _sample(jxy, pts)
    across = 0.5 * np.arctan2(2 * c, a - b)  # the gradient's axis
    turns = np.exp(1j * (across + np.pi / 2))
    return np.asarray(np.where(a + b > FLAT, turns, fixed), dtype=complex)


def _stipple(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    radius = float(v["radius"])
    pts = _values_points(gray, zone, v)
    if not len(pts):
        return []
    if int(v["mark"]) == 1:  # a dash of one stroke on each point
        half = radius * _dash_turns(gray, pts, v)
        return list(np.column_stack([pts - half, pts + half]))
    shape = _dot(0j, radius)  # every dot is the same polygon: built once, shifted
    return list(pts[:, None] + shape[None, :])


STIPPLE = Generator(
    GeneratorSpec(
        id="stipple",
        name="Pointillisme",
        description="Points plus serrés dans les sombres, espacés régulièrement. "
        "Chaque point est un petit cercle ou un tiret, donc une levée : préférez la ligne "
        "unique pour un tracé rapide.",
        params=[
            POINTS,
            ParamSpec(
                name="mark",
                label="Marque",
                type="int",
                default=0,
                min=0,
                max=len(MARKS) - 1,
                step=1,
                choices=MARKS,
                help="Ce qui est tracé sur chaque point. Cercle : un petit rond. Tiret : un "
                "trait d'un seul geste, plus rapide à tracer, qui peut suivre les contours de "
                "l'image comme une gravure.",
            ),
            ParamSpec(
                name="radius",
                label="Taille du point",
                type="float",
                default=0.8,
                min=0.3,
                max=20,
                step=0.1,
                unit="px",
                help="Rayon du cercle, ou demi-longueur du tiret.",
            ),
            ParamSpec(
                name="orient",
                label="Sens des tirets",
                type="int",
                default=0,
                min=0,
                max=len(ORIENTATIONS) - 1,
                step=1,
                choices=ORIENTATIONS,
                help="Suit les contours : chaque tiret longe les formes de l'image ; là où le "
                "gris est uni, il prend l'angle fixe. Angle fixe : tous parallèles. Au hasard : "
                "un sens tiré pour chacun.",
            ),
            ParamSpec(
                name="angle",
                label="Angle des tirets",
                type="float",
                default=45,
                min=-180,
                max=180,
                step=5,
                unit="°",
                help="Direction des tirets en angle fixe, et dans les gris unis : 0 horizontal, "
                "90 vertical.",
            ),
            RELAX,
            GAMMA,
            LIGHTEST,
            SEED,
        ],
    ),
    _stipple,
)


# --- single line through the points ----------------------------------------------------------


@njit(cache=True)
def _nearest_tour(xy: np.ndarray, cell: float) -> np.ndarray:
    """Greedy tour: from the first point, always go to the nearest point not yet visited,
    found by searching rings of grid cells around the current point."""
    n = len(xy)
    x0, y0 = xy[:, 0].min(), xy[:, 1].min()
    gw = int((xy[:, 0].max() - x0) / cell) + 1
    gh = int((xy[:, 1].max() - y0) / cell) + 1
    cx = np.minimum(((xy[:, 0] - x0) / cell).astype(np.int64), gw - 1)
    cy = np.minimum(((xy[:, 1] - y0) / cell).astype(np.int64), gh - 1)
    key = cy * gw + cx
    order = np.argsort(key, kind="mergesort")
    start = np.searchsorted(key[order], np.arange(gw * gh + 1))
    left = np.bincount(key, minlength=gw * gh)  # unvisited points per cell
    used = np.zeros(n, dtype=np.bool_)
    tour = np.empty(n, dtype=np.int64)
    cur = 0
    used[0] = True
    left[key[0]] -= 1
    tour[0] = 0
    for t in range(1, n):
        px, py = xy[cur, 0], xy[cur, 1]
        ccx, ccy = cx[cur], cy[cur]
        best, best_d = -1, np.inf
        ring = 0
        while True:
            # cells of this ring; a point found here may still lose to one of the next ring
            for gy in range(max(ccy - ring, 0), min(ccy + ring, gh - 1) + 1):
                edge_row = gy == ccy - ring or gy == ccy + ring
                step = 1 if edge_row else 2 * ring
                gx = ccx - ring
                while gx <= ccx + ring:
                    if 0 <= gx < gw and left[gy * gw + gx] > 0:
                        c = gy * gw + gx
                        for k in range(start[c], start[c + 1]):
                            j = order[k]
                            if not used[j]:
                                d = (xy[j, 0] - px) ** 2 + (xy[j, 1] - py) ** 2
                                if d < best_d:
                                    best_d, best = d, j
                    gx += step if step > 0 else 1
            if best >= 0 and np.sqrt(best_d) <= ring * cell:
                break
            ring += 1
            if ring > gw + gh:
                break
        used[best] = True
        left[key[best]] -= 1
        tour[t] = best
        cur = best
    return tour


@njit(cache=True)
def _dist(xy: np.ndarray, a: int, b: int) -> float:
    return float(np.sqrt((xy[a, 0] - xy[b, 0]) ** 2 + (xy[a, 1] - xy[b, 1]) ** 2))


@njit(cache=True)
def _two_opt(xy: np.ndarray, tour: np.ndarray, near: np.ndarray, sweeps: int) -> np.ndarray:
    """2-opt on an open path, trying only the nearest neighbours of each point: reverse the
    piece between two edges whenever it makes the path shorter."""
    n = len(tour)
    pos = np.empty(n, dtype=np.int64)
    for i in range(n):
        pos[tour[i]] = i
    for _ in range(sweeps):
        improved = False
        for i in range(n - 1):
            a, b = tour[i], tour[i + 1]
            dab = _dist(xy, a, b)
            for k in range(near.shape[1]):
                c = near[a, k]
                j = pos[c]
                if j <= i + 1 or j >= n - 1:
                    continue
                d = tour[j + 1]
                # edges (a, b) and (c, d) become (a, c) and (b, d)
                gain = dab + _dist(xy, c, d) - _dist(xy, a, c) - _dist(xy, b, d)
                if gain > 1e-9:
                    lo, hi = i + 1, j
                    while lo < hi:
                        tour[lo], tour[hi] = tour[hi], tour[lo]
                        pos[tour[lo]], pos[tour[hi]] = lo, hi
                        lo += 1
                        hi -= 1
                    b = tour[i + 1]
                    dab = _dist(xy, a, b)
                    improved = True
        if not improved:
            break
    return tour


def tour_line(points: np.ndarray) -> np.ndarray:
    """The points in the order of a short open path through all of them."""
    n = len(points)
    if n < 3:
        return points
    xy = np.column_stack([points.real, points.imag])
    span = max(float(np.ptp(xy[:, 0])), float(np.ptp(xy[:, 1])), 1.0)
    cell = max(span / np.sqrt(n), 1e-3)
    tour = _nearest_tour(xy, cell)
    k = min(NEIGHBOURS, n - 1)
    _, near = cKDTree(xy).query(xy, k=k + 1)
    tour = _two_opt(xy, tour, np.ascontiguousarray(near[:, 1:], dtype=np.int64), MAX_SWEEPS)
    return np.asarray(points[tour])


def _tsp(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    path = tour_line(_values_points(gray, zone, v))
    if len(path) < 2:
        return []
    jump = float(v["jump"])
    if jump <= 0:
        return [path]
    cut = np.flatnonzero(np.abs(np.diff(path)) > jump) + 1
    return [p for p in np.split(path, cut) if len(p) >= 2]


TSP = Generator(
    GeneratorSpec(
        id="tsp",
        name="Ligne unique",
        description="Un seul trait continu qui passe par tous les points du pointillisme, "
        "comme un dessin sans lever le crayon (TSP art) : très peu de levées.",
        params=[
            POINTS.model_copy(update={"default": 8000}),
            RELAX,
            GAMMA,
            LIGHTEST,
            ParamSpec(
                name="jump",
                label="Saut max",
                type="float",
                default=40,
                min=0,
                max=500,
                step=1,
                unit="px",
                help="Le trait se lève plutôt que de traverser un blanc plus long que cette "
                "distance. 0 : une seule ligne, jamais levée.",
            ),
            SEED,
        ],
    ),
    _tsp,
)
