"""The effects of the library drawn as lines (CMP-2): trajectories of dynamical systems, figures
of physics, and geometric constructions. Each fits its figure in the frame of its margin."""

from __future__ import annotations

import math

import numpy as np
import shapely
from numba import njit

from .effect_kit import Effect, P, clip_box, fitted, frame_of, margin_param, project
from .generators import ParamValue, iso_lines
from .lineops import clip
from .model import Line
from .sketch import Sheet, param

TAU = 2 * math.pi


def _polyline(points: np.ndarray) -> Line:
    return np.asarray(points, dtype=np.complex128)


# --- 3-D attractors --------------------------------------------------------------------------

SYSTEMS = ["Lorenz", "Rössler", "Aizawa", "Thomas", "Halvorsen", "Dadras", "Chen", "Sprott"]
# per system: the time step, a start on the attractor's way, and the view (yaw, pitch) that
# shows it best, to which the settings add theirs
_VIEW = ((0, 0), (0, 70), (0, 10), (45, 35), (45, 35), (0, 0), (0, 0), (0, 60))
_DT = (0.005, 0.02, 0.01, 0.05, 0.005, 0.005, 0.002, 0.01)
_START = (
    (0.1, 0.0, 0.0),
    (0.1, 0.0, 0.0),
    (0.1, 0.0, 0.0),
    (1.1, 1.1, -0.01),
    (-1.48, -1.51, 2.04),
    (1.1, 2.1, -2.0),
    (-0.1, 0.5, -0.6),
    (0.63, 0.47, -0.54),
)


@njit(cache=True, inline="always")
def _flow(kind: int, x: float, y: float, z: float) -> tuple[float, float, float]:
    if kind == 1:
        return 10.0 * (y - x), x * (28.0 - z) - y, x * y - 8.0 / 3.0 * z
    if kind == 2:
        return -y - z, x + 0.2 * y, 0.2 + z * (x - 5.7)
    if kind == 3:
        return (
            (z - 0.7) * x - 3.5 * y,
            3.5 * x + (z - 0.7) * y,
            0.6 + 0.95 * z - z**3 / 3.0 - (x * x + y * y) * (1.0 + 0.25 * z) + 0.1 * z * x**3,
        )
    if kind == 4:
        b = 0.208186
        return math.sin(y) - b * x, math.sin(z) - b * y, math.sin(x) - b * z
    if kind == 5:
        a = 1.4
        return (
            -a * x - 4.0 * y - 4.0 * z - y * y,
            -a * y - 4.0 * z - 4.0 * x - z * z,
            -a * z - 4.0 * x - 4.0 * y - x * x,
        )
    if kind == 6:
        return y - 3.0 * x + 2.7 * y * z, 1.7 * y - x * z + z, 2.0 * x * y - 9.0 * z
    if kind == 7:
        return 35.0 * (y - x), -7.0 * x - x * z + 28.0 * y, x * y - 3.0 * z
    return y + 2.07 * x * y + x * z, 1.0 - 1.79 * x * x + y * z, x - x * x - y * y


@njit(cache=True)
def _integrate(kind: int, start: np.ndarray, dt: float, count: int) -> np.ndarray:
    """`count` steps of the system from `start`, by Runge-Kutta 4."""
    out = np.empty((count, 3))
    x, y, z = start[0], start[1], start[2]
    for i in range(count):
        a1, b1, c1 = _flow(kind, x, y, z)
        a2, b2, c2 = _flow(kind, x + dt / 2 * a1, y + dt / 2 * b1, z + dt / 2 * c1)
        a3, b3, c3 = _flow(kind, x + dt / 2 * a2, y + dt / 2 * b2, z + dt / 2 * c2)
        a4, b4, c4 = _flow(kind, x + dt * a3, y + dt * b3, z + dt * c3)
        x += dt / 6 * (a1 + 2 * a2 + 2 * a3 + a4)
        y += dt / 6 * (b1 + 2 * b2 + 2 * b3 + b4)
        z += dt / 6 * (c1 + 2 * c2 + 2 * c3 + c4)
        out[i, 0], out[i, 1], out[i, 2] = x, y, z
    return out


