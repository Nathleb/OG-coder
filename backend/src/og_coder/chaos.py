"""The effects of chaos and simulation in the library (CMP-2): each computes a grey on a grid
of the sheet (a density of points, an escape time, an exponent, a trail) and draws it with
the style the user chose, like the strange attractor. The hot loops are numba kernels,
called in batches so that a cancel stops them between two (ARC-3)."""

from __future__ import annotations

import math

import numpy as np
from numba import njit, prange

from .effect_kit import (
    Effect,
    Frame,
    P,
    density_gray,
    frame_of,
    grid_over,
    margin_param,
    render_style,
    seed_of,
    style_params,
)
from .generators import ParamValue
from .sketch import STYLES, Sheet, param

STEP = 0.4  # mm, a cell of the density grids
BATCH = 500_000  # points of one kernel call: a cancel waits for one batch at most
FLOOR = 0.3  # of the density's scale: below, a cell is white
FLOOR_HELP = "Plus haut : la poussière de points autour de la figure disparaît."
DASHES = STYLES.index("Tirets") + 1
STIPPLE = STYLES.index("Pointillisme") + 1
FLOW = STYLES.index("Lignes de flux") + 1
LEVELS = STYLES.index("Courbes de niveau") + 1


def _centred_grid(
    sheet: Sheet, margin: float, span_x: float, span_y: float
) -> tuple[Frame, int, int, np.ndarray]:
    """A grid of STEP over the frame, and the box of the plane it shows: the box of
    `span_x` by `span_y` around 0, widened along one side to the frame's proportions."""
    frame = frame_of(sheet, margin)
    cols, rows = grid_over(frame, STEP)
    k = min(cols / span_x, rows / span_y)
    half_x, half_y = cols / k / 2, rows / k / 2
    return frame, cols, rows, np.array([-half_x, -half_y, half_x, half_y])


# --- fractal flames --------------------------------------------------------------------------

VARIATIONS = [
    "Mélange",
    "Linéaire",
    "Sinusoïdale",
    "Sphérique",
    "Tourbillon",
    "Fer à cheval",
    "Polaire",
    "Mouchoir",
    "Cœur",
    "Disque",
    "Spirale",
    "Hyperbolique",
    "Diamant",
]


@njit(cache=True, inline="always")
def _variation(v: int, x: float, y: float) -> tuple[float, float]:
    r2 = x * x + y * y + 1e-12
    r = math.sqrt(r2)
    t = math.atan2(x, y)
    if v == 1:
        return x, y
    if v == 2:
        return math.sin(x), math.sin(y)
    if v == 3:
        return x / r2, y / r2
    if v == 4:
        s, c = math.sin(r2), math.cos(r2)
        return x * s - y * c, x * c + y * s
    if v == 5:
        return (x - y) * (x + y) / r, 2.0 * x * y / r
    if v == 6:
        return t / math.pi, r - 1.0
    if v == 7:
        return r * math.sin(t + r), r * math.cos(t - r)
    if v == 8:
        return r * math.sin(t * r), -r * math.cos(t * r)
    if v == 9:
        return t / math.pi * math.sin(math.pi * r), t / math.pi * math.cos(math.pi * r)
    if v == 10:
        return (math.cos(t) + math.sin(r)) / r, (math.sin(t) - math.cos(r)) / r
    if v == 11:
        return math.sin(t) / r, r * math.cos(t)
    return math.sin(t) * math.cos(r), math.cos(t) * math.sin(r)


@njit(cache=True)
def _flame(
    maps: np.ndarray,
    cum: np.ndarray,
    kinds: np.ndarray,
    sym: int,
    count: int,
    frame: np.ndarray,
    hist: np.ndarray,
    at: np.ndarray,
    seed: int,
) -> None:
    """The chaos game of a fractal flame: `count` points added to `hist` over `frame`, from
    `at`, where it leaves the orbit. Each map is affine then bent by its variation; with a
    symmetry, each point also turns by a random multiple of a turn over `sym`."""
    np.random.seed(seed)
    h, w = hist.shape
    sx = w / (frame[2] - frame[0])
    sy = h / (frame[3] - frame[1])
    x, y = at[0], at[1]
    n = len(cum)
    for i in range(count):
        u = np.random.random()
        j = 0
        while j < n - 1 and u > cum[j]:
            j += 1
        a = maps[j]
        px = a[0] * x + a[1] * y + a[2]
        py = a[3] * x + a[4] * y + a[5]
        x, y = _variation(kinds[j], px, py)
        if sym > 1:
            ang = 2.0 * math.pi * np.random.randint(0, sym) / sym
            c, s = math.cos(ang), math.sin(ang)
            x, y = c * x - s * y, s * x + c * y
        if not (math.isfinite(x) and math.isfinite(y)) or abs(x) > 1e6 or abs(y) > 1e6:
            x, y = np.random.random() - 0.5, np.random.random() - 0.5
            continue
        if i < 20:
            continue
        col = int((x - frame[0]) * sx)
        row = int((y - frame[1]) * sy)
        if 0 <= col < w and 0 <= row < h:
            hist[row, col] += 1.0
    at[0], at[1] = x, y


