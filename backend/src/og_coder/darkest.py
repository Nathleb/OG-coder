"""Strokes toward the darkest (GEN-23), after the Sketch Lines of DrawingBotV3.

Same contract as `generators.py`: grey array (0 is black), zone of the layer, declared
parameters; lines in pixel units. A working darkness image is drawn and erased: a squiggle
starts on the darkest spot left, then at each step tries a fan of directions and goes along
the segment that covers the darkest pixels, lightening them as it passes. It stops when the
darkness it finds falls too far below where it started; a new squiggle then starts on the
darkest spot. The drawing ends when the share of darkness asked for has been drawn.
"""

from __future__ import annotations

import numpy as np
from numba import njit
from scipy import ndimage

from .generators import Generator, GeneratorSpec, ParamSpec, ParamValue
from .image import blur_many
from .model import Line
from .stipple import SEED

TILE = 16  # px side of the tiles whose darkest pixel is kept, to find a start quickly
FAN_JITTER = np.deg2rad(10.0)  # the fan of tested directions turns a little at each step
NEAR_DARKEST = 0.97  # a start is drawn among the tiles at least this dark relative to the max
LIGHT_ENOUGH = 0.02  # darkness under which nothing is left to draw
MAX_SEGMENTS = 2_000_000  # safety bound on the work


@njit(cache=True)
def _ray_mean(
    dark: np.ndarray, valid: np.ndarray, x0: float, y0: float, dx: float, dy: float, n: int
) -> float:
    """Mean darkness of the pixels from one step past (x0, y0) to n steps along (dx, dy);
    -1 when the ray leaves the image or the zone."""
    h, w = dark.shape
    s = 0.0
    for t in range(1, n + 1):
        c = int(np.floor(x0 + dx * t + 0.5))
        r = int(np.floor(y0 + dy * t + 0.5))
        if c < 0 or c >= w or r < 0 or r >= h or not valid[r, c]:
            return -1.0
        s += dark[r, c]
    return s / n