def _attractor3d(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    kind = int(p["system"])
    dt = _DT[kind - 1] * float(p["speed"])
    settle = _integrate(kind, np.array(_START[kind - 1]), _DT[kind - 1], 3000)[-1]
    steps = int(p["iterations"])
    strands = []
    for k in range(int(p["count"])):
        start = settle + (rng.normal(0, 0.01, 3) if k else 0.0)
        path = _integrate(kind, start, dt, steps)
        if np.isfinite(path).all():
            yaw, pitch = _VIEW[kind - 1]
            strands.append(project(path, yaw + float(p["yaw"]), pitch + float(p["pitch"])))
    sheet.lines(fitted(strands, frame_of(sheet, float(p["margin"]))))


ATTRACTOR3D = Effect(
    "attractor3d",
    "Attracteur 3D",
    "Trajectoires",
    "La trajectoire d'un système qui ne se répète jamais (Lorenz, Rössler…), vue sous l'angle "
    "choisi ; plusieurs brins partis presque du même point finissent par se séparer.",
    [
        param("system", "Système", 1, choices=SYSTEMS),
        param("iterations", "Pas", 20000, 1000, 200000, 1000, help="La longueur du tracé."),
        param("count", "Brins", 1, 1, 20, 1, help="Des départs voisins qui divergent."),
        param("speed", "Pas de temps", 1.0, 0.2, 3, 0.1, help="Plus : un tracé plus anguleux."),
        param("yaw", "Rotation", 0.0, -180, 180, 1, "°"),
        param("pitch", "Inclinaison", 0.0, -90, 90, 1, "°", "Autour de la vue de chaque système."),
        margin_param(),
    ],
    _attractor3d,
)


# --- double pendulum -------------------------------------------------------------------------


@njit(cache=True, inline="always")
def _pendulum_flow(
    a1: float, a2: float, w1: float, w2: float, r: float, m: float, damping: float
) -> tuple[float, float, float, float]:
    """The double pendulum's equations, its first arm of length 1 and mass 1, the second of
    length `r` and mass `m`, gravity 9.81."""
    g = 9.81
    d = a1 - a2
    den = 2.0 + m - m * math.cos(2 * d)
    dw1 = (
        -g * (2 + m) * math.sin(a1)
        - m * g * math.sin(a1 - 2 * a2)
        - 2 * math.sin(d) * m * (w2 * w2 * r + w1 * w1 * math.cos(d))
    ) / den
    dw2 = (
        2
        * math.sin(d)
        * (w1 * w1 * (1 + m) + g * (1 + m) * math.cos(a1) + w2 * w2 * r * m * math.cos(d))
    ) / (r * den)
    return w1, w2, dw1 - damping * w1, dw2 - damping * w2


@njit(cache=True)
def _pendulum(
    state: np.ndarray, r: float, m: float, damping: float, dt: float, count: int
) -> np.ndarray:
    out = np.empty((count, 2))
    a1, a2, w1, w2 = state[0], state[1], state[2], state[3]
    for i in range(count):
        k1 = _pendulum_flow(a1, a2, w1, w2, r, m, damping)
        k2 = _pendulum_flow(
            a1 + dt / 2 * k1[0],
            a2 + dt / 2 * k1[1],
            w1 + dt / 2 * k1[2],
            w2 + dt / 2 * k1[3],
            r,
            m,
            damping,
        )
        k3 = _pendulum_flow(
            a1 + dt / 2 * k2[0],
            a2 + dt / 2 * k2[1],
            w1 + dt / 2 * k2[2],
            w2 + dt / 2 * k2[3],
            r,
            m,
            damping,
        )
        k4 = _pendulum_flow(
            a1 + dt * k3[0], a2 + dt * k3[1], w1 + dt * k3[2], w2 + dt * k3[3], r, m, damping
        )
        a1 += dt / 6 * (k1[0] + 2 * k2[0] + 2 * k3[0] + k4[0])
        a2 += dt / 6 * (k1[1] + 2 * k2[1] + 2 * k3[1] + k4[1])
        w1 += dt / 6 * (k1[2] + 2 * k2[2] + 2 * k3[2] + k4[2])
        w2 += dt / 6 * (k1[3] + 2 * k2[3] + 2 * k3[3] + k4[3])
        out[i, 0], out[i, 1] = a1, a2
    return out


def _double_pendulum(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    r, m = float(p["ratio"]), float(p["mass"])
    a1, a2 = math.radians(float(p["angle1"])), math.radians(float(p["angle2"]))
    lines = []
    for k in range(int(p["count"])):
        spread = math.radians(float(p["spread"])) * k
        angles = _pendulum(
            np.array([a1 + spread, a2, 0.0, 0.0]),
            r,
            m,
            float(p["damping"]),
            0.005,
            int(p["iterations"]),
        )
        elbow = np.exp(1j * angles[:, 0]) * 1j  # page coordinates: hanging down is +Y
        tip = elbow + r * np.exp(1j * angles[:, 1]) * 1j
        if int(p["trace"]) == 2:
            lines.append(_polyline(-elbow.conj()))
        lines.append(_polyline(-tip.conj()))
    reach = 1 + r
    sheet.lines(
        fitted(lines, frame_of(sheet, float(p["margin"])), keep=(-reach, -reach, reach, reach))
    )


PENDULUM = Effect(
    "pendulum",
    "Double pendule",
    "Trajectoires",
    "Le bout d'un pendule accroché à un autre pendule : un mouvement chaotique ; plusieurs "
    "pendules lâchés presque au même angle s'éloignent l'un de l'autre.",
    [
        param("angle1", "Angle du premier bras", 120.0, -180, 180, 1, "°"),
        param("angle2", "Angle du second bras", -20.0, -180, 180, 1, "°"),
        param("ratio", "Longueur du second", 1.0, 0.2, 3, 0.05),
        param("mass", "Masse du second", 1.0, 0.1, 5, 0.05),
        param("damping", "Frottement", 0.0, 0.0, 0.5, 0.01),
        param("iterations", "Durée", 8000, 500, 100000, 500, help="Pas de 5 ms."),
        param("count", "Pendules", 1, 1, 12, 1),
        param("spread", "Écart de départ", 0.5, 0.01, 20, 0.01, "°"),
        param("trace", "Tracé", 1, choices=["Le bout", "Les deux bras"]),
        margin_param(),
    ],
    _double_pendulum,
)


# --- harmonic curves -------------------------------------------------------------------------

HARMONICS = ["Lissajous", "Rose", "Roue de Farris", "Harmonographe"]


def _harmonic(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    kind = int(p["kind"])
    a, b, c = float(p["a"]), float(p["b"]), float(p["c"])
    phase = math.radians(float(p["phase"]))
    turns = float(p["turns"])
    damping = float(p["damping"])
    count = int(min(200_000, 2000 * turns * (1 + max(abs(a), abs(b), abs(c)) / 4)))
    t = np.linspace(0, TAU * turns, count)
    fade = np.exp(-damping * t / TAU)
    if kind == 1:
        z = np.sin(a * t + phase) + 1j * np.sin(b * t)
    elif kind == 2:  # r = cos(a/b theta), closed after b turns
        t = t * max(round(b), 1)
        z = np.cos(a / b * t + phase) * np.exp(1j * t)
    elif kind == 3:  # a symmetry of order a: every frequency is 1 modulo a
        sym = max(round(a), 1)
        f2, f3 = 1 + sym, 1 - sym * max(round(b), 1)
        z = np.exp(1j * t) + np.exp(1j * f2 * t + 1j * phase) / 2 + 1j * np.exp(1j * f3 * t) / 3
    else:  # two pendulums on each axis, a little out of tune
        z = (np.sin(a * t + phase) + np.sin(c * t)) + 1j * (
            np.sin(b * t) + np.sin((c + 0.02) * t + np.pi / 2)
        )
    z = z * fade
    lines = []
    copies = int(p["copies"])
    twist = np.exp(1j * math.radians(float(p["twist"])))
    shrink = float(p["shrink"])
    for k in range(copies):
        lines.append(_polyline(z * twist**k * shrink**k))
    sheet.lines(fitted(lines, frame_of(sheet, float(p["margin"]))))


HARMONIC = Effect(
    "harmonic",
    "Courbes harmoniques",
    "Trajectoires",
    "Des sommes de sinus : les figures de Lissajous, les roses, les roues de Farris et le "
    "harmonographe, dont les pendules s'amortissent en spirale.",
    [
        param("kind", "Courbe", 1, choices=HARMONICS),
        param("a", "Fréquence a", 3.0, 1, 30, 1, help="Roue de Farris : l'ordre de la symétrie."),
        param("b", "Fréquence b", 4.0, 1, 30, 1, help="Rose : le pétale fait a/b."),
        param("c", "Fréquence c", 5.0, 1, 30, 0.01, help="Harmonographe : le second pendule."),
        param("phase", "Phase", 90.0, 0, 360, 1, "°"),
        param("turns", "Tours", 1.0, 1, 100, 1, help="Avec du frottement : plus de tours."),
        param("damping", "Frottement", 0.0, 0.0, 0.5, 0.005, help="Par tour."),
        param("copies", "Copies", 1, 1, 40, 1),
        param("twist", "Rotation par copie", 5.0, -90, 90, 0.5, "°"),
        param("shrink", "Réduction par copie", 0.95, 0.5, 1, 0.01),
        margin_param(),
    ],
    _harmonic,
)


# --- billiard --------------------------------------------------------------------------------

TABLES = ["Cercle", "Ellipse", "Stade", "Polygone", "Cardioïde"]


def _table(kind: int, sides: int, aspect: float) -> np.ndarray:
    t = np.linspace(0, TAU, 721)[:-1]
    if kind == 1:
        return np.asarray(np.exp(1j * t))
    if kind == 2:
        return np.asarray(np.cos(t) + 1j * aspect * np.sin(t))
    if kind == 3:  # two half circles joined by straight sides
        half = np.linspace(-np.pi / 2, np.pi / 2, 181)
        right = 1 + aspect * np.exp(1j * half)
        left = -1 + aspect * np.exp(1j * (half + np.pi))
        return np.concatenate([right, left])
    if kind == 4:
        return np.asarray(np.exp(1j * (TAU * np.arange(sides) / sides - np.pi / 2)))
    r = 1 - np.cos(t)
    return np.asarray(r * np.exp(1j * t))


def _billiard(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    border = _table(int(p["table"]), int(p["sides"]), float(p["aspect"]))
    a, b = border, np.roll(border, -1)
    centre = border.mean()
    pos = centre + float(p["start"]) * (border[0] - centre) * 0.9
    direction = np.exp(1j * math.radians(float(p["angle"])))
    path = [pos]
    edge = b - a
    for _ in range(int(p["count"])):
        # the ray pos + s d meets the edge a + u e: solve in s, u for every edge at once
        den = (direction.conjugate() * edge).imag
        rel = a - pos
        with np.errstate(divide="ignore", invalid="ignore"):
            s = (rel.conjugate() * edge).imag / den
            u = (rel.conjugate() * direction).imag / den
        ok = (np.abs(den) > 1e-12) & (s > 1e-9) & (u >= 0) & (u <= 1)
        if not ok.any():
            break
        k = int(np.argmin(np.where(ok, s, np.inf)))
        pos = pos + s[k] * direction
        normal = edge[k] / abs(edge[k]) * 1j
        direction = -(direction / normal).conjugate() * normal  # mirrored across the edge
        path.append(pos)
    lines = [_polyline(np.array(path))]
    if bool(p["border"]):
        lines.append(np.append(border, border[:1]))
    x0, x1, y0, y1 = border.real.min(), border.real.max(), border.imag.min(), border.imag.max()
    sheet.lines(fitted(lines, frame_of(sheet, float(p["margin"])), keep=(x0, y0, x1, y1)))


BILLIARD = Effect(
    "billiard",
    "Billard",
    "Trajectoires",
    "Une bille qui rebondit sans fin sur les bords d'une table : un cercle donne une rosace, "
    "un stade du chaos, une ellipse des caustiques.",
    [
        param("table", "Table", 2, choices=TABLES),
        param("sides", "Côtés", 5, 3, 12, 1, help="Polygone."),
        param("aspect", "Proportion", 0.6, 0.2, 1, 0.01, help="Ellipse, stade."),
        param("angle", "Angle de départ", 23.0, 0, 360, 0.1, "°"),
        param("start", "Départ", 0.3, 0, 1, 0.01, help="0 : au centre, 1 : au bord."),
        param("count", "Rebonds", 300, 10, 5000, 10),
        param("border", "Bord", True),
        margin_param(),
    ],
    _billiard,
)


# --- torus knot ------------------------------------------------------------------------------


def _torus_knot(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    pk, qk = int(p["p"]), int(p["q"])
    count = 4000 * max(pk, qk)
    t = np.linspace(0, TAU, count)
    tube = float(p["tube"])
    lines = []
    strands = int(p["count"])
    for k in range(strands):
        phi = TAU * k / strands
        # a strand turns about the knot's core: q turns around the tube for p around the hole
        twist = phi + t * float(p["twist"]) * max(pk, qk)
        r = 2 + np.cos(qk * t) + (tube * np.cos(twist) if strands > 1 else 0)
        z = -np.sin(qk * t) + (tube * np.sin(twist) if strands > 1 else 0)
        xyz = np.column_stack([r * np.cos(pk * t), r * np.sin(pk * t), z])
        lines.append(project(xyz, float(p["yaw"]), float(p["pitch"])))
    sheet.lines(fitted(lines, frame_of(sheet, float(p["margin"]))))


TORUS_KNOT = Effect(
    "torus_knot",
    "Nœud torique",
    "Trajectoires",
    "Une courbe enroulée sur un tore, p fois autour du trou et q fois autour du tube ; avec "
    "plusieurs brins, une corde tressée.",
    [
        param("p", "Tours autour du trou", 3, 1, 20, 1),
        param("q", "Tours autour du tube", 7, 1, 30, 1, help="Premier avec p : un seul nœud."),
        param("count", "Brins", 1, 1, 12, 1),
        param("tube", "Épaisseur", 0.25, 0.02, 0.9, 0.01, help="Avec plusieurs brins."),
        param("twist", "Torsion", 1.0, 0, 10, 0.1, help="Tours des brins sur eux-mêmes."),
        param("yaw", "Rotation", 0.0, -180, 180, 1, "°"),
        param("pitch", "Inclinaison", 60.0, -90, 90, 1, "°"),
        margin_param(),
    ],
    _torus_knot,
)


# --- Chladni figures -------------------------------------------------------------------------

PLATES = ["Carrée", "Rectangle de la feuille", "Ronde"]


def _chladni(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    from scipy import special

    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    n, m = int(p["n"]), int(p["m"])
    plate = int(p["plate"])
    step = 0.4
    if plate == 2:
        w, h = x1 - x0, y1 - y0
    else:
        w = h = min(x1 - x0, y1 - y0)
    cols, rows = max(int(w / step), 2), max(int(h / step), 2)
    u = np.linspace(0, 1, cols)
    v = np.linspace(0, 1, rows)[:, None]
    if plate == 3:  # a mode of a round plate: J_n(k r) cos(n theta), its m-th ring at the edge
        dx, dy = 2 * u - 1, 2 * v - 1
        r, theta = np.hypot(dx, dy), np.arctan2(dy, dx)
        k = special.jn_zeros(n, m)[-1]
        field = special.jv(n, k * r) * np.cos(n * theta) * (r <= 1.02)
    else:
        if n == m:
            m += 1  # equal modes cancel out
        field = np.cos(n * np.pi * u) * np.cos(m * np.pi * v) - np.cos(m * np.pi * u) * np.cos(
            n * np.pi * v
        )
    bands = int(p["bands"])
    spread = float(p["spread"]) * float(np.abs(field).max())
    levels = np.array(sorted({0.0, *(k * spread for k in range(-bands, bands + 1))}))
    found = iso_lines(field, levels, offset=0.0)
    ox, oy = (x0 + x1 - w) / 2, (y0 + y1 - h) / 2
    lines = [ox + ln.real * w / (cols - 1) + 1j * (oy + ln.imag * h / (rows - 1)) for ln in found]
    if plate == 3:  # the plate's edge cuts what lies outside it
        mid, radius = complex(ox + w / 2, oy + h / 2), w / 2
        lines = clip(lines, lambda z: np.abs(z - mid) <= radius)
    if bool(p["border"]):
        if plate == 3:
            t = np.linspace(0, TAU, 721)
            lines.append(ox + w / 2 + w / 2 * np.cos(t) + 1j * (oy + h / 2 + h / 2 * np.sin(t)))
        else:
            lines.append(np.array([ox, ox + w, ox + w + 1j * h, ox + 1j * h, ox]) + 1j * oy)
    sheet.lines(lines)


CHLADNI = Effect(
    "chladni",
    "Figures de Chladni",
    "Physique",
    "Les lignes où le sable se pose sur une plaque qui vibre : chaque paire de modes donne sa "
    "figure, et des courbes autour l'épaississent.",
    [
        param("n", "Mode n", 3, 1, 20, 1),
        param("m", "Mode m", 5, 1, 20, 1),
        param("plate", "Plaque", 1, choices=PLATES),
        param("bands", "Courbes autour", 3, 0, 20, 1, help="De part et d'autre de chaque ligne."),
        param("spread", "Écart des courbes", 0.06, 0.005, 0.3, 0.005),
        param("border", "Bord", True),
        margin_param(),
    ],
    _chladni,
)


# --- field lines -----------------------------------------------------------------------------

LAYOUTS = ["Au hasard", "Dipôle", "Quadripôle", "Anneau alterné"]


def _charges(layout: int, count: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Positions (in a square of side 1 about 0) and signs of the charges."""
    if layout == 2:
        return np.array([-0.25, 0.25], dtype=complex), np.array([1.0, -1.0])
    if layout == 3:
        return np.array([-0.2 - 0.2j, 0.2 - 0.2j, 0.2 + 0.2j, -0.2 + 0.2j]), np.array(
            [1.0, -1.0, 1.0, -1.0]
        )
    if layout == 4:
        even = count + count % 2
        pos = 0.3 * np.exp(1j * TAU * np.arange(even) / even)
        return pos, np.where(np.arange(even) % 2 == 0, 1.0, -1.0)
    pos = rng.uniform(-0.4, 0.4, count) + 1j * rng.uniform(-0.4, 0.4, count)
    sign = rng.choice([-1.0, 1.0], count)
    sign[0], sign[-1] = 1.0, -1.0 if count > 1 else 1.0
    return pos, sign * rng.uniform(0.6, 1.4, count)


def _field_lines(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    size = max(x1 - x0, y1 - y0)
    centre = complex((x0 + x1) / 2, (y0 + y1) / 2)
    pos, q = _charges(int(p["layout"]), int(p["count"]), rng)
    pos = centre + pos * size
    rays = int(p["rays"])
    near = 1.5  # mm: a line starts this far from its charge and ends this near another
    starts = (
        np.concatenate(
            [c + near * np.exp(1j * (TAU * np.arange(rays) / rays + 0.3)) for c in pos[q > 0]]
        )
        if (q > 0).any()
        else np.zeros(0, complex)
    )
    step = 0.4
    lines: list[Line] = []
    if len(starts):
        z = starts.copy()
        alive = np.ones(len(z), dtype=bool)
        track = [z.copy()]
        for _ in range(int(3 * (x1 - x0 + y1 - y0) / step)):
            d = z[:, None] - pos[None, :]
            r = np.abs(d)
            e = (q[None, :] * d / np.maximum(r, 1e-9) ** 3).sum(axis=1)
            moved = z + step * e / np.maximum(np.abs(e), 1e-12)
            z = np.where(alive, moved, z)
            done = ((r < near * 0.8) & (q[None, :] < 0)).any(axis=1)
            outside = (z.real < x0) | (z.real > x1) | (z.imag < y0) | (z.imag > y1)
            alive &= ~done & ~outside
            track.append(np.where(alive | done | outside, z, np.nan))
            if not alive.any():
                break
        paths = np.array(track)
        for k in range(paths.shape[1]):
            col = paths[:, k]
            stop = np.argmax(~np.isfinite(col)) if not np.isfinite(col).all() else len(col)
            if stop >= 2:
                lines.append(col[:stop])
    if bool(p["equipotentials"]):
        res = 0.5
        cols, rows = int((x1 - x0) / res), int((y1 - y0) / res)
        gx = x0 + (np.arange(cols) + 0.5) * res
        gy = y0 + (np.arange(rows) + 0.5) * res
        g = gx[None, :] + 1j * gy[:, None]
        pot = sum(qi / np.maximum(np.abs(g - ci), near) for ci, qi in zip(pos, q, strict=True))
        top = float(np.percentile(np.abs(pot), 95))
        found = iso_lines(pot, np.linspace(-top, top, int(p["levels"]) + 2)[1:-1], offset=0.5)
        lines += [x0 + ln.real * res + 1j * (y0 + ln.imag * res) for ln in found]
    sheet.lines(clip_box(lines, frame))


FIELD_LINES = Effect(
    "field_lines",
    "Lignes de champ",
    "Physique",
    "Les lignes de force entre des charges électriques, qui partent des positives et finissent "
    "dans les négatives, et leurs équipotentielles.",
    [
        param("layout", "Charges", 1, choices=LAYOUTS),
        param("count", "Nombre de charges", 5, 2, 20, 1, help="Au hasard, anneau."),
        param("rays", "Lignes par charge", 24, 4, 120, 1),
        param("equipotentials", "Équipotentielles", False),
        param("levels", "Nombre d'équipotentielles", 12, 2, 60, 1),
        margin_param(),
    ],
    _field_lines,
)


# --- interference ----------------------------------------------------------------------------


def _interference(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    res = 0.4
    cols, rows = int((x1 - x0) / res), int((y1 - y0) / res)
    g = (x0 + (np.arange(cols) + 0.5) * res)[None, :] + 1j * (y0 + (np.arange(rows) + 0.5) * res)[
        :, None
    ]
    count = int(p["count"])
    w, h = x1 - x0, y1 - y0
    if int(p["layout"]) == 1:
        sources = (x0 + w * rng.uniform(0.15, 0.85, count)) + 1j * (
            y0 + h * rng.uniform(0.15, 0.85, count)
        )
    else:
        sources = complex((x0 + x1) / 2, (y0 + y1) / 2) + min(w, h) * 0.25 * np.exp(
            1j * TAU * np.arange(count) / count
        )
    wave = float(p["wavelength"])
    total = sum(np.cos(TAU * np.abs(g - s) / wave) for s in sources)
    levels = (
        [0.0] if int(p["bands"]) == 0 else np.linspace(-count, count, 2 * int(p["bands"]) + 3)[1:-1]
    )
    found = iso_lines(total, np.asarray(levels), offset=0.5)
    sheet.lines([x0 + ln.real * res + 1j * (y0 + ln.imag * res) for ln in found])


INTERFERENCE = Effect(
    "interference",
    "Interférences",
    "Physique",
    "Des ondes circulaires parties de plusieurs sources se croisent : les lignes où elles "
    "s'annulent dessinent des franges.",
    [
        param("count", "Sources", 2, 1, 8, 1),
        param("layout", "Disposition", 2, choices=["Au hasard", "En cercle"]),
        param("wavelength", "Longueur d'onde", 8.0, 2, 40, 0.5, "mm"),
        param("bands", "Niveaux", 0, 0, 6, 1, help="0 : les lignes nulles seules."),
        margin_param(),
    ],
    _interference,
)


# --- moiré -----------------------------------------------------------------------------------

MOIRES = ["Cercles décalés", "Lignes tournées", "Rayons", "Cercles et lignes"]


def _circles(centre: complex, spacing: float, reach: float) -> list[Line]:
    out = []
    for r in np.arange(spacing, reach, spacing):
        n = max(24, int(TAU * r / 0.5))
        out.append(centre + r * np.exp(1j * np.linspace(0, TAU, n + 1)))
    return out


def _parallel(centre: complex, spacing: float, reach: float, angle: float) -> list[Line]:
    turn = np.exp(1j * math.radians(angle))
    return [
        centre + turn * (complex(-reach, y) + np.array([0, 2 * reach]))
        for y in np.arange(-reach, reach, spacing)
    ]


def _rays(centre: complex, count: int, reach: float, angle: float, spacing: float) -> list[Line]:
    """Rays from where they are half `spacing` apart: closer in, the ink would fill the paper."""
    a = math.radians(angle) + TAU * np.arange(count) / count
    r0 = count * spacing / 2 / TAU
    return [centre + np.array([r0, reach]) * np.exp(1j * t) for t in a]


def _moire(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    centre = complex((x0 + x1) / 2, (y0 + y1) / 2)
    reach = math.hypot(x1 - x0, y1 - y0)
    spacing, shift, angle = float(p["spacing"]), float(p["offset"]), float(p["angle"])
    kind = int(p["pattern"])
    turn = np.exp(1j * math.radians(angle))
    if kind == 1:
        lines = _circles(centre - shift / 2, spacing, reach) + _circles(
            centre + shift / 2 * turn, spacing, reach
        )
    elif kind == 2:
        lines = _parallel(centre, spacing, reach, 0) + _parallel(
            centre + shift, spacing * 1.03, reach, angle
        )
    elif kind == 3:
        count = int(TAU * reach / 6 / spacing)  # the rays this far apart a sixth of the way out
        lines = _rays(centre - shift / 2, count, reach, 0, spacing) + _rays(
            centre + shift / 2, count, reach, angle, spacing
        )
    else:
        lines = _circles(centre, spacing, reach) + _parallel(centre, spacing, reach, angle)
    sheet.lines(clip_box(lines, frame))


MOIRE = Effect(
    "moire",
    "Moiré",
    "Physique",
    "Deux trames presque pareilles superposées : leurs écarts font naître de grandes ondes qui "
    "ne sont dessinées nulle part.",
    [
        param("pattern", "Trames", 1, choices=MOIRES),
        param("spacing", "Espacement", 2.0, 0.8, 10, 0.1, "mm"),
        param("offset", "Décalage", 10.0, 0, 100, 0.5, "mm"),
        param("angle", "Angle", 4.0, -90, 90, 0.5, "°"),
        margin_param(),
    ],
    _moire,
)


# --- superformula ----------------------------------------------------------------------------


def _superformula(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    m = float(p["m"])
    n1, n2, n3 = float(p["n1"]), float(p["n2"]), float(p["n3"])
    turns = 1 if m == round(m) else 8  # a fractional symmetry closes after several turns
    phi = np.linspace(0, TAU * turns, 2400 * turns)
    lines = []
    copies = int(p["copies"])
    for k in range(copies):
        f = k / max(copies - 1, 1)
        a1 = n1 * (1 + float(p["morph"]) * f)  # the copies change shape as they shrink
        r = (np.abs(np.cos(m * phi / 4)) ** n2 + np.abs(np.sin(m * phi / 4)) ** n3) ** (-1 / a1)
        r = r / np.nanmax(r)
        scale = 1 - (1 - float(p["inner"])) * f
        twist = math.radians(float(p["twist"])) * k
        lines.append(_polyline(scale * r * np.exp(1j * (phi + twist))))
    sheet.lines(fitted(lines, frame_of(sheet, float(p["margin"]))))


SUPERFORMULA = Effect(
    "superformula",
    "Superformule",
    "Géométrie",
    "La formule de Gielis, qui décrit d'un seul geste étoiles, fleurs, coquillages et "
    "polygones arrondis ; des copies emboîtées en tournant.",
    [
        param("m", "Symétrie", 7.0, 0, 40, 0.5),
        param("n1", "n1", 2.0, 0.1, 20, 0.05, help="Petit : des branches pointues."),
        param("n2", "n2", 8.0, 0.1, 20, 0.05),
        param("n3", "n3", 4.0, 0.1, 20, 0.05),
        param("copies", "Copies", 12, 1, 80, 1),
        param("inner", "Plus petite", 0.1, 0.01, 1, 0.01, help="Taille de la dernière copie."),
        param("twist", "Rotation par copie", 4.0, -45, 45, 0.5, "°"),
        param(
            "morph",
            "Métamorphose",
            0.0,
            -0.9,
            4,
            0.05,
            help="La forme change d'une copie à l'autre.",
        ),
        margin_param(),
    ],
    _superformula,
)


# --- Voronoi cells ---------------------------------------------------------------------------


def _voronoi(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    box = shapely.box(x0, y0, x1, y1)
    count = int(p["count"])
    if sheet.has_image and bool(p["follow"]):  # more cells where the image is dark
        cand = rng.uniform(0, 1, (count * 30, 2)) * [x1 - x0, y1 - y0] + [x0, y0]
        dark = 1 - sheet.gray(cand[:, 0], cand[:, 1])
        keep = rng.random(len(cand)) < 0.05 + dark**2
        pts = cand[keep][:count]
    else:
        pts = rng.uniform(0, 1, (count, 2)) * [x1 - x0, y1 - y0] + [x0, y0]
    cells: list[shapely.Polygon] = []
    for it in range(int(p["relax"]) + 1):
        regions = shapely.voronoi_polygons(shapely.multipoints(pts), extend_to=box)
        cells = [c.intersection(box) for c in shapely.get_parts(regions)]
        cells = [c for c in cells if not c.is_empty]
        if it < int(p["relax"]):  # Lloyd: each point moves to the centre of its cell
            pts = np.array([[c.centroid.x, c.centroid.y] for c in cells])
    gap, insets, spacing = float(p["gap"]), int(p["insets"]), float(p["spacing"])
    join = "round" if bool(p["rounded"]) else "mitre"
    lines: list[Line] = []
    for cell in cells:
        for k in range(insets + 1):
            ring = cell.buffer(-(gap / 2 + k * spacing), join_style=join)
            if ring.is_empty:
                break
            for poly in shapely.get_parts(ring):
                if isinstance(poly, shapely.Polygon):
                    xy = np.asarray(poly.exterior.coords)
                    lines.append(xy[:, 0] + 1j * xy[:, 1])
    sheet.lines(lines)


VORONOI = Effect(
    "voronoi",
    "Cellules de Voronoï",
    "Géométrie",
    "La feuille partagée entre des points, chaque cellule à la place la plus proche de son "
    "point, régularisées et remplies de contours emboîtés.",
    [
        param("count", "Cellules", 80, 3, 2000, 1),
        param("relax", "Régularité", 3, 0, 30, 1, help="Plus : des cellules plus égales."),
        param("gap", "Joint", 1.5, 0, 10, 0.1, "mm"),
        param("insets", "Contours emboîtés", 3, 0, 40, 1),
        param("spacing", "Espacement", 1.5, 0.3, 10, 0.1, "mm"),
        param("rounded", "Coins arrondis", True),
        param("follow", "Suit l'image", True, help="Plus de cellules dans les sombres."),
        margin_param(),
    ],
    _voronoi,
)


# --- pursuit whirls --------------------------------------------------------------------------

WHIRLS = ["Carrés", "Triangles", "Hexagones", "Un polygone"]


def _whirl(corners: np.ndarray, steps: int, ratio: float) -> Line:
    """The nested polygons of a pursuit: each corner moves `ratio` of the way to the next, all
    drawn as one line spiralling inward."""
    out = [corners]
    for _ in range(steps):
        corners = corners + ratio * (np.roll(corners, -1) - corners)
        out.append(corners)
    rings = np.array(out)
    return _polyline(np.concatenate([np.append(r, r[:1]) for r in rings]))


def _pursuit(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    steps, ratio = int(p["steps"]), float(p["ratio"])
    kind = int(p["tiling"])
    lines: list[Line] = []
    if kind == 4:
        n = int(p["sides"])
        r = min(x1 - x0, y1 - y0) / 2
        c = complex((x0 + x1) / 2, (y0 + y1) / 2)
        lines.append(
            _whirl(c + r * np.exp(1j * (TAU * np.arange(n) / n - np.pi / 2)), steps, ratio)
        )
    elif kind == 3:
        size = (x1 - x0) / int(p["tiles"]) / math.sqrt(3)  # pointy hexagons, cut into 6 triangles
        dx, dy = size * math.sqrt(3), size * 1.5
        hexes = 0
        for row in range(int((y1 - y0) / dy) + 2):
            for col in range(int((x1 - x0) / dx) + 2):
                c = complex(x0 + col * dx + (row % 2) * dx / 2, y0 + row * dy)
                ring = c + size * np.exp(1j * (TAU * np.arange(6) / 6 + np.pi / 6))
                for k in range(6):
                    tri = np.array([c, ring[k], ring[(k + 1) % 6]])
                    lines.append(_whirl(tri if (k + hexes) % 2 else tri[::-1], steps, ratio))
                hexes += 1
    else:
        tiles = int(p["tiles"])
        side = (x1 - x0) / tiles
        rows = max(round((y1 - y0) / side), 1)
        side = min(side, (y1 - y0) / rows)
        ox = (x0 + x1 - side * tiles) / 2
        oy = (y0 + y1 - side * rows) / 2
        for row in range(rows):
            for col in range(tiles):
                o = complex(ox + col * side, oy + row * side)
                sq = o + side * np.array([0, 1, 1 + 1j, 1j])
                flip = (row + col) % 2 == 1
                if kind == 1:
                    lines.append(_whirl(sq[::-1] if flip else sq, steps, ratio))
                else:
                    for tri in (sq[[0, 1, 2]], sq[[0, 2, 3]]):
                        lines.append(_whirl(tri[::-1] if flip else tri, steps, ratio))
    sheet.lines(clip_box(lines, frame))


PURSUIT = Effect(
    "pursuit",
    "Tourbillons",
    "Géométrie",
    "Des polygones emboîtés, chaque coin avançant un peu vers le suivant : des spirales "
    "naissent de lignes droites, en sens alterné d'une tuile à l'autre.",
    [
        param("tiling", "Tuiles", 1, choices=WHIRLS),
        param("tiles", "Tuiles en largeur", 4, 1, 20, 1),
        param("sides", "Côtés", 5, 3, 12, 1, help="Un polygone."),
        param("steps", "Polygones", 30, 3, 200, 1),
        param("ratio", "Avancée", 0.08, 0.01, 0.5, 0.005),
        margin_param(),
    ],
    _pursuit,
)


# --- times table and string art --------------------------------------------------------------


def _times_table(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    n = int(p["points"])
    factor = float(p["factor"])
    k = np.arange(n)
    ring = np.exp(1j * (TAU * k / n - np.pi / 2))
    target = np.exp(1j * (TAU * (k * factor % n) / n - np.pi / 2))
    lines = [np.array([a, b]) for a, b in zip(ring, target, strict=True) if abs(a - b) > 1e-9]
    if bool(p["border"]):
        t = np.linspace(0, TAU, 721)
        lines.append(np.exp(1j * t))
    sheet.lines(fitted(lines, frame_of(sheet, float(p["margin"])), keep=(-1, -1, 1, 1)))


TIMES_TABLE = Effect(
    "times_table",
    "Table de multiplication",
    "Géométrie",
    "Des points sur un cercle, chacun relié à son multiple : fois 2 une cardioïde, fois 3 une "
    "néphroïde, et des rosaces entre les deux.",
    [
        param("points", "Points", 200, 10, 2000, 1),
        param("factor", "Multiplier par", 2.0, 0, 100, 0.01),
        param("border", "Cercle", True),
        margin_param(),
    ],
    _times_table,
)


def _string_art(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    sides = int(p["sides"])
    nails = int(p["nails"])
    corners = np.exp(1j * (TAU * np.arange(sides) / sides - np.pi / 2))
    t = np.linspace(0, 1, nails)
    lines: list[Line] = []
    skip = min(int(p["skip"]), sides - 3)  # further, the threads run back along the sides
    for k in range(sides):
        a, b, c = corners[k], corners[(k + 1) % sides], corners[(k + 2 + skip) % sides]
        # threads from one side to the next: nail i of the first to nail i of the second, the
        # envelope a parabola in each corner
        first = a + (b - a) * t
        second = b + (c - b) * t
        lines += [np.array([u, v]) for u, v in zip(first, second, strict=True)]
    if bool(p["border"]):
        lines.append(np.append(corners, corners[:1]))
    sheet.lines(fitted(lines, frame_of(sheet, float(p["margin"]))))


STRING_ART = Effect(
    "string_art",
    "Fils tendus",
    "Géométrie",
    "Des fils tendus entre les clous de deux côtés d'un polygone : des droites seules, dont "
    "l'enveloppe dessine des courbes.",
    [
        param("sides", "Côtés", 6, 3, 16, 1),
        param("nails", "Clous par côté", 30, 4, 200, 1),
        param("skip", "Saut", 1, 0, 6, 1, help="0 : d'un côté au suivant ; plus : une étoile."),
        param("border", "Bord", False),
        margin_param(),
    ],
    _string_art,
)


CURVES = [
    ATTRACTOR3D,
    PENDULUM,
    HARMONIC,
    BILLIARD,
    TORUS_KNOT,
    CHLADNI,
    FIELD_LINES,
    INTERFERENCE,
    MOIRE,
    SUPERFORMULA,
    VORONOI,
    PURSUIT,
    TIMES_TABLE,
    STRING_ART,
]
QUICK: dict[str, dict[str, ParamValue]] = {
    "attractor3d": {"iterations": 2000},
    "pendulum": {"iterations": 1000},
    "voronoi": {"count": 20, "relax": 1},
}
