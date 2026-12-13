"""Texture techniques: circle halftone, scribble, shapes on points, mesh and relief.

Same contract as `generators.py`: grey array (0 is black), zone of the layer,
declared parameters; lines in pixel units.
"""

from __future__ import annotations

import numpy as np
from scipy import ndimage
from scipy.spatial import Delaunay, Voronoi, cKDTree

from .generators import Generator, GeneratorSpec, ParamSpec, ParamValue, runs
from .model import Line
from .stipple import GAMMA, LIGHTEST, POINTS, RELAX, SEED, stipple_points, tour_line


def _sample(img: np.ndarray, pts: np.ndarray, outside: float) -> np.ndarray:
    """Value of the image at complex pixel positions; `outside` beyond its edges."""
    h, w = img.shape
    col, row = np.floor(pts.real).astype(np.int64), np.floor(pts.imag).astype(np.int64)
    inside = (col >= 0) & (col < w) & (row >= 0) & (row < h)
    out = np.full(pts.shape, outside, dtype=np.float64)
    out[inside] = img[row[inside], col[inside]]
    return out


def _circle(centre: complex, radius: float) -> Line:
    sides = int(np.clip(np.ceil(2 * np.pi * radius / 1.5), 8, 96))
    a = np.linspace(0, 2 * np.pi, sides + 1)
    return centre + radius * np.exp(1j * a)


def _spiral_disc(centre: complex, radius: float, pitch: float) -> Line:
    """Archimedean spiral from the centre out to `radius`, `pitch` between turns."""
    turns = radius / pitch
    length = np.pi * pitch * turns**2  # about, for an Archimedean spiral
    s = np.linspace(0, length, max(16, int(length / 1.5)))
    theta = np.sqrt(4 * np.pi * s / pitch)
    return centre + pitch * theta / (2 * np.pi) * np.exp(1j * theta)


# --- circle halftone -------------------------------------------------------------------------