@njit(cache=True)
def _erase(
    dark: np.ndarray,
    tiles: np.ndarray,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    amount: float,
    radius: float,
    first: bool,
) -> float:
    """Lighten the pixels near the segment, less with the distance, and refresh the darkest
    pixel of the tiles it touched. Returns the darkness removed. Behind the start of a segment
    that continues another, the previous segment has already erased."""
    h, w = dark.shape
    reach = radius + 1.0
    c0 = max(int(np.floor(min(x0, x1) - reach)), 0)
    c1 = min(int(np.ceil(max(x0, x1) + reach)), w - 1)
    r0 = max(int(np.floor(min(y0, y1) - reach)), 0)
    r1 = min(int(np.ceil(max(y0, y1) + reach)), h - 1)
    vx, vy = x1 - x0, y1 - y0
    vv = vx * vx + vy * vy
    removed = 0.0
    for r in range(r0, r1 + 1):
        for c in range(c0, c1 + 1):
            t = ((c - x0) * vx + (r - y0) * vy) / vv if vv > 0 else 0.0
            if t < 0.0:
                if not first:
                    continue
                t = 0.0
            elif t > 1.0:
                t = 1.0
            d = np.hypot(c - (x0 + t * vx), r - (y0 + t * vy))
            if d >= reach:
                continue
            dec = min(amount * (1.0 - d / reach), dark[r, c])
            dark[r, c] -= dec
            removed += dec
    for ty in range(r0 // TILE, r1 // TILE + 1):
        for tx in range(c0 // TILE, c1 // TILE + 1):
            m = 0.0
            for r in range(ty * TILE, min((ty + 1) * TILE, h)):
                for c in range(tx * TILE, min((tx + 1) * TILE, w)):
                    m = max(m, dark[r, c])
            tiles[ty, tx] = m
    return removed


@njit(cache=True)
def _sketch_kernel(
    dark: np.ndarray,
    valid: np.ndarray,
    tx: np.ndarray,
    ty: np.ndarray,
    coherence: np.ndarray,
    target: float,
    min_len: int,
    max_len: int,
    tests: int,
    squiggle: int,
    deviation: float,
    amount: float,
    radius: float,
    directed: float,
    seed: int,
) -> tuple[np.ndarray, np.ndarray]:
    """Squiggles toward the darkest pixels, until `target` darkness is erased.

    Returns the points of all squiggles, one after the other, and the index where each one
    ends."""
    np.random.seed(seed)
    h, w = dark.shape
    gh, gw = (h + TILE - 1) // TILE, (w + TILE - 1) // TILE
    tiles = np.zeros((gh, gw))
    for r in range(h):
        for c in range(w):
            tiles[r // TILE, c // TILE] = max(tiles[r // TILE, c // TILE], dark[r, c])
    xs = [0.0][:0]
    ys = [0.0][:0]
    ends = [0][:0]
    candidates = np.empty(gh * gw, dtype=np.int64)
    removed = 0.0
    segments = 0
    while removed < target and segments < MAX_SEGMENTS:
        # start: the darkest pixel of a tile drawn among the darkest tiles
        top = tiles.max()
        if top < LIGHT_ENOUGH:
            break
        n = 0
        for k in range(gh * gw):
            if tiles[k // gw, k % gw] >= top * NEAR_DARKEST:
                candidates[n] = k
                n += 1
        k = candidates[np.random.randint(0, n)]
        best_r, best_c, best = 0, 0, -1.0
        for r in range((k // gw) * TILE, min((k // gw + 1) * TILE, h)):
            for c in range((k % gw) * TILE, min((k % gw + 1) * TILE, w)):
                if dark[r, c] > best:
                    best, best_r, best_c = dark[r, c], r, c
        x, y = float(best_c), float(best_r)
        floor = LIGHT_ENOUGH  # until the first segment sets the darkness to keep up with
        xs.append(x)
        ys.append(y)
        pdx, pdy = 0.0, 0.0
        steps = 0
        while steps < squiggle:
            n_len = np.random.randint(min_len, max_len + 1)
            offset = np.random.uniform(-FAN_JITTER, FAN_JITTER)
            r, c = int(y + 0.5), int(x + 0.5)
            ex, ey, coh = tx[r, c], ty[r, c], coherence[r, c]
            pick_score, pick_mean, pick_dx, pick_dy = -1.0, -1.0, 0.0, 0.0
            for a in range(tests):
                angle = offset + 2.0 * np.pi * a / tests
                dx, dy = np.cos(angle), np.sin(angle)
                mean = _ray_mean(dark, valid, x, y, dx, dy, n_len)
                if mean < 0:
                    continue
                score = mean
                if directed > 0:
                    along = dx * ex + dy * ey
                    turn = (1.0 - (dx * pdx + dy * pdy)) / 2 if steps > 0 else 0.0
                    score *= 1.0 - directed * (coh * (1.0 - along * along) + (1 - coh) * turn)
                if score > pick_score:
                    pick_score, pick_mean, pick_dx, pick_dy = score, mean, dx, dy
            if pick_mean < floor:
                break
            if steps == 0:
                floor = max(pick_mean * (1.0 - deviation), LIGHT_ENOUGH)
            nx, ny = x + pick_dx * n_len, y + pick_dy * n_len
            removed += _erase(dark, tiles, x, y, nx, ny, amount, radius, steps == 0)
            x, y = nx, ny
            pdx, pdy = pick_dx, pick_dy
            xs.append(x)
            ys.append(y)
            steps += 1
            segments += 1
        if steps == 0:
            # nothing dark enough around this pixel: lighten it so the search moves on
            xs.pop()
            ys.pop()
            removed += _erase(dark, tiles, x, y, x, y, amount, radius, True)
            segments += 1
        else:
            ends.append(len(xs))
    pts = np.empty((len(xs), 2))
    for i in range(len(xs)):
        pts[i, 0], pts[i, 1] = xs[i], ys[i]
    return pts, np.array(ends, dtype=np.int64)


def _edge_tangent(gray: np.ndarray, sigma: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Unit tangent of the edges (structure tensor) and how clear the edge is, 0 to 1."""
    g = ndimage.gaussian_filter(gray.astype(np.float32), sigma)  # float32: half the memory
    gy, gx = ndimage.sobel(g, 0), ndimage.sobel(g, 1)
    jxx, jyy, jxy = blur_many([gx * gx, gy * gy, gx * gy], 2 * sigma)
    tangent = 0.5 * np.arctan2(2 * jxy, jxx - jyy) + np.pi / 2  # across the gradient
    spread = np.hypot(jxx - jyy, 2 * jxy)
    coherence = spread / np.maximum(jxx + jyy, 1e-12)
    # weak gradients are noise: their direction counts for little
    strength = np.clip(np.sqrt(jxx + jyy) / (np.percentile(np.sqrt(jxx + jyy), 95) + 1e-12), 0, 1)
    fit = np.clip(coherence * strength, 0.0, 1.0)
    return (
        np.cos(tangent).astype(np.float64),
        np.sin(tangent).astype(np.float64),
        fit.astype(np.float64),
    )


def catmull_rom(points: np.ndarray, per_segment: int) -> np.ndarray:
    """A smooth curve through the points (centripetal Catmull-Rom, no loops at sharp turns)."""
    if len(points) < 3:
        return points
    p = np.concatenate([[2 * points[0] - points[1]], points, [2 * points[-1] - points[-2]]])
    p0, p1, p2, p3 = p[:-3], p[1:-2], p[2:-1], p[3:]
    t01 = np.maximum(np.abs(p1 - p0) ** 0.5, 1e-6)
    t12 = np.maximum(np.abs(p2 - p1) ** 0.5, 1e-6)
    t23 = np.maximum(np.abs(p3 - p2) ** 0.5, 1e-6)
    # tangents at p1 and p2 of each piece, as a Hermite curve
    m1 = t12 * ((p1 - p0) / t01 - (p2 - p0) / (t01 + t12) + (p2 - p1) / t12)
    m2 = t12 * ((p2 - p1) / t12 - (p3 - p1) / (t12 + t23) + (p3 - p2) / t23)
    s = np.linspace(0, 1, per_segment, endpoint=False)[:, None]
    h00, h10 = 2 * s**3 - 3 * s**2 + 1, s**3 - 2 * s**2 + s
    h01, h11 = -2 * s**3 + 3 * s**2, s**3 - s**2
    curve = h00 * p1 + h10 * m1 + h01 * p2 + h11 * m2  # (per_segment, pieces)
    return np.concatenate([curve.T.ravel(), points[-1:]])


def _darkest(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    lo, hi = sorted((int(v["length_min"]), int(v["length_max"])))
    dark = np.clip(1.0 - gray.astype(np.float64), 0.0, 1.0) ** float(v["tone"])
    dark = np.where(zone, dark, 0.0)
    total = float(dark.sum())
    if total <= 0:
        return []
    directed = float(v["directed"]) / 100
    if directed > 0:
        ex, ey, coh = _edge_tangent(gray, 2.0)
    else:
        ex = ey = coh = np.zeros(gray.shape)
    pts, ends = _sketch_kernel(
        np.ascontiguousarray(dark),
        np.ascontiguousarray(zone, dtype=np.bool_),
        np.ascontiguousarray(ex),
        np.ascontiguousarray(ey),
        np.ascontiguousarray(coh),
        float(v["density"]) / 100 * total,
        lo,
        hi,
        int(v["tests"]),
        int(v["squiggle"]),
        float(v["deviation"]) / 100,
        float(v["erase"]) / 100,
        float(v["radius"]),
        directed,
        int(v["seed"]),
    )
    # pixel (i, j) covers [j, j + 1] x [i, i + 1]: its centre is (j + 0.5, i + 0.5)
    z = (pts[:, 0] + 0.5) + 1j * (pts[:, 1] + 0.5)
    lines = np.split(z, ends[:-1]) if len(ends) else []
    if v["curves"]:
        per = int(np.clip(np.ceil(hi / 4), 3, 12))  # a point every 4 px or so
        lines = [catmull_rom(ln, per) for ln in lines]
    return lines


DARKEST = Generator(
    GeneratorSpec(
        id="darkest",
        name="Traits au plus sombre",
        description="Des traits qui partent du plus sombre et vont toujours vers les "
        "pixels les plus foncés, en les éclaircissant au passage, comme un croquis au crayon. "
        "Peu de levées.",
        params=[
            ParamSpec(
                name="density",
                label="Densité",
                type="float",
                default=75,
                min=5,
                max=100,
                step=1,
                unit="%",
                help="Part du sombre de l'image rendue par les traits. Plus haut, les gris "
                "clairs reçoivent aussi des traits.",
            ),
            ParamSpec(
                name="length_min",
                label="Longueur min des traits",
                type="int",
                default=6,
                min=1,
                max=200,
                step=1,
                unit="px",
                help="Longueur la plus courte d'un segment. Chaque pas tire une longueur "
                "entre le min et le max.",
            ),
            ParamSpec(
                name="length_max",
                label="Longueur max des traits",
                type="int",
                default=30,
                min=1,
                max=300,
                step=1,
                unit="px",
                help="Longueur la plus longue d'un segment. Plus long : des traits plus "
                "droits et plus nerveux ; plus court : un rendu plus fin.",
            ),
            ParamSpec(
                name="tests",
                label="Essais d'angle",
                type="int",
                default=16,
                min=2,
                max=72,
                step=1,
                help="Directions essayées à chaque pas. Peu d'essais donnent un dessin "
                "géométrique : 3 en triangles, 4 en carrés, 6 en hexagones.",
            ),
            ParamSpec(
                name="squiggle",
                label="Longueur des gribouillis",
                type="int",
                default=400,
                min=1,
                max=5000,
                step=10,
                help="Segments au plus d'un trait continu avant de lever le stylo.",
            ),
            ParamSpec(
                name="deviation",
                label="Écart toléré",
                type="float",
                default=30,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="Le trait continue tant que le gris qu'il trouve n'est pas plus clair que "
                "son départ de cette part. Plus haut : des traits plus longs qui traversent "
                "les gris clairs ; plus bas : des traits qui restent dans les sombres.",
            ),
            ParamSpec(
                name="erase",
                label="Effacement",
                type="float",
                default=50,
                min=1,
                max=100,
                step=1,
                unit="%",
                help="Ce qu'un passage éclaircit les pixels qu'il couvre. Bas : les traits "
                "repassent souvent au même endroit, le noir est plus dense.",
            ),
            ParamSpec(
                name="radius",
                label="Rayon d'effacement",
                type="float",
                default=1.5,
                min=0,
                max=20,
                step=0.5,
                unit="px",
                help="Largeur éclaircie autour d'un trait, à régler sur l'épaisseur du stylo. "
                "Plus large : des traits plus espacés.",
            ),
            ParamSpec(
                name="tone",
                label="Tonalité",
                type="float",
                default=1.3,
                min=0.3,
                max=4,
                step=0.1,
                help="Au-dessus de 1, les traits quittent les gris clairs pour les sombres : "
                "plus de contraste.",
            ),
            ParamSpec(
                name="directed",
                label="Directionnalité",
                type="float",
                default=30,
                min=0,
                max=100,
                step=5,
                unit="%",
                help="Les traits longent les bords des formes de l'image et, ailleurs, "
                "tournent moins. 0 : ils ne suivent que le sombre.",
            ),
            ParamSpec(
                name="curves",
                label="Courbes",
                type="bool",
                default=False,
                help="Une courbe lisse passe par les points du trait au lieu de segments droits.",
            ),
            SEED,
        ],
    ),
    _darkest,
    draft=False,
)