def _flame_maps(p: P, pick: np.random.Generator) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    count = int(p["maps"])
    maps = pick.uniform(-1.0, 1.0, (count, 6))
    weights = pick.uniform(0.2, 1.0, count)
    variation = int(p["variation"]) - 1  # 0: a mix, else the variation for every map
    kinds = (
        pick.integers(1, len(VARIATIONS), count)
        if variation == 0
        else np.full(count, variation, dtype=np.int64)
    )
    return maps, np.cumsum(weights) / weights.sum(), kinds.astype(np.int64)


def _flame_draw(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    sym = int(p["symmetry"])
    pick = np.random.default_rng([int(p["shape"]), seed_of(rng)])
    probe = np.zeros((64, 64))
    wide = np.array([-4.0, -4.0, 4.0, 4.0])
    for _ in range(40):  # a set of maps whose points spread, not a dot or a line
        maps, cum, kinds = _flame_maps(p, pick)
        probe[:] = 0
        _flame(maps, cum, kinds, sym, 30_000, wide, probe, np.array([0.1, 0.1]), 1)
        if (probe > 0).mean() > 0.06:
            break
    ys_, xs_ = np.nonzero(probe)
    weight = probe[ys_, xs_]
    span = []  # the box holding most of the points, in the plane
    for idx in (xs_, ys_) if len(weight) else ():
        coord = wide[0] + (idx + 0.5) * (wide[2] - wide[0]) / 64
        order = np.argsort(coord)
        c, cw = coord[order], np.cumsum(weight[order]) / weight.sum()
        span.append((c[np.searchsorted(cw, 0.005)], c[min(np.searchsorted(cw, 0.995), len(c) - 1)]))
    (lx, hx), (ly, hy) = span or [(-2.0, 2.0), (-2.0, 2.0)]  # no draw left the probe empty
    frame = frame_of(sheet, float(p["margin"]))
    cols, rows = grid_over(frame, STEP)
    k = min(cols / max(hx - lx, 1e-6), rows / max(hy - ly, 1e-6))
    cx, cy = (lx + hx) / 2, (ly + hy) / 2
    box = np.array([cx - cols / k / 2, cy - rows / k / 2, cx + cols / k / 2, cy + rows / k / 2])
    hist = np.zeros((rows, cols))
    at = np.array([0.1, 0.1])
    left, batch = int(float(p["points"]) * 1e6), 0
    while left > 0:
        n = min(BATCH, left)
        _flame(maps, cum, kinds, sym, n, box, hist, at, seed_of(rng) + batch)
        left -= n
        batch += 1
    gray = density_gray(hist, float(p["gamma"]), float(p["floor"]))
    render_style(sheet, gray, STEP, frame[:2], p)


FLAME = Effect(
    "flame",
    "Flamme fractale",
    "Chaos",
    "Des transformations tirées au hasard, appliquées des millions de fois à un point : leur "
    "densité dessine des voiles et des volutes, tracés par un rendu.",
    [
        param("maps", "Transformations", 3, 2, 6, 1, help="Plus : une forme plus touffue."),
        param(
            "variation", "Courbure", 1, choices=VARIATIONS, help="Mélange : une par transformation."
        ),
        param("symmetry", "Symétrie", 1, 1, 12, 1, help="Copies tournées autour du centre."),
        param("shape", "Forme", 1, 1, 999, help="Change les transformations, comme la graine."),
        param("points", "Points", 3.0, 0.2, 30, 0.2, "M"),
        param(
            "gamma", "Gamma", 0.6, 0.1, 3, 0.05, help="Plus bas : les voiles faibles ressortent."
        ),
        param("floor", "Seuil", FLOOR, 0.0, 0.9, 0.05, help=FLOOR_HELP),
        *style_params(DASHES),
        margin_param(),
    ],
    _flame_draw,
)


# --- Buddhabrot ------------------------------------------------------------------------------


@njit(cache=True)
def _buddhabrot(
    count: int, low: int, high: int, frame: np.ndarray, hist: np.ndarray, seed: int, turn: bool
) -> None:
    """Orbits of `count` random points c of the plane under z -> z^2 + c: those that escape
    after `low` to `high` steps are added to `hist` over `frame`, mirrored across the real
    axis. Across the grid is Re and down it Im; turned, across is Im and down Re."""
    np.random.seed(seed)
    h, w = hist.shape
    sx = w / (frame[2] - frame[0])
    sy = h / (frame[3] - frame[1])
    orbit_x = np.empty(high)
    orbit_y = np.empty(high)
    for _ in range(count):
        cr = np.random.random() * 3.0 - 2.0
        ci = np.random.random() * 3.0 - 1.5
        q = (cr - 0.25) ** 2 + ci * ci  # the main cardioid and bulb never escape: skipped
        if q * (q + cr - 0.25) < 0.25 * ci * ci or (cr + 1.0) ** 2 + ci * ci < 0.0625:
            continue
        zr = zi = 0.0
        n = 0
        while n < high and zr * zr + zi * zi < 4.0:
            zr, zi = zr * zr - zi * zi + cr, 2.0 * zr * zi + ci
            orbit_x[n] = zr
            orbit_y[n] = zi
            n += 1
        if n >= high or n < low:
            continue
        for k in range(n):
            for im in (orbit_y[k], -orbit_y[k]):
                u, v = (im, orbit_x[k]) if turn else (orbit_x[k], im)
                col = int((u - frame[0]) * sx)
                row = int((v - frame[1]) * sy)
                if 0 <= col < w and 0 <= row < h:
                    hist[row, col] += 1.0


def _buddhabrot_draw(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    turn = int(p["orientation"]) == 1  # upright: the tip of the antenna, Re -2, at the top
    span_x, span_y = (2.6, 3.0) if turn else (3.0, 2.6)
    frame, cols, rows, box = _centred_grid(sheet, float(p["margin"]), span_x, span_y)
    box += [0, -0.45, 0, -0.45] if turn else [-0.45, 0, -0.45, 0]  # the figure's centre
    hist = np.zeros((rows, cols))
    high = int(p["iterations"])
    low = min(int(p["low"]), high - 1)
    left, batch = int(float(p["points"]) * 1e6), 0
    while left > 0:
        n = min(BATCH // 4, left)
        _buddhabrot(n, low, high, box, hist, seed_of(rng) + batch, turn)
        left -= n
        batch += 1
    gray = density_gray(hist, float(p["gamma"]), float(p["floor"]))
    render_style(sheet, gray, STEP, frame[:2], p)


BUDDHABROT = Effect(
    "buddhabrot",
    "Buddhabrot",
    "Chaos",
    "Les trajectoires des points qui s'échappent de l'ensemble de Mandelbrot : leur densité "
    "dessine une silhouette fantomatique.",
    [
        param("orientation", "Sens", 1, choices=["Debout", "Couché"]),
        param(
            "iterations", "Itérations max", 200, 20, 3000, 10, help="Plus : des détails plus fins."
        ),
        param("low", "Itérations min", 20, 0, 1000, 5, help="Plus : seules les longues orbites."),
        param("points", "Points", 1.5, 0.2, 20, 0.1, "M", "Points tirés au hasard dans le plan."),
        param("gamma", "Gamma", 2.5, 0.1, 4, 0.05, help="Plus haut : seuls les filaments denses."),
        param("floor", "Seuil", 0.4, 0.0, 0.9, 0.05, help=FLOOR_HELP),
        *style_params(STIPPLE),
        margin_param(),
    ],
    _buddhabrot_draw,
)


# --- bifurcation -----------------------------------------------------------------------------


def _rates(lo: float, hi: float) -> tuple[float, float]:
    """A range of rates of the logistic map, at least 0.01 wide and never past 4, where x
    leaves [0, 1] and the orbit runs off to infinity."""
    lo, hi = sorted((lo, hi))
    hi = min(max(hi, lo + 0.01), 4.0)
    return min(lo, hi - 0.01), hi


@njit(cache=True, parallel=True)
def _bifurcation(r0: float, r1: float, count: int, hist: np.ndarray) -> None:
    """The logistic map x -> r x (1 - x) for one r per column: after 500 steps, `count`
    values of x added down the column (x = 1 at the top)."""
    h, w = hist.shape
    for col in prange(w):
        r = r0 + (r1 - r0) * (col + 0.5) / w
        x = 0.5
        for _ in range(500):
            x = r * x * (1.0 - x)
        for _ in range(count):
            x = r * x * (1.0 - x)
            row = int((1.0 - x) * h)
            if 0 <= row < h:
                hist[row, col] += 1.0


def _bifurcation_draw(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    cols, rows = grid_over(frame, STEP)
    r0, r1 = _rates(float(p["r_min"]), float(p["r_max"]))
    hist = np.zeros((rows, cols))
    _bifurcation(r0, r1, int(p["iterations"]), hist)
    render_style(sheet, density_gray(hist, float(p["gamma"])), STEP, frame[:2], p)


BIFURCATION = Effect(
    "bifurcation",
    "Bifurcation",
    "Chaos",
    "La suite logistique : en allant vers la droite, un équilibre se dédouble, encore et "
    "encore, puis devient chaos, traversé de fenêtres d'ordre.",
    [
        param("r_min", "Début", 3.4, 1.0, 4.0, 0.01, help="Taux de croissance à gauche."),
        param("r_max", "Fin", 4.0, 1.0, 4.0, 0.01),
        param("iterations", "Valeurs par colonne", 800, 50, 10000, 50),
        param("gamma", "Gamma", 0.6, 0.1, 3, 0.05),
        *style_params(STIPPLE),
        margin_param(),
    ],
    _bifurcation_draw,
)


# --- Lyapunov fractal ------------------------------------------------------------------------


@njit(cache=True, parallel=True)
def _lyapunov(
    seq: np.ndarray, box: np.ndarray, steps: int, out: np.ndarray, first: int, height: int
) -> None:
    """The Lyapunov exponent of the logistic map whose rate follows the sequence `seq` (0 a,
    1 b), for (a, b) over `box` (a across, b up), on the rows of `out`, rows `first` on of a
    grid of `height` rows: each band gets the very rates of the whole grid."""
    h, w = out.shape
    n = len(seq)
    for row in prange(h):
        b = box[3] - (box[3] - box[1]) * (first + row + 0.5) / height
        for col in range(w):
            a = box[0] + (box[2] - box[0]) * (col + 0.5) / w
            x = 0.5
            for k in range(100):
                r = a if seq[k % n] == 0 else b
                x = r * x * (1.0 - x)
            total = 0.0
            for k in range(steps):
                r = a if seq[k % n] == 0 else b
                x = r * x * (1.0 - x)
                total += math.log(max(abs(r * (1.0 - 2.0 * x)), 1e-12))
            out[row, col] = total / steps


def _lyapunov_draw(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    step = 0.5
    cols, rows = grid_over(frame, step)
    text = "".join(ch for ch in str(p["sequence"]).upper() if ch in "AB") or "AB"
    seq = np.array([0 if ch == "A" else 1 for ch in text], dtype=np.int64)
    a0, a1 = _rates(float(p["a_min"]), float(p["a_max"]))
    b0, b1 = _rates(float(p["b_min"]), float(p["b_max"]))
    steps = int(p["iterations"])
    out = np.zeros((rows, cols))
    # in bands of rows, each a fraction of a second, so that a cancel is not kept waiting
    band = max(16, rows * 200 // steps)
    box = np.array([a0, b0, a1, b1])
    for top in range(0, rows, band):
        _lyapunov(seq, box, steps, out[top : top + band], top, rows)
    # order (exponent below 0) in greys that darken toward the most stable; chaos white
    stable = np.clip(-out, 0, None)
    gray = 1.0 - (stable / max(float(np.percentile(stable, 99)), 1e-9)).clip(0, 1) ** float(
        p["gamma"]
    )
    render_style(sheet, gray, step, frame[:2], p)


LYAPUNOV = Effect(
    "lyapunov",
    "Fractale de Lyapunov",
    "Fractales",
    "La suite logistique dont le taux alterne entre deux valeurs selon une séquence de A et "
    "de B : l'ordre en gris, le chaos en blanc, des formes comme des coquillages.",
    [
        param(
            "sequence", "Séquence", "BBBBBBAAAAAA", help="Des A et des B : AB, AABAB, BBBBBBAAAAAA…"
        ),
        param("a_min", "A de", 2.5, 0.0, 4.0, 0.01),
        param("a_max", "A à", 3.4, 0.0, 4.0, 0.01),
        param("b_min", "B de", 3.4, 0.0, 4.0, 0.01),
        param("b_max", "B à", 4.0, 0.0, 4.0, 0.01),
        param("iterations", "Itérations", 200, 20, 2000, 10),
        param("gamma", "Gamma", 0.7, 0.1, 3, 0.05),
        *style_params(LEVELS),
        margin_param(),
    ],
    _lyapunov_draw,
)


# --- Mandelbrot and Julia --------------------------------------------------------------------


@njit(cache=True, parallel=True)
def _escape(box: np.ndarray, julia: bool, jr: float, ji: float, high: int, out: np.ndarray) -> None:
    """The smooth escape time of each cell of `box` (Re across, Im up) under z -> z^2 + c;
    `high` for the points that stay."""
    h, w = out.shape
    for row in prange(h):
        y = box[3] - (box[3] - box[1]) * (row + 0.5) / h
        for col in range(w):
            x = box[0] + (box[2] - box[0]) * (col + 0.5) / w
            zr, zi, cr, ci = (x, y, jr, ji) if julia else (0.0, 0.0, x, y)
            n = 0
            while n < high and zr * zr + zi * zi < 256.0:
                zr, zi = zr * zr - zi * zi + cr, 2.0 * zr * zi + ci
                n += 1
            if n >= high:
                out[row, col] = high
            else:
                out[row, col] = (
                    n + 1 - math.log(math.log(math.sqrt(zr * zr + zi * zi))) / math.log(2.0)
                )


def _escape_draw(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    julia = int(p["set"]) == 2
    zoom = 2.0 ** float(p["zoom"])
    frame = frame_of(sheet, float(p["margin"]))
    step = 0.5
    cols, rows = grid_over(frame, step)
    k = min(cols, rows) / (3.0 / zoom)
    cx, cy = (0.0, 0.0) if julia else (float(p["x"]), float(p["y"]))  # a Julia set: centred
    box = np.array([cx - cols / k / 2, cy - rows / k / 2, cx + cols / k / 2, cy + rows / k / 2])
    high = int(p["iterations"])
    out = np.zeros((rows, cols))
    _escape(box, julia, float(p["c_re"]), float(p["c_im"]), high, out)
    inside = out >= high
    bands = int(p["bands"])
    t = out / high
    if bands > 0:  # rings of escape time, light and dark in turn
        gray = 0.5 + 0.5 * np.cos(2 * np.pi * np.log1p(out) * bands / np.log1p(high))
    else:
        gray = 1.0 - np.sqrt(np.clip(t, 0, 1))
    gray = np.where(inside, 0.0 if bool(p["fill"]) else 1.0, gray)
    render_style(sheet, gray, step, frame[:2], p)


ESCAPE = Effect(
    "escape",
    "Mandelbrot et Julia",
    "Fractales",
    "Le temps que met chaque point à s'échapper sous z² + c, en dégradé ou en anneaux, l'ensemble "
    "lui-même plein ou vide.",
    [
        param("set", "Ensemble", 1, choices=["Mandelbrot", "Julia"]),
        param("x", "Centre x", -0.6, -2.5, 1.5, 0.001, help="Mandelbrot : où regarder."),
        param("y", "Centre y", 0.0, -1.5, 1.5, 0.001),
        param("zoom", "Zoom", 0.0, 0.0, 16.0, 0.1, help="Chaque point de plus double le zoom."),
        param("c_re", "c réel", -0.8, -2.0, 2.0, 0.001, help="Julia : la forme."),
        param("c_im", "c imaginaire", 0.156, -2.0, 2.0, 0.001),
        param("iterations", "Itérations", 200, 20, 3000, 10),
        param("bands", "Anneaux", 6, 0, 40, 1, help="0 : un dégradé."),
        param("fill", "Ensemble plein", True),
        *style_params(FLOW),
        margin_param(),
    ],
    _escape_draw,
)


# --- Physarum --------------------------------------------------------------------------------


@njit(cache=True)
def _physarum(
    ax: np.ndarray,
    ay: np.ndarray,
    ah: np.ndarray,
    trail: np.ndarray,
    spare: np.ndarray,
    steps: int,
    sense_angle: float,
    sense_dist: float,
    turn: float,
    decay: float,
    seed: int,
) -> None:
    """Agents that sense the trail ahead, left and right, turn toward the strongest, move one
    cell and lay trail; the trail spreads (3 x 3 mean) and fades each step. They turn by
    `turn`, twice the angle they sense at in the usual setting (Jones), which thins the
    network into veins."""
    np.random.seed(seed)
    h, w = trail.shape
    for _ in range(steps):
        for i in range(len(ax)):
            best = 0.0
            pick = 0
            for k in range(3):
                a = ah[i] + (k - 1) * sense_angle
                sx = int(ax[i] + math.cos(a) * sense_dist) % w
                sy = int(ay[i] + math.sin(a) * sense_dist) % h
                v = trail[sy, sx]
                if v > best or (k == 1 and v == best):
                    best, pick = v, k
            ah[i] += (pick - 1) * turn + (np.random.random() - 0.5) * 0.1
            ax[i] = (ax[i] + math.cos(ah[i])) % w
            ay[i] = (ay[i] + math.sin(ah[i])) % h
            trail[int(ay[i]) % h, int(ax[i]) % w] += 1.0
        for y in range(h):  # the 3 x 3 mean in two passes, across then down
            for x in range(w):
                spare[y, x] = trail[y, (x - 1) % w] + trail[y, x] + trail[y, (x + 1) % w]
        for y in range(h):
            up, down = (y - 1) % h, (y + 1) % h
            for x in range(w):
                trail[y, x] = (spare[up, x] + spare[y, x] + spare[down, x]) * (decay / 9.0)


PHYSARUM_STEP = 0.75  # mm, a cell of the trail


def _physarum_draw(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    cols, rows = grid_over(frame, PHYSARUM_STEP)
    count = int(p["count"])
    start = int(p["start"])
    if start == 2:  # a disc in the middle, facing out
        r = np.sqrt(rng.random(count)) * min(cols, rows) * 0.3
        a = rng.uniform(0, 2 * np.pi, count)
        ax, ay, ah = cols / 2 + r * np.cos(a), rows / 2 + r * np.sin(a), a
    else:
        ax, ay, ah = (
            rng.uniform(0, cols, count),
            rng.uniform(0, rows, count),
            rng.uniform(0, 2 * np.pi, count),
        )
    trail, spare = np.zeros((rows, cols)), np.zeros((rows, cols))
    steps, done = int(p["iterations"]), 0
    sense = np.radians(float(p["sense_angle"]))
    reach = float(p["sense_dist"]) / PHYSARUM_STEP  # in cells of the trail
    while done < steps:
        n = min(20, steps - done)
        _physarum(ax, ay, ah, trail, spare, n, sense, reach, 2 * sense, 0.5, seed_of(rng))
        done += n
    gray = density_gray(trail * 10, float(p["gamma"]), float(p["floor"]))
    render_style(sheet, gray, PHYSARUM_STEP, frame[:2], p)


PHYSARUM = Effect(
    "physarum",
    "Physarum",
    "Nature",
    "Des milliers d'agents suivent les traces les uns des autres, comme une moisissure qui "
    "cherche sa nourriture : ils tissent un réseau de nervures.",
    [
        param("count", "Agents", 20000, 1000, 100000, 1000),
        param("iterations", "Étapes", 200, 20, 3000, 10, help="Plus : un réseau plus net."),
        param(
            "sense_angle",
            "Angle des capteurs",
            22.5,
            5,
            90,
            1,
            "°",
            "Plus large : des mailles plus serrées.",
        ),
        param(
            "sense_dist",
            "Portée des capteurs",
            7.0,
            1,
            30,
            0.5,
            "mm",
            "Plus loin : des mailles plus grandes.",
        ),
        param("start", "Départ", 1, choices=["Au hasard", "Disque"]),
        param("gamma", "Gamma", 0.8, 0.1, 3, 0.05),
        param(
            "floor", "Seuil", FLOOR, 0.0, 0.9, 0.05, help="Plus haut : seules les grosses nervures."
        ),
        *style_params(DASHES),
        margin_param(),
    ],
    _physarum_draw,
)


CHAOS = [FLAME, BUDDHABROT, BIFURCATION, LYAPUNOV, ESCAPE, PHYSARUM]
# their settings for a quick run (warm-up of the kernels, tests): a small share of the work
QUICK: dict[str, dict[str, ParamValue]] = {
    "flame": {"points": 0.2},
    "buddhabrot": {"points": 0.2, "iterations": 60},
    "bifurcation": {"iterations": 50},
    "lyapunov": {"iterations": 20},
    "escape": {"iterations": 30},
    "physarum": {"count": 2000, "iterations": 20},
}