def _halftone(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    h, w = gray.shape
    cell, rings = float(v["cell"]), int(v["rings"])
    gamma, lightest = float(v["gamma"]), float(v["lightest"]) / 100
    a = np.deg2rad(float(v["angle"]))
    u = complex(np.cos(a), np.sin(a))
    row_step = cell * np.sqrt(3) / 2 if v["staggered"] else cell
    # a grid turned by the angle, wide enough to cover the image from its centre
    reach = np.hypot(w, h) / 2
    centre = complex(w / 2, h / 2)
    cols = np.arange(-reach, reach + cell, cell)
    lines: list[Line] = []
    centres: list[np.ndarray] = []  # concentric rings are built at the end, by radius
    counts: list[np.ndarray] = []
    pitch = cell / 2 / rings
    tone = ndimage.gaussian_filter(gray.astype(np.float64), cell / 3)
    for k, y in enumerate(np.arange(-reach, reach + row_step, row_step)):
        shift = cell / 2 if v["staggered"] and k % 2 else 0.0
        pts = centre + (cols + shift) * u + y * u * 1j
        t = _sample(tone, pts, 1.0)
        z = _sample(zone.astype(np.float64), pts, 0.0) > 0.5
        dark = np.clip(1 - t, 0, 1) ** gamma
        count = np.rint(dark * rings).astype(int)
        drawn = z & (t <= lightest) & (count > 0)
        if v["spiral"]:
            lines += [
                _spiral_disc(p, n * pitch, pitch)
                for p, n in zip(pts[drawn], count[drawn], strict=True)
            ]
        else:
            centres.append(pts[drawn])
            counts.append(count[drawn])
    if centres:
        lines += _rings(np.concatenate(centres), np.concatenate(counts), pitch)
    return lines


def _rings(centres: np.ndarray, counts: np.ndarray, pitch: float) -> list[Line]:
    """Rings 1..count of radius j * pitch around each centre, the same polygons as `_circle`,
    built a radius at a time instead of a circle at a time."""
    out: list[Line] = []
    for j in range(1, int(counts.max(initial=0)) + 1):
        around = centres[counts >= j]
        if len(around):
            ring = _circle(0j, j * pitch)
            out += list(around[:, None] + ring[None, :])
    return out


HALFTONE = Generator(
    GeneratorSpec(
        id="halftone",
        name="Trame de cercles",
        description="Une grille de disques, plus grands dans les sombres, comme une "
        "trame d'imprimerie. Chaque disque est rempli de cercles, ou d'une spirale qui le "
        "trace d'un seul trait.",
        params=[
            ParamSpec(
                name="cell",
                label="Maille",
                type="float",
                default=12,
                min=3,
                max=200,
                step=0.5,
                unit="px",
                help="Écart entre deux centres de disques.",
            ),
            ParamSpec(
                name="rings",
                label="Cercles max",
                type="int",
                default=4,
                min=1,
                max=20,
                step=1,
                help="Cercles d'un disque plein, dans le noir. Plus il y en a, plus le disque "
                "est rempli.",
            ),
            ParamSpec(
                name="angle",
                label="Angle",
                type="float",
                default=45,
                min=-90,
                max=90,
                step=1,
                unit="°",
                help="Inclinaison de la grille. 45° est l'angle classique d'une trame.",
            ),
            ParamSpec(
                name="spiral",
                label="En spirale",
                type="bool",
                default=False,
                help="Chaque disque d'un seul trait : une levée par disque au lieu d'une par "
                "cercle.",
            ),
            ParamSpec(
                name="staggered",
                label="Rangs décalés",
                type="bool",
                default=True,
                help="Un rang sur deux décalé d'une demi-maille : les disques se serrent en "
                "nid d'abeille.",
            ),
            GAMMA.model_copy(update={"default": 1.0}),
            LIGHTEST,
        ],
    ),
    _halftone,
)


# --- scribble --------------------------------------------------------------------------------


def _scribble(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    pts = stipple_points(
        gray,
        zone,
        int(v["points"]),
        int(v["iterations"]),
        float(v["lightest"]) / 100,
        float(v["gamma"]),
        int(v["seed"]),
    )
    path = tour_line(pts)
    if len(path) < 2:
        return []
    jump, loop, period = float(v["jump"]), float(v["loop"]), float(v["period"])
    pieces = [path]
    if jump > 0:
        cut = np.flatnonzero(np.abs(np.diff(path)) > jump) + 1
        pieces = [p for p in np.split(path, cut) if len(p) >= 2]
    rng = np.random.default_rng(int(v["seed"]))
    step = period / 16  # 16 samples per loop: round enough at the scale of the pen
    lines: list[Line] = []
    for piece in pieces:
        seg = np.abs(np.diff(piece))
        s = np.concatenate([[0.0], np.cumsum(seg)])
        if s[-1] <= 0:
            continue
        t = np.arange(0.0, s[-1], step)
        base = np.interp(t, s, piece.real) + 1j * np.interp(t, s, piece.imag)
        dark = 1 - _sample(gray.astype(np.float64), base, 1.0)
        # the loop size wanders a little, so the scribble does not look mechanical
        wobble = ndimage.gaussian_filter1d(rng.standard_normal(len(t)), 8 * 16, mode="wrap")
        wobble = 1 + 0.35 * wobble / (np.abs(wobble).max() + 1e-9)
        r = loop * np.clip(dark, 0, 1) * wobble
        lines.append(base + r * np.exp(2j * np.pi * t / period))
    return lines


SCRIBBLE = Generator(
    GeneratorSpec(
        id="scribble",
        name="Gribouillis",
        description="Un trait continu qui tourne en petites boucles, plus larges "
        "dans les sombres, comme un ombrage au stylo bille. Très peu de levées.",
        params=[
            POINTS.model_copy(update={"default": 3000}),
            ParamSpec(
                name="loop",
                label="Taille des boucles",
                type="float",
                default=6,
                min=0,
                max=60,
                step=0.5,
                unit="px",
                help="Rayon des boucles dans le noir ; elles rétrécissent dans les gris clairs.",
            ),
            ParamSpec(
                name="period",
                label="Avance par boucle",
                type="float",
                default=5,
                min=0.5,
                max=60,
                step=0.5,
                unit="px",
                help="Chemin parcouru pendant une boucle. Plus petit que la taille, les "
                "boucles se chevauchent et foncent le trait.",
            ),
            RELAX.model_copy(update={"default": 4}),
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
                help="Le trait se lève plutôt que de traverser un blanc plus long. 0 : jamais.",
            ),
            SEED,
        ],
    ),
    _scribble,
)


# --- shapes on points ------------------------------------------------------------------------

SHAPES = ["Cercle", "Carré", "Triangle", "Étoile", "Croix", "Croix en X", "Spirale", "Au hasard"]
ROTATIONS = ["Alignée", "Au hasard", "Suit le dégradé"]
SPIRAL = SHAPES.index("Spirale")
ARM = 0.3  # half-width of the arms of a cross, relative to its size
STAR_INNER = 0.45  # inner radius of a star, relative to its size


def _unit_shape(kind: int) -> np.ndarray:
    """Closed outline of radius 1 around 0, pointing up; the circle is built per size."""
    if kind == 1:  # square
        return np.exp(1j * (np.pi / 4 + np.arange(5) * np.pi / 2))
    if kind == 2:  # triangle
        return np.exp(1j * (-np.pi / 2 + np.arange(4) * 2 * np.pi / 3))
    if kind == 3:  # five-pointed star
        k = np.arange(11)
        return np.where(k % 2, STAR_INNER, 1.0) * np.exp(1j * (-np.pi / 2 + k * np.pi / 5))
    # plus sign, its outline going round the four arms; the X is the same turned by 45°
    a = ARM
    pts = [(a, -1), (a, -a), (1, -a), (1, a), (a, a), (a, 1)]
    pts += [(-a, 1), (-a, a), (-1, a), (-1, -a), (-a, -a), (-a, -1), (a, -1)]
    plus = np.array([complex(x, y) for x, y in pts])
    return plus * np.exp(1j * np.pi / 4) if kind == 5 else plus


def _shapes(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    pts = stipple_points(
        gray,
        zone,
        int(v["points"]),
        int(v["iterations"]),
        float(v["lightest"]) / 100,
        float(v["gamma"]),
        int(v["seed"]),
    )
    if not len(pts):
        return []
    lo, hi = sorted((float(v["size_min"]), float(v["size_max"])))
    tone = ndimage.gaussian_filter(gray.astype(np.float64), max(hi / 2, 1.0))
    dark = np.clip(1 - _sample(tone, pts, 1.0), 0, 1)
    size = lo + (hi - lo) * dark
    if len(pts) > 1:  # neighbours touch at most: no shape runs over the next one
        xy = np.column_stack([pts.real, pts.imag])
        gap = cKDTree(xy).query(xy, k=2)[0][:, 1]
        size = np.minimum(size, np.maximum(gap / 2, 0.3))
    rings = np.maximum(1, np.rint(dark * int(v["rings"]))).astype(int)
    rng = np.random.default_rng(int(v["seed"]))
    kinds = np.full(len(pts), int(v["shape"]))
    if kinds[0] == len(SHAPES) - 1:  # random among the others
        kinds = rng.integers(0, len(SHAPES) - 1, len(pts))
    rotation = int(v["rotation"])
    if rotation == 1:
        turn = np.exp(1j * rng.uniform(0, 2 * np.pi, len(pts)))
    elif rotation == 2:
        gy, gx = ndimage.sobel(tone, 0), ndimage.sobel(tone, 1)
        angle = np.arctan2(_sample(gy, pts, 0.0), _sample(gx, pts, 0.0))
        turn = np.exp(1j * (angle + np.pi / 2))  # the shape's top faces the light
    else:
        turn = np.ones(len(pts), dtype=complex)
    units = {k: _unit_shape(k) for k in range(1, SPIRAL)}
    lines: list[Line] = []
    for p, r, n, kind, t in zip(pts, size, rings, kinds, turn, strict=True):
        if kind == SPIRAL:
            lines.append(p + t * (_spiral_disc(0, r, r / (n + 1)) * 1j))
            continue
        # n outlines from the full size inwards: more of them darken the shape
        for j in range(n, 0, -1):
            rj = r * j / n
            outline = _circle(0, rj) if kind == 0 else units[kind] * rj
            lines.append(p + t * outline)
    return lines


SHAPES_ON_POINTS = Generator(
    GeneratorSpec(
        id="shapes",
        name="Formes sur points",
        description="Une petite forme (cercle, carré, triangle, étoile, croix, "
        "spirale) sur chaque point du pointillisme, plus grande et plus remplie dans les "
        "sombres.",
        params=[
            POINTS.model_copy(update={"default": 6000}),
            ParamSpec(
                name="shape",
                label="Forme",
                type="int",
                default=0,
                min=0,
                max=len(SHAPES) - 1,
                step=1,
                choices=SHAPES,
                help="La forme tracée sur chaque point. Au hasard : une forme tirée pour "
                "chaque point.",
            ),
            ParamSpec(
                name="size_min",
                label="Taille min",
                type="float",
                default=1,
                min=0.3,
                max=100,
                step=0.5,
                unit="px",
                help="Rayon d'une forme dans le blanc.",
            ),
            ParamSpec(
                name="size_max",
                label="Taille max",
                type="float",
                default=10,
                min=0.3,
                max=200,
                step=0.5,
                unit="px",
                help="Rayon d'une forme dans le noir. Une forme ne dépasse jamais la moitié de "
                "l'écart à son voisin : les formes se touchent sans se chevaucher.",
            ),
            ParamSpec(
                name="rings",
                label="Remplissage",
                type="int",
                default=1,
                min=1,
                max=12,
                step=1,
                help="Contours d'une forme dans le noir, l'un dans l'autre : ils foncent "
                "les formes sombres. 1 : un seul contour partout.",
            ),
            ParamSpec(
                name="rotation",
                label="Rotation",
                type="int",
                default=0,
                min=0,
                max=len(ROTATIONS) - 1,
                step=1,
                choices=ROTATIONS,
                help="Alignée : toutes les formes droites. Au hasard : chacune tournée "
                "au hasard. Suit le dégradé : chacune tournée selon le sens du gris.",
            ),
            RELAX,
            GAMMA,
            LIGHTEST,
            SEED,
        ],
    ),
    _shapes,
)


# --- mesh ------------------------------------------------------------------------------------


def _edges(pts: np.ndarray, v: dict[str, ParamValue], shape: tuple[int, int]) -> list[Line]:
    xy = np.column_stack([pts.real, pts.imag])
    if v["voronoi"]:
        vor = Voronoi(xy)
        h, w = shape
        verts = vor.vertices[:, 0] + 1j * vor.vertices[:, 1]
        ok = (verts.real >= 0) & (verts.real <= w) & (verts.imag >= 0) & (verts.imag <= h)
        pairs = np.array([r for r in vor.ridge_vertices if -1 not in r], dtype=np.int64)
        if not len(pairs):
            return []
        pairs = pairs[ok[pairs[:, 0]] & ok[pairs[:, 1]]]
        a, b = verts[pairs[:, 0]], verts[pairs[:, 1]]
    else:
        tri = Delaunay(xy).simplices
        pairs = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]])
        pairs = np.unique(np.sort(pairs, axis=1), axis=0)
        a, b = pts[pairs[:, 0]], pts[pairs[:, 1]]
    longest = float(v["longest"])
    keep = np.abs(b - a) <= longest if longest > 0 else np.ones(len(a), dtype=bool)
    return [np.array([p, q]) for p, q in zip(a[keep], b[keep], strict=True)]


