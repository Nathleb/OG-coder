"""The effects of the library that grow (CMP-2): fractal curves and plants of L-systems, trees,
Penrose tilings, phyllotaxis, ridge lines and contour maps."""

from __future__ import annotations

import math

import numpy as np
from numba import njit

from .effect_kit import Effect, P, clip_box, fitted, frame_of, margin_param, seed_of
from .generators import ParamValue, iso_lines
from .model import Line
from .sketch import Sheet, fbm, param

TAU = 2 * math.pi
PHI = (1 + math.sqrt(5)) / 2
MAX_CHARS = 2_000_000  # an L-system stops growing past this length


def _grow(axiom: str, rules: dict[str, str], order: int) -> str:
    """The string after `order` rewritings, or fewer when the next would be too long."""
    table = str.maketrans(rules)
    s = axiom
    for _ in range(order):
        longer = s.translate(table)
        if len(longer) > MAX_CHARS:
            break
        s = longer
    return s


# --- fractal curves --------------------------------------------------------------------------

# name, axiom, rules, angle, the letters that draw, and the order the default detail gives
FRACTAL_CURVES: list[tuple[str, str, dict[str, str], float, str, int]] = [
    ("Hilbert", "A", {"A": "+BF-AFA-FB+", "B": "-AF+BFB+FA-"}, 90, "F", 1),
    ("Peano", "X", {"X": "XFYFX+F+YFXFY-F-XFYFX", "Y": "YFXFY-F-XFYFX+F+YFXFY"}, 90, "F", -1),
    ("Moore", "LFL+F+LFL", {"L": "-RF+LFL+FR-", "R": "+LF-RFR-FL+"}, 90, "F", 0),
    ("Gosper", "A", {"A": "A-B--B+A++AA+B-", "B": "+A-BB--B-A++A+B"}, 60, "AB", -1),
    ("Dragon", "FX", {"X": "X+YF+", "Y": "-FX-Y"}, 90, "F", 7),
    ("Courbe C de Lévy", "F", {"F": "+F--F+"}, 45, "F", 7),
    ("Flocon de Koch", "F--F--F", {"F": "F+F--F+F"}, 60, "F", 0),
    ("Pointe de Sierpiński", "A", {"A": "B-A-B", "B": "A+B+A"}, 60, "AB", 2),
    ("Triangle de Sierpiński", "F-G-G", {"F": "F-G+F+G-F", "G": "GG"}, 120, "FG", 1),
    ("Île de Koch", "F+F+F+F", {"F": "F+F-F-FF+F+F-F"}, 90, "F", -2),
    ("Koch carré", "F+F+F+F", {"F": "F+F-F-F+F"}, 90, "F", -1),
]


def turtle(s: str, angle: float, draws: str) -> Line:
    """The line of a turtle that reads `s` without branches: a drawing letter steps forward,
    + turns left and - right by `angle` degrees. Vectorised: the heading is a running sum."""
    b = np.frombuffer(s.encode("ascii"), dtype=np.uint8)
    turn = (b == ord("+")).astype(np.int64) - (b == ord("-")).astype(np.int64)
    heading = np.cumsum(turn)
    forward = np.isin(b, np.frombuffer(draws.encode("ascii"), dtype=np.uint8))
    steps = np.exp(1j * np.radians(angle) * heading[forward])
    return np.concatenate([[0j], np.cumsum(steps)])


def _round_corners(line: Line) -> Line:
    """One pass of Chaikin's corner cutting: corners become small chamfers."""
    a, b = line[:-1], line[1:]
    out = np.empty(2 * len(a), dtype=complex)
    out[0::2] = 0.75 * a + 0.25 * b
    out[1::2] = 0.25 * a + 0.75 * b
    return np.concatenate([[line[0]], out, [line[-1]]])