def _mesh(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    pts = stipple_points(
        gray,
        zone,
        int(v["points"]),
        int(v["iterations"]),
        float(v["lightest"]) / 100,
        float(v["gamma"]),
        int(v["seed"]),
    )
    if len(pts) < 4:
        return []
    return _edges(pts, v, gray.shape)


MESH = Generator(
    GeneratorSpec(
        id="mesh",
        name="Maillage",
        description="Des points placés comme le pointillisme, reliés en triangles "
        "(ou en cellules) : un maillage serré dans les sombres, large dans les clairs.",
        params=[
            POINTS.model_copy(update={"default": 2500}),
            ParamSpec(
                name="voronoi",
                label="Cellules",
                type="bool",
                default=False,
                help="Trace les cellules autour des points (Voronoï) au lieu des triangles "
                "qui les relient (Delaunay).",
            ),
            ParamSpec(
                name="longest",
                label="Arête max",
                type="float",
                default=40,
                min=0,
                max=500,
                step=1,
                unit="px",
                help="Les arêtes plus longues ne sont pas tracées : les grands triangles des "
                "blancs disparaissent. 0 : toutes.",
            ),
            RELAX.model_copy(update={"default": 6}),
            GAMMA,
            LIGHTEST,
            SEED,
        ],
    ),
    _mesh,
)


# --- relief ----------------------------------------------------------------------------------


def _relief(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    h, w = gray.shape
    spacing, amp = float(v["spacing"]), float(v["amplitude"])
    gamma, smooth = float(v["gamma"]), float(v["smooth"])
    dark = np.clip(1 - gray.astype(np.float64), 0, 1) ** gamma * zone
    if smooth > 0:
        dark = ndimage.gaussian_filter(dark, smooth)
    x = np.arange(w, dtype=np.float64) + 0.5
    horizon = np.full(w, np.inf)
    lines: list[Line] = []
    # from the front (bottom) row to the back: a row hides what the rows before it cover
    for row in np.arange(h - spacing / 2, 0, -spacing):
        y = np.maximum(row - amp * dark[int(row)], 0.0)
        seen = y < horizon - 0.25 if v["hidden"] else np.ones(w, dtype=bool)
        seen &= zone[int(row)]
        horizon = np.minimum(horizon, y)
        lines += [x[a:b] + 1j * y[a:b] for a, b in runs(seen) if b - a >= 2]
    return lines


RELIEF = Generator(
    GeneratorSpec(
        id="relief",
        name="Relief",
        description="Lignes horizontales soulevées par les sombres, comme un paysage "
        "vu de face ; chaque ligne cache ce qui passe derrière les précédentes.",
        params=[
            ParamSpec(
                name="spacing",
                label="Espacement",
                type="float",
                default=6,
                min=1,
                max=100,
                step=0.5,
                unit="px",
                help="Écart entre deux lignes au repos.",
            ),
            ParamSpec(
                name="amplitude",
                label="Hauteur",
                type="float",
                default=25,
                min=0,
                max=400,
                step=1,
                unit="px",
                help="Hauteur d'une ligne dans le noir.",
            ),
            ParamSpec(
                name="smooth",
                label="Douceur",
                type="float",
                default=2,
                min=0,
                max=30,
                step=0.5,
                unit="px",
                help="Flou du relief : à 0, chaque pixel pique ; plus haut, des collines.",
            ),
            ParamSpec(
                name="hidden",
                label="Lignes cachées",
                type="bool",
                default=True,
                help="Efface ce qu'une ligne cache des lignes derrière elle.",
            ),
            GAMMA.model_copy(update={"default": 1.0}),
        ],
    ),
    _relief,
)