def _fractal_curve(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    _, axiom, rules, angle, draws, shift = FRACTAL_CURVES[int(p["curve"]) - 1]
    line = turtle(_grow(axiom, rules, max(int(p["order"]) + shift, 0)), angle, draws)
    if bool(p["rounded"]):
        line = _round_corners(line)
    sheet.lines(fitted([line], frame_of(sheet, float(p["margin"]))))


FRACTAL_CURVE = Effect(
    "fractal_curve",
    "Courbes fractales",
    "Fractales",
    "Une règle de réécriture appliquée encore et encore : des courbes qui remplissent le plan "
    "(Hilbert, Peano, Gosper), le dragon, le flocon de Koch, Sierpiński… d'un seul trait.",
    [
        param("curve", "Courbe", 1, choices=[c[0] for c in FRACTAL_CURVES]),
        param("order", "Détail", 5, 1, 12, 1, help="Chaque cran multiplie les traits."),
        param("rounded", "Coins adoucis", False),
        margin_param(),
    ],
    _fractal_curve,
)


# --- plants ----------------------------------------------------------------------------------

# name, axiom, rules, angle: the plants of "The Algorithmic Beauty of Plants" (Prusinkiewicz
# and Lindenmayer), F a stem, X a bud, [ and ] a branch
PLANTS: list[tuple[str, str, dict[str, str], float]] = [
    ("Herbe", "X", {"X": "F+[[X]-X]-F[-FX]+X", "F": "FF"}, 25.0),
    ("Fougère", "X", {"X": "F-[[X]+X]+F[+FX]-X", "F": "FF"}, 22.5),
    ("Buisson", "F", {"F": "FF+[+F-F-F]-[-F+F+F]"}, 22.5),
    ("Arbuste", "X", {"X": "F[+X][-X]FX", "F": "FF"}, 25.7),
    ("Algue", "F", {"F": "F[+F]F[-F]F"}, 25.7),
    ("Rameau", "X", {"X": "F[+X]F[-X]+X", "F": "FF"}, 20.0),
]


@njit(cache=True)
def _branched(codes: np.ndarray, a: float, noise: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The turtle with branches over the ASCII codes of its string: the points of its lines
    one after the other, and where each line ends."""
    pts = np.empty(len(codes) + 1, dtype=np.complex128)  # each letter adds a point at most
    ends = np.empty(len(codes) + 1, dtype=np.int64)
    stack_pos = np.empty(len(codes), dtype=np.complex128)
    stack_heading = np.empty(len(codes))
    pos, heading = 0j, -math.pi / 2  # growing up the page
    pts[0] = pos
    k, first, lines, depth, turn = 1, 0, 0, 0, 0
    for ch in codes:
        if ch == 70:  # F
            pos += complex(math.cos(heading), math.sin(heading))
            pts[k] = pos
            k += 1
        elif ch == 43:  # +
            heading -= a * (1 + noise[turn])
            turn += 1
        elif ch == 45:  # -
            heading += a * (1 + noise[turn])
            turn += 1
        elif ch == 91:  # [
            stack_pos[depth] = pos
            stack_heading[depth] = heading
            depth += 1
        elif ch == 93 and depth > 0:  # ]
            if k - first >= 2:  # the line so far is kept, else dropped
                ends[lines] = k
                lines += 1
            else:
                k = first
            depth -= 1
            pos, heading = stack_pos[depth], stack_heading[depth]
            first = k
            pts[k] = pos
            k += 1
    if k - first >= 2:
        ends[lines] = k
        lines += 1
    return pts, ends[:lines]


def branched_turtle(
    codes: np.ndarray, angle: float, jitter: float, rng: np.random.Generator
) -> tuple[np.ndarray, np.ndarray]:
    """The lines of a turtle with branches over the ASCII codes of its string: [ keeps its
    place and heading, ] goes back to them and starts a new line; each turn varies by up to
    `jitter` of the angle. Their points one after the other, and where each line ends: each
    starts where the one before it ended."""
    turns = int(np.count_nonzero((codes == ord("+")) | (codes == ord("-"))))
    pts, ends = _branched(codes, math.radians(angle), rng.uniform(-jitter, jitter, turns + 1))
    return pts[: ends[-1] if len(ends) else 0], ends


def _plants(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    _, axiom, rules, angle = PLANTS[int(p["plant"]) - 1]
    codes = np.frombuffer(_grow(axiom, rules, int(p["order"])).encode("ascii"), dtype=np.uint8)
    x0, y0, x1, y1 = frame_of(sheet, float(p["margin"]))
    count = int(p["count"])
    width = (x1 - x0) / count
    out: list[Line] = []
    for k in range(count):
        pts, ends = branched_turtle(codes, angle, float(p["jitter"]), rng)
        if not len(ends):
            continue
        lean = np.exp(1j * math.radians(float(p["lean"]) + rng.uniform(-1, 1) * 8 * (count > 1)))
        pts = pts * lean
        tall = (y1 - y0) * (rng.uniform(0.65, 1.0) if count > 1 else 1.0)
        bx0, bx1, by0, by1 = pts.real.min(), pts.real.max(), pts.imag.min(), pts.imag.max()
        scale = min(
            tall / max(by1 - by0, 1e-9), width * (1.6 if count > 1 else 1) / max(bx1 - bx0, 1e-9)
        )
        foot = complex(x0 + width * (k + 0.5), y1)  # the root at the bottom of its column
        out += np.split(foot + (pts - complex(0, by1)) * scale, ends[:-1])
    sheet.lines(clip_box(out, (x0, y0, x1, y1)))


PLANT = Effect(
    "plants",
    "Plantes",
    "Nature",
    "Des herbes, fougères et buissons qui poussent par réécriture, chaque branche portant la "
    "plante en petit ; seuls ou en prairie.",
    [
        param("plant", "Plante", 1, choices=[c[0] for c in PLANTS]),
        param("order", "Âge", 5, 1, 8, 1, help="Chaque cran ajoute une génération de branches."),
        param("count", "Plantes", 1, 1, 12, 1),
        param("jitter", "Irrégularité", 0.15, 0, 1, 0.01, help="Variation des angles."),
        param("lean", "Inclinaison", 0.0, -45, 45, 1, "°"),
        margin_param(),
    ],
    _plants,
)


# --- fractal tree ----------------------------------------------------------------------------


def _tree(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    depth, forks = int(p["order"]), int(p["branches"])
    spread, ratio = math.radians(float(p["angle"])), float(p["ratio"])
    jitter, wind = float(p["jitter"]), math.radians(float(p["wind"]))
    pos = np.zeros(1, complex)
    heading = np.full(1, -math.pi / 2)
    length = np.ones(1)
    segments = []
    for level in range(depth):
        tip = pos + length * np.exp(1j * heading)
        segments.append(np.column_stack([pos, tip]))
        if level == depth - 1 or len(pos) * forks > 200_000:
            break
        k = np.arange(forks) - (forks - 1) / 2
        n = len(pos)
        heading = (heading[:, None] + spread * k[None, :] + wind).ravel()
        heading += rng.normal(0, jitter * spread, n * forks)
        length = np.repeat(length * ratio, forks) * (
            1 + rng.normal(0, jitter * 0.4, n * forks)
        ).clip(0.3)
        pos = np.repeat(tip, forks)
    lines = [seg for block in segments for seg in block]
    sheet.lines(fitted(lines, frame_of(sheet, float(p["margin"]))))


TREE = Effect(
    "tree",
    "Arbre fractal",
    "Nature",
    "Un tronc qui se divise en branches, qui se divisent à leur tour, plus courtes à chaque "
    "fois, jusqu'aux brindilles.",
    [
        param("order", "Niveaux", 11, 2, 18, 1),
        param("branches", "Branches", 2, 2, 5, 1),
        param("angle", "Ouverture", 25.0, 2, 90, 0.5, "°"),
        param("ratio", "Raccourcissement", 0.75, 0.4, 0.95, 0.01),
        param("jitter", "Irrégularité", 0.25, 0, 1, 0.01),
        param("wind", "Vent", 0.0, -20, 20, 0.5, "°", "Penche chaque niveau un peu plus."),
        margin_param(),
    ],
    _tree,
)


# --- Penrose tilings -------------------------------------------------------------------------

TILINGS = ["Losanges", "Cerfs-volants et fléchettes"]


def _penrose_triangles(kites: bool, depth: int) -> list[tuple[int, complex, complex, complex]]:
    """Robinson triangles from a sun of ten about 0, subdivided `depth` times: the halves of
    the rhombs (P3) or of the kites and darts (P2)."""
    tris = []
    for i in range(10):
        b = np.exp(1j * (2 * i - 1) * math.pi / 10)
        c = np.exp(1j * (2 * i + 1) * math.pi / 10)
        if i % 2 == 0:
            b, c = c, b
        # the rules of the kites take the apex in the middle, those of the rhombs first
        tris.append((0, complex(b), 0j, complex(c)) if kites else (0, 0j, complex(b), complex(c)))
    for _ in range(depth):
        nxt = []
        for color, a, b, c in tris:
            if kites:
                if color == 0:
                    q = a + (b - a) / PHI
                    r = b + (c - b) / PHI
                    nxt += [(1, r, q, b), (0, q, a, r), (0, c, a, r)]
                else:
                    pt = c + (a - c) / PHI
                    nxt += [(1, b, pt, a), (0, pt, c, b)]
            elif color == 0:
                pt = a + (b - a) / PHI
                nxt += [(0, c, pt, b), (1, pt, c, a)]
            else:
                q = b + (a - b) / PHI
                r = b + (c - b) / PHI
                nxt += [(1, r, c, a), (1, q, r, b), (0, r, q, a)]
        tris = nxt
    return tris


def _penrose(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    kites = int(p["tiling"]) == 2
    tris = _penrose_triangles(kites, int(p["order"]))
    # the two sides of each triangle that are sides of its tile, the third splitting the tile
    seen: dict[tuple[int, int, int, int], Line] = {}
    for _, a, b, c in tris:
        for u, v in ((c, a), (a, b)):
            key_u = (round(u.real * 1e6), round(u.imag * 1e6))
            key_v = (round(v.real * 1e6), round(v.imag * 1e6))
            key = (*min(key_u, key_v), *max(key_u, key_v))
            seen.setdefault(key, np.array([u, v]))
    centre = complex((x0 + x1) / 2, (y0 + y1) / 2)
    if int(p["frame"]) == 1:  # the sun larger than the frame, cut at its edges
        # a decagon of radius 1, its sides cos 18° from its centre: they pass the corners
        scale = math.hypot(x1 - x0, y1 - y0) / 2 / math.cos(math.pi / 10)
        lines = [centre + seg * scale for seg in seen.values()]
        sheet.lines(clip_box(lines, frame))
    else:
        sheet.lines(fitted(list(seen.values()), frame, keep=(-1, -1, 1, 1)))


PENROSE = Effect(
    "penrose",
    "Pavage de Penrose",
    "Fractales",
    "Deux tuiles qui couvrent le plan sans jamais se répéter, avec partout des étoiles à cinq "
    "branches : losanges, ou cerfs-volants et fléchettes.",
    [
        param("tiling", "Tuiles", 1, choices=TILINGS),
        param("order", "Subdivisions", 6, 1, 10, 1, help="Plus : des tuiles plus petites."),
        param("frame", "Cadre", 1, choices=["Remplit la feuille", "Rosace entière"]),
        margin_param(),
    ],
    _penrose,
)


# --- phyllotaxis -----------------------------------------------------------------------------

PHYLLO = ["Cercles", "Spirales", "Pétales"]


def _fibonacci_below(n: float) -> tuple[int, int]:
    a, b = 1, 2
    while b <= n:
        a, b = b, a + b
    return a, b


def _phyllotaxis(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    n = int(p["count"])
    golden = math.radians(float(p["angle"]))
    k = np.arange(1, n + 1)
    r = np.sqrt(k / n)
    z = r * np.exp(1j * k * golden)
    mode = int(p["mode"])
    lines: list[Line] = []
    gap = 1 / math.sqrt(n)  # about the distance between neighbours, in the unit disc
    size = float(p["size"])
    if mode == 1:
        t = np.exp(1j * np.linspace(0, TAU, 25))
        grow = (0.3 + 0.7 * r) if bool(p["grow"]) else np.ones(n)
        lines = [c + 0.5 * gap * size * g * t for c, g in zip(z, grow, strict=True)]
    elif mode == 2:  # the two families of spirals a botanist counts: Fibonacci neighbours
        f1, f2 = _fibonacci_below(math.sqrt(n) * float(p["size"]))
        for step in (f1, f2):
            for s in range(step):
                chain = z[s::step]
                if len(chain) >= 2:
                    lines.append(chain)
    else:
        t = np.linspace(0, TAU, 33)
        petal = np.cos(t) * 0.9 + 1j * np.sin(t) * 0.35  # an ellipse along the radius
        grow = (0.3 + 0.7 * r) if bool(p["grow"]) else np.ones(n)
        for c, g in zip(z, grow, strict=True):
            lines.append(c + petal * gap * size * g * np.exp(1j * np.angle(c)))
    sheet.lines(fitted(lines, frame_of(sheet, float(p["margin"]))))


PHYLLOTAXIS = Effect(
    "phyllotaxis",
    "Phyllotaxie",
    "Nature",
    "Des graines placées chacune à l'angle d'or de la précédente, comme au cœur d'un tournesol : "
    "des spirales apparaissent, en nombres de Fibonacci.",
    [
        param("count", "Graines", 1500, 50, 20000, 10),
        param("angle", "Angle", 137.508, 130, 145, 0.001, "°", "137,508 : l'angle d'or."),
        param("mode", "Tracé", 1, choices=PHYLLO),
        param("size", "Taille", 0.9, 0.2, 3, 0.05, help="Spirales : choisit les familles."),
        param("grow", "Grossit vers le bord", True),
        margin_param(),
    ],
    _phyllotaxis,
)


# --- ridge lines -----------------------------------------------------------------------------

RELIEFS = ["Pics au centre", "Bruit", "Image de la couche"]


def visible_runs(rows: list[np.ndarray], xs: np.ndarray) -> list[Line]:
    """Rows of heights (page Y, front row first), each hiding what lies behind it: a later
    row shows only where it rises above all those before."""
    horizon = np.full(len(xs), np.inf)
    out: list[Line] = []
    for ys in rows:
        seen = ys < horizon - 0.2
        horizon = np.minimum(horizon, ys)
        edges = np.flatnonzero(np.diff(np.concatenate([[0], seen.astype(np.int8), [0]])))
        for a, b in zip(edges[0::2], edges[1::2], strict=True):
            if b - a >= 2:
                out.append(xs[a:b] + 1j * ys[a:b])
    return out


def _ridges(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = frame_of(sheet, float(p["margin"]))
    count = int(p["count"])
    # the back row's peaks stay in the frame, with room left for the rows to stack
    amp = min(float(p["amplitude"]), 0.75 * (y1 - y0))
    xs = np.linspace(x0, x1, max(int((x1 - x0) / 0.5), 2))
    u = (xs - x0) / (x1 - x0)
    base = np.linspace(y1, y0 + amp, count)  # the front row first
    kind = int(p["relief"])
    seed = seed_of(rng)
    width = float(p["width"])
    rows = []
    for k, y in enumerate(base):
        if kind == 3:
            h = 1 - sheet.gray(xs, np.full_like(xs, y - amp / 2))
        elif kind == 2:
            h = (fbm(u * 6, k * 0.12, octaves=4, seed=seed) + 1) / 2
        else:
            env = np.exp(-(((u - 0.5) / width) ** 2) * 4)
            h = 0.04 * (fbm(u * 30, k * 0.7, octaves=2, seed=seed) + 1)
            for _ in range(4):
                c, w = rng.uniform(0.5 - width / 2, 0.5 + width / 2), rng.uniform(0.01, 0.05)
                h = h + rng.uniform(0.2, 1.0) * np.exp(-(((u - c) / w) ** 2))
            h = h * (0.15 + 0.85 * env)
            h = h / max(float(h.max()), 1e-9) * rng.uniform(0.5, 1.0)
        rows.append(y - amp * h)
    sheet.lines(visible_runs(rows, xs))


RIDGES = Effect(
    "ridges",
    "Lignes de crête",
    "Nature",
    "Des lignes empilées, soulevées par des pics, chacune cachant celles de derrière : comme le "
    "relevé d'un pulsar ou une chaîne de montagnes.",
    [
        param("relief", "Relief", 1, choices=RELIEFS),
        param("count", "Lignes", 60, 5, 300, 1),
        param("amplitude", "Hauteur", 30.0, 2, 150, 1, "mm"),
        param("width", "Largeur des pics", 0.5, 0.1, 1, 0.01, help="Pics au centre."),
        margin_param(),
    ],
    _ridges,
)


# --- contour map -----------------------------------------------------------------------------


def _topography(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    res = 0.75
    cols, rows = max(int((x1 - x0) / res), 2), max(int((y1 - y0) / res), 2)
    scale = float(p["scale"])
    gx = (np.arange(cols) * res)[None, :] / scale
    gy = (np.arange(rows) * res)[:, None] / scale
    seed = seed_of(rng) % 10_000
    octaves = int(p["octaves"])
    warp = float(p["warp"])
    if warp > 0:  # the ground folded by another noise: ridges and valleys
        wx = fbm(gx + 3.1, gy + 7.7, octaves=3, seed=seed + 1)
        wy = fbm(gx - 5.3, gy + 1.9, octaves=3, seed=seed + 2)
        gx, gy = gx + warp * wx, gy + warp * wy
    h = fbm(gx, gy, octaves=octaves, seed=seed)
    if int(p["shape"]) == 2:  # an island: the ground sinks toward the edges
        u = np.linspace(-1, 1, cols)[None, :]
        v = np.linspace(-1, 1, rows)[:, None]
        h = 0.5 + 0.5 * h / max(float(np.abs(h).max()), 1e-9) - 0.7 * (u**2 + v**2)
    low, high = np.percentile(h, [2, 98]) if int(p["shape"]) == 1 else (0.0, float(h.max()))
    levels = np.linspace(low, high, int(p["levels"]) + 2)[1:-1]
    found = iso_lines(h, levels, offset=0.0)
    lines = [x0 + ln.real * res + 1j * (y0 + ln.imag * res) for ln in found]
    sheet.lines(clip_box(lines, frame))


TOPOGRAPHY = Effect(
    "topography",
    "Carte topographique",
    "Nature",
    "Les courbes de niveau d'un terrain imaginaire, collines et vallons, ou une île qui sort de "
    "la mer.",
    [
        param("shape", "Terrain", 1, choices=["Collines", "Île"]),
        param("levels", "Courbes", 18, 3, 120, 1),
        param("scale", "Taille du relief", 120.0, 10, 400, 1, "mm"),
        param("octaves", "Détail", 4, 1, 8, 1),
        param("warp", "Plissement", 0.3, 0, 3, 0.05),
        margin_param(),
    ],
    _topography,
)


NATURE = [FRACTAL_CURVE, PENROSE, PLANT, TREE, PHYLLOTAXIS, RIDGES, TOPOGRAPHY]
QUICK: dict[str, dict[str, ParamValue]] = {
    "fractal_curve": {"order": 3},
    "plants": {"order": 3},
    "tree": {"order": 6},
    "penrose": {"order": 3},
}
