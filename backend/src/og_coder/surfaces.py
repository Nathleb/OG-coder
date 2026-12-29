"""The 3-D surface effect of the composition (CMP-2): thirteen surfaces, each with settings of
its own, drawn by a choice of lines, shaded or not, bent, and seen under one view or several."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

import numba
import numpy as np
from scipy import ndimage
from scipy.interpolate import PchipInterpolator

from .effect_kit import Effect, P, clip_box, frame_of, margin_param, seed_of
from .generators import ParamSpec, ParamValue, iso_lines
from .model import Line
from .sketch import Sheet, fbm, param

TAU = 2 * math.pi
# a surface: its points (3, ...) at u and v, both 0 to 1, z upwards, about 2 across
At = Callable[[np.ndarray, np.ndarray, P], tuple[np.ndarray, np.ndarray, np.ndarray]]


@dataclass(frozen=True)
class Surface:
    name: str
    at: At
    params: tuple[ParamSpec, ...]


def _smooth(t: np.ndarray) -> np.ndarray:
    return np.asarray(t * t * (3 - 2 * t))


def _signed(x: np.ndarray, e: float) -> np.ndarray:
    return np.asarray(np.sign(x) * np.abs(x) ** e)


# --- the surfaces --------------------------------------------------------------------------------


def _pendant(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A ring that spreads into arms: a collar about the hole, a flat foot, rising arms."""
    a = TAU * u
    wave = _smooth((0.5 + 0.5 * np.cos(int(p["lobes"]) * a)) ** float(p["arm_narrow"]))
    r = 1 + (float(p["foot"]) + float(p["arm"]) * wave) * v
    a = a + math.radians(float(p["arm_twist"])) * v**2
    height = float(p["collar"]) * np.exp(-((v / 0.16) ** 2))
    height = height + float(p["lift"]) * wave * np.clip(v - 0.3, 0, None) ** 1.5
    return r * np.cos(a), r * np.sin(a), height


SECTIONS = ["Rond", "Triangle", "Carré", "Pentagone", "Hexagone", "Étoile"]


def _section(v: np.ndarray, kind: int) -> np.ndarray:
    """The radius of a tube's section around it, 1 at its corners."""
    if kind == 1:
        return np.ones_like(v)
    if kind == 6:
        return np.asarray(0.72 + 0.28 * np.cos(5 * TAU * v))
    n = kind + 1
    return np.asarray(math.cos(math.pi / n) / np.cos(np.mod(TAU * v, TAU / n) - math.pi / n))


def _torus(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    a = TAU * u * float(p["arc"]) / 360
    kind = int(p["section"])
    sides = 1 if kind == 1 else 5 if kind == 6 else kind + 1
    swell = 1 + float(p["bumps_depth"]) / 100 * np.cos(int(p["bumps"]) * TAU * u)
    tube = float(p["tube"]) * _section(v, kind) * swell
    b = TAU * v + int(p["section_twist"]) * TAU / sides * u
    r = 1 + tube * np.cos(b)
    return r * np.cos(a), r * np.sin(a), tube * np.sin(b)


def _sphere(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    lat = math.pi * (v * (1 - float(p["open_top"]) / 100) - 0.5)
    lon = TAU * u
    e1, e2 = float(p["square_side"]), float(p["square_top"])
    relief = np.cos(int(p["relief_lon"]) * lon) * np.cos(int(p["relief_lat"]) * lat)
    r = 1 + float(p["relief"]) / 100 * relief * np.cos(lat)
    ring = r * _signed(np.cos(lat), e1)
    return (
        ring * _signed(np.cos(lon), e2),
        ring * _signed(np.sin(lon), e2),
        r * _signed(np.sin(lat), e1),
    )


PROFILES = ["Ondulé", "Amphore", "Bouteille", "Calice", "Sablier", "Cylindre", "Bulbe"]
_PROFILES = {
    2: [0.28, 0.55, 0.82, 0.8, 0.5, 0.26, 0.4],
    3: [0.55, 0.6, 0.6, 0.58, 0.26, 0.2, 0.24],
    4: [0.6, 0.2, 0.14, 0.2, 0.6, 0.78, 0.82],
    5: [0.75, 0.62, 0.35, 0.16, 0.35, 0.62, 0.75],
    6: [0.6, 0.6, 0.6, 0.6, 0.6, 0.6, 0.6],
    7: [0.3, 0.75, 0.9, 0.7, 0.35, 0.16, 0.12],
}


def _vase(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    kind = int(p["profile"])
    if kind == 1:
        r = 0.55 + 0.28 * np.sin(TAU * v * 0.95 + 0.3) + 0.12 * v
    else:
        knots = _PROFILES[kind]
        r = PchipInterpolator(np.linspace(0, 1, len(knots)), knots)(v)
    r = r * float(p["vase_width"]) / 100 + float(p["flare"]) * v**8
    ribs = int(p["lobes"]) * (TAU * u + math.radians(float(p["ribs_twist"])) * v)
    r = r * (1 + float(p["ribs"]) / 100 * np.cos(ribs))
    return r * np.cos(TAU * u), r * np.sin(TAU * u), 2.2 * v - 1.1


def _mobius(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    w = (v - 0.5) * float(p["band"])
    b = int(p["half_turns"]) * math.pi * u
    r = 1 + w * np.cos(b)
    wave = float(p["band_wave"]) * np.sin(int(p["band_waves"]) * TAU * u)
    return r * np.cos(TAU * u), r * np.sin(TAU * u), w * np.sin(b) + wave


def _shell(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A horn that winds up as it grows: a sea shell."""
    size = np.exp(-float(p["growth"]) * (1 - u))
    a = TAU * float(p["shell_turns"]) * u
    ribs = 1 + float(p["shell_ribs"]) / 100 * np.cos(TAU * 12 * float(p["shell_turns"]) * u)
    tube = float(p["mouth"]) * ribs
    r = size * (1 + tube * np.cos(TAU * v))
    return r * np.cos(a), r * np.sin(a), size * (tube * np.sin(TAU * v) - float(p["spire"]))


KLEIN = ["Bouteille", "En huit"]


def _klein(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    fat = float(p["klein_tube"])
    if int(p["klein"]) == 2:
        a, b = TAU * u, TAU * v
        s8 = fat * (np.cos(a / 2) * np.sin(b) - np.sin(a / 2) * np.sin(2 * b))
        r = 2 + s8
        z = fat * (np.sin(a / 2) * np.sin(b) + np.cos(a / 2) * np.sin(2 * b))
        return r * np.cos(a) / 2, r * np.sin(a) / 2, z / 2
    a = math.pi * u
    c, s = np.cos(a), np.sin(a)
    cv, sv = fat * np.cos(TAU * v), fat * np.sin(TAU * v)
    x = -2 / 15 * c * (3 * cv - 30 * s + 90 * c**4 * s - 60 * c**6 * s + 5 * c * cv * s)
    y = (
        -1
        / 15
        * s
        * (
            3 * cv
            - 3 * c**2 * cv
            - 48 * c**4 * cv
            + 48 * c**6 * cv
            - 60 * s
            + 5 * c * cv * s
            - 5 * c**3 * cv * s
            - 80 * c**5 * cv * s
            + 80 * c**7 * cv * s
        )
    )
    z = 2 / 15 * (3 + 5 * c * s) * sv
    return x / 2, z / 2, y / 2 - 1


def _tube(
    core: np.ndarray, normal: np.ndarray, v: np.ndarray, radius: np.ndarray, du: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A tube about a curve given a step before, at and after each point, (3, 3, ...)."""
    along = core[2] - core[0]
    along = along / np.maximum(np.linalg.norm(along, axis=0), 1e-12)
    normal = normal - (normal * along).sum(axis=0) * along
    normal = normal / np.maximum(np.linalg.norm(normal, axis=0), 1e-12)
    side = np.cross(along, normal, axis=0)
    out = core[1] + radius * (np.cos(TAU * v) * normal + np.sin(TAU * v) * side)
    return out[0], out[1], out[2]


def _knot(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    around, through = int(p["knot_p"]), int(p["knot_q"])
    common = math.gcd(around, through)  # past 1, the knot would run over itself again
    around, through = around // common, through // common
    ring = float(p["knot_ring"])
    eps = 1e-4

    def core(t: np.ndarray) -> np.ndarray:
        r = 1 + ring * np.cos(through * t)
        return np.stack(
            [r * np.cos(around * t), r * np.sin(around * t), -ring * np.sin(through * t)]
        )

    t = TAU * u
    out = np.stack([np.cos(around * t), np.sin(around * t), np.zeros_like(t)])
    normal = core(t) - out  # away from the middle of the torus it winds on
    curve = np.stack([core(t - eps), core(t), core(t + eps)])
    radius = float(p["knot_tube"]) * _section(v, int(p["knot_section"]))
    return _tube(curve, normal, v, radius, eps)


def _spring(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    turns, high, cone = float(p["coils"]), float(p["spring_height"]), float(p["cone"]) / 100
    eps = 1e-5

    def core(w: np.ndarray) -> np.ndarray:
        r = 1 - cone * w
        a = TAU * turns * w
        return np.stack([r * np.cos(a), r * np.sin(a), high * (w - 0.5)])

    a = TAU * turns * u
    normal = np.stack([np.cos(a), np.sin(a), np.zeros_like(a)])
    curve = np.stack([core(u - eps), core(u), core(u + eps)])
    radius = float(p["spring_tube"]) * _section(v, int(p["spring_section"]))
    return _tube(curve, normal, v, radius, eps)


def _helicoid(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    a = TAU * float(p["steps_turns"]) * (u - 0.5)
    r = float(p["steps_inner"]) + (1 - float(p["steps_inner"])) * v
    blades = int(p["blades"])
    if blades > 1:  # several sheets one after the other along v, about the same axis
        part = np.minimum(np.floor(v * blades), blades - 1)
        r = float(p["steps_inner"]) + (1 - float(p["steps_inner"])) * (v * blades - part)
        a = a + TAU * part / blades
    return r * np.cos(a), r * np.sin(a), float(p["steps_height"]) * (u - 0.5)


RELIEFS = ["Ondes croisées", "Ronds dans l'eau", "Montagnes", "Selle", "Cloche", "Tourbillon"]
BASES = ["Carrée", "Ronde"]


def _relief(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    if int(p["base"]) == 2:
        x, y = v * np.cos(TAU * u), v * np.sin(TAU * u)
    else:
        x, y = 2 * u - 1, 2 * v - 1
    f, r = float(p["relief_freq"]), np.hypot(x, y)
    kind = int(p["land"])
    if kind == 1:
        z = np.sin(math.pi * f * x) * np.cos(math.pi * f * y)
    elif kind == 2:
        z = np.cos(TAU * f * r) * np.exp(-1.6 * r)
    elif kind == 3:
        z = 1.6 * fbm(x * f, y * f, int(p["land_detail"]), int(p["_seed"]))
    elif kind == 4:
        z = np.real((x + 1j * y) ** max(round(f), 2))
    elif kind == 5:
        z = 2 * np.exp(-f * f * r * r) - 1
    else:
        z = np.cos(TAU * f * r + 3 * np.arctan2(y, x)) * (1 - np.exp(-6 * r * r)) * 0.7
    return x, y, float(p["land_height"]) * z


def _enneper(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    n, a = int(p["petals"]), TAU * u
    r = float(p["enneper_size"]) * v
    m = 2 * n + 1
    x = r * np.cos(a) - r**m / m * np.cos(m * a)
    y = -r * np.sin(a) - r**m / m * np.sin(m * a)
    return x, y, 2 / (n + 1) * r ** (n + 1) * np.cos((n + 1) * a)


def _superform(u: np.ndarray, v: np.ndarray, p: P) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    def radius(a: np.ndarray, m: float, sharp: float, hollow: float) -> np.ndarray:
        # Gielis: m corners, the sharper the lower `sharp`, the sides hollow past 2
        body = np.abs(np.cos(m * a / 4)) ** hollow + np.abs(np.sin(m * a / 4)) ** hollow
        return np.asarray(np.clip(body, 1e-9, None) ** (-1 / sharp))

    lon, lat = TAU * u, math.pi * (v - 0.5)
    r1 = radius(lon, int(p["corners"]), float(p["sharp"]), float(p["hollow"]))
    r2 = radius(lat, int(p["corners_side"]), float(p["sharp_side"]), float(p["hollow_side"]))
    ring = r1 * r2 * np.cos(lat)
    return ring * np.cos(lon), ring * np.sin(lon), r2 * np.sin(lat)


# the order is the value of the setting `kind`: append only
_CATALOGUE: list[tuple[str, At, list[ParamSpec]]] = [
    (
        "Pendentif",
        _pendant,
        [
            param("arm", "Longueur des bras", 1.05, 0, 4, 0.05),
            param("arm_narrow", "Finesse des bras", 1.0, 0.2, 8, 0.1),
            param("foot", "Anneau", 0.3, 0.02, 2, 0.01),
            param("collar", "Col", 0.42, -1.5, 1.5, 0.02),
            param("lift", "Relevé des bras", 0.5, -3, 3, 0.05),
            param("arm_twist", "Bras tournants", 0.0, -180, 180, 1, "°"),
        ],
    ),
    (
        "Tore",
        _torus,
        [
            param("tube", "Épaisseur du tube", 0.42, 0.03, 1.2, 0.01),
            param("section", "Section", 1, choices=SECTIONS),
            param("section_twist", "Torsion de la section", 0, -20, 20, help="En crans."),
            param("arc", "Ouverture", 360.0, 20, 360, 1, "°"),
            param("bumps", "Bosses", 8, 1, 60),
            param("bumps_depth", "Relief des bosses", 0.0, 0, 80, 1, "%"),
        ],
    ),
    (
        "Sphère",
        _sphere,
        [
            param("square_side", "Profil", 1.0, 0.1, 4, 0.05, help="1 : rond, 0,1 : carré."),
            param("square_top", "Vue de dessus", 1.0, 0.1, 4, 0.05, help="Au-delà de 2 : étoile."),
            param("open_top", "Coupe du haut", 0.0, 0, 95, 1, "%"),
            param("relief", "Relief", 0.0, 0, 90, 1, "%"),
            param("relief_lon", "Bosses autour", 6, 0, 40),
            param("relief_lat", "Bosses en hauteur", 6, 0, 40),
        ],
    ),
    (
        "Vase",
        _vase,
        [
            param("profile", "Profil", 1, choices=PROFILES),
            param("vase_width", "Largeur", 100.0, 20, 250, 1, "%"),
            param("flare", "Évasement du col", 0.0, -0.2, 1.5, 0.05),
            param("ribs", "Côtes", 10.0, 0, 50, 1, "%"),
            param("ribs_twist", "Côtes tournantes", 69.0, -720, 720, 1, "°"),
        ],
    ),
    (
        "Ruban de Möbius",
        _mobius,
        [
            param("half_turns", "Demi-tours", 1, 0, 15, help="1 : le ruban de Möbius."),
            param("band", "Largeur du ruban", 0.9, 0.05, 1.8, 0.05),
            param("band_wave", "Ondulation", 0.0, 0, 1, 0.02),
            param("band_waves", "Vagues", 3, 1, 20),
        ],
    ),
    (
        "Coquillage",
        _shell,
        [
            param("shell_turns", "Tours", 3.0, 0.5, 10, 0.1),
            param("growth", "Croissance", 1.9, 0.2, 6, 0.1),
            param("mouth", "Ouverture", 0.62, 0.1, 1.2, 0.02),
            param("spire", "Hauteur de la spire", 2.1, 0, 6, 0.1),
            param("shell_ribs", "Côtes", 0.0, 0, 30, 1, "%"),
        ],
    ),
    (
        "Bouteille de Klein",
        _klein,
        [
            param("klein", "Forme", 1, choices=KLEIN),
            param("klein_tube", "Épaisseur", 1.0, 0.1, 1.6, 0.05),
        ],
    ),
    (
        "Nœud",
        _knot,
        [
            param("knot_p", "Tours autour du trou", 2, 1, 12),
            param(
                "knot_q",
                "Tours autour du tube",
                3,
                1,
                20,
                help="2 et 4 donnent le même nœud que 1 et 2.",
            ),
            param("knot_ring", "Ampleur", 0.45, 0.05, 0.95, 0.01),
            param("knot_tube", "Épaisseur", 0.17, 0.01, 0.6, 0.01),
            param("knot_section", "Section", 1, choices=SECTIONS),
        ],
    ),
    (
        "Ressort",
        _spring,
        [
            param("coils", "Spires", 6.0, 0.5, 30, 0.5),
            param("spring_height", "Hauteur", 2.4, 0, 8, 0.1),
            param("spring_tube", "Épaisseur", 0.15, 0.01, 0.8, 0.01),
            param("cone", "Conicité", 0.0, -200, 100, 1, "%"),
            param("spring_section", "Section", 1, choices=SECTIONS),
        ],
    ),
    (
        "Escalier en hélice",
        _helicoid,
        [
            param("steps_turns", "Tours", 2.0, 0.1, 12, 0.1),
            param("steps_height", "Hauteur", 2.4, 0, 8, 0.1),
            param("steps_inner", "Vide au centre", 0.0, 0, 0.95, 0.01),
            param("blades", "Pales", 1, 1, 6),
        ],
    ),
    (
        "Relief",
        _relief,
        [
            param("land", "Relief", 1, choices=RELIEFS),
            param("base", "Base", 1, choices=BASES),
            param("land_height", "Hauteur du relief", 0.25, -2, 2, 0.01),
            param("relief_freq", "Fréquence", 2.0, 0.5, 12, 0.1),
            param("land_detail", "Détail", 5, 1, 8, help="Montagnes."),
        ],
    ),
    (
        "Fleur d'Enneper",
        _enneper,
        [
            param("petals", "Pétales", 2, 1, 10, help="Un de plus que ce nombre."),
            param("enneper_size", "Étendue", 1.2, 0.3, 2.2, 0.05),
        ],
    ),
    (
        "Superforme",
        _superform,
        [
            param("corners", "Pointes autour", 6, 0, 24),
            param("sharp", "Rondeur des pointes", 4.0, 0.3, 40, 0.1),
            param("hollow", "Creux", 6.0, 0.3, 40, 0.1),
            param("corners_side", "Pointes de profil", 4, 0, 24),
            param("sharp_side", "Rondeur de profil", 6.0, 0.3, 40, 0.1),
            param("hollow_side", "Creux de profil", 6.0, 0.3, 40, 0.1),
        ],
    ),
]


def _of(kinds: list[int], spec: ParamSpec) -> ParamSpec:
    return spec.model_copy(update={"when": {"kind": kinds}, "group": "Forme"})


SURFACES = [
    Surface(name, at, tuple(_of([k + 1], s) for s in own))
    for k, (name, at, own) in enumerate(_CATALOGUE)
]


# --- what hides what -----------------------------------------------------------------------------

DEPTH_CELLS = 700  # along the larger side of the picture that says what hides what


@numba.njit(cache=True, nogil=True)
def _depth(x: np.ndarray, y: np.ndarray, d: np.ndarray, rows: int, cols: int) -> np.ndarray:
    """The nearest depth at each cell of a grid of triangles (two per face of the mesh)."""
    out = np.full((rows, cols), -np.inf)
    h, w = x.shape
    for i in range(h - 1):
        for j in range(w - 1):
            for half in range(2):
                i2, j2 = (i, j + 1) if half == 0 else (i + 1, j)
                ax, ay, ad = x[i, j], y[i, j], d[i, j]
                bx, by, bd = x[i2, j2], y[i2, j2], d[i2, j2]
                cx, cy, cd = x[i + 1, j + 1], y[i + 1, j + 1], d[i + 1, j + 1]
                area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
                if abs(area) < 1e-12:
                    continue
                for r in range(
                    max(math.ceil(min(ay, by, cy)), 0), min(int(max(ay, by, cy)), rows - 1) + 1
                ):
                    for c in range(
                        max(math.ceil(min(ax, bx, cx)), 0), min(int(max(ax, bx, cx)), cols - 1) + 1
                    ):
                        s = ((c - ax) * (cy - ay) - (cx - ax) * (r - ay)) / area
                        t = ((bx - ax) * (r - ay) - (c - ax) * (by - ay)) / area
                        if s >= -1e-9 and t >= -1e-9 and s + t <= 1 + 1e-9:
                            z = ad + s * (bd - ad) + t * (cd - ad)
                            if z > out[r, c]:
                                out[r, c] = z
    return out


# --- the surface in space, bent, then seen -------------------------------------------------------


class _Body:
    """The surface of the settings, stretched, twisted, tapered and roughened, whatever the
    view: its points about its middle, its size 1."""

    def __init__(self, p: P, seed: int) -> None:
        self.p = {**p, "_seed": seed}
        self.seed = seed
        self.surface = SURFACES[int(p["kind"]) - 1]
        self.mid, self.half = np.zeros((3, 1)), np.ones((3, 1))
        self.whole = 1.0
        u, v = np.meshgrid(np.linspace(0, 1, 241), np.linspace(0, 1, 97))
        raw = self._raw(u, v).reshape(3, -1)
        low, high = raw.min(axis=1, keepdims=True), raw.max(axis=1, keepdims=True)
        self.mid, self.half = (low + high) / 2, np.maximum((high - low) / 2, 1e-9)
        self.whole = float(np.linalg.norm(self.half))
        w = np.linspace(0, 1, 33)
        zero, one = np.zeros_like(w), np.ones_like(w)
        # which edges of the (u, v) square meet: a line there is drawn once, not twice
        self.wraps_u = self._same((zero, w), (one, w), in_order=True)
        self.wraps_v = self._same((w, zero), (w, one), in_order=True)
        self.edge_u = not self._same((zero, w), (one, w), in_order=False)
        self.edge_v = not self._same((w, zero), (w, one), in_order=False)

    def _raw(self, u: np.ndarray, v: np.ndarray) -> np.ndarray:
        return np.stack(self.surface.at(u, v, self.p))

    def _same(
        self, a: tuple[np.ndarray, np.ndarray], b: tuple[np.ndarray, np.ndarray], in_order: bool
    ) -> bool:
        first, second = self.at(*a), self.at(*b)
        if in_order:
            return bool(np.abs(first - second).max() < 1e-3)
        apart = np.linalg.norm(first[:, :, None] - second[:, None, :], axis=0)
        return bool(apart.min(axis=1).max() < 1e-2)

    def at(self, u: np.ndarray, v: np.ndarray) -> np.ndarray:
        """Points (3, N) at u and v, flat arrays."""
        p = self.p
        xyz = (self._raw(u, v) - self.mid) / self.whole
        tall = self.half[2, 0] / self.whole
        level = xyz[2] / max(tall, 1e-6)  # -1 at the bottom, 1 at the top
        grow = np.maximum(1 - float(p["taper"]) / 100 * (level + 1) / 2, 0.0)
        a = math.radians(float(p["twist"])) * (level + 1) / 2
        x = grow * (xyz[0] * np.cos(a) - xyz[1] * np.sin(a))
        y = grow * (xyz[0] * np.sin(a) + xyz[1] * np.cos(a))
        z = xyz[2] * float(p["stretch"]) / 100
        bend = math.radians(float(p["bend"]))
        if abs(bend) > 1e-3 and tall > 1e-6:  # the axis of the height becomes an arc
            r = 2 * tall * float(p["stretch"]) / 100 / bend
            t = z / r
            x, z = r - (r - x) * np.cos(t), (r - x) * np.sin(t)
        rough = float(p["rough"]) / 100
        if rough > 0:
            s = 1 / max(float(p["rough_scale"]) / 100, 0.02)
            # noise of the place in space, not of (u, v): edges that meet still meet
            i, j, k = x * s, y * s, z * s
            x = x + rough * fbm(j + 0.7 * k, k + 0.3 * i, 3, self.seed + 1)
            y = y + rough * fbm(k + 0.7 * i, i + 0.3 * j, 3, self.seed + 2)
            z = z + rough * fbm(i + 0.7 * j, j + 0.3 * k, 3, self.seed + 3)
        return np.stack([x, y, z])


@dataclass
class _Seen:
    """Lines and points as one view shows them: what is in sight, and what is behind."""

    front: list[Line]
    back: list[Line]


GRID = (601, 161)


class _View:
    """The body under one angle."""

    def __init__(self, body: _Body, yaw: float, pitch: float, roll: float, lens: float) -> None:
        self.body, self.lens = body, lens
        a, b, c = math.radians(yaw), math.radians(pitch), math.radians(roll)
        turn = np.array([[math.cos(a), -math.sin(a), 0], [math.sin(a), math.cos(a), 0], [0, 0, 1]])
        # rows: rightwards, upwards, toward the eye
        tilt = np.array([[1, 0, 0], [0, math.sin(b), math.cos(b)], [0, -math.cos(b), math.sin(b)]])
        roll_ = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
        self.turn = roll_ @ tilt @ turn
        self.u, self.v = np.meshgrid(np.linspace(0, 1, GRID[0]), np.linspace(0, 1, GRID[1]))
        z, d = self.at(self.u, self.v)
        self.grid, self.depth = z, d
        self.low = complex(z.real.min(), z.imag.min())
        self.span = complex(z.real.max(), z.imag.max()) - self.low
        self.scale = (DEPTH_CELLS - 1) / max(self.span.real, self.span.imag, 1e-9)
        g = (z - self.low) * self.scale
        rows, cols = int(self.span.imag * self.scale) + 2, int(self.span.real * self.scale) + 2
        near = _depth(g.real.copy(), g.imag.copy(), d, rows, cols)
        # the farthest of the neighbours: on a slope, a line is not hidden by its own surface
        self.near = ndimage.minimum_filter(near, 3)
        self.slack = 0.012 * float(d.max() - d.min() + abs(self.span))

    def place(self, xyz: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        right, up, toward = self.turn @ xyz
        nearer = 1 / (1 - self.lens * toward)  # the lens: what is near grows
        return (right - 1j * up) * nearer, toward

    def at(self, u: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The points of the surface on the page, and how near the eye they are."""
        z, d = self.place(self.body.at(np.ravel(u), np.ravel(v)))
        return z.reshape(u.shape), d.reshape(u.shape)

    def seen(self, z: np.ndarray, d: np.ndarray) -> np.ndarray:
        g = (z - self.low) * self.scale
        row = np.clip(np.rint(g.imag).astype(np.int64), 0, self.near.shape[0] - 1)
        col = np.clip(np.rint(g.real).astype(np.int64), 0, self.near.shape[1] - 1)
        return np.asarray(d >= self.near[row, col] - self.slack)

    def dark(self, u: np.ndarray, v: np.ndarray, light: np.ndarray) -> np.ndarray:
        """How dark the surface is at u, v, 0 to 1, under a light from the direction `light`
        (rightwards, upwards, toward the eye)."""
        e = 1e-3
        du = self.body.at(np.minimum(u + e, 1), v) - self.body.at(np.maximum(u - e, 0), v)
        dv = self.body.at(u, np.minimum(v + e, 1)) - self.body.at(u, np.maximum(v - e, 0))
        n = self.turn @ np.cross(du, dv, axis=0)
        n = n / np.maximum(np.linalg.norm(n, axis=0), 1e-12)
        n = n * np.where(n[2] < 0, -1, 1)  # the side the eye sees
        return np.asarray(np.clip(1 - np.maximum(light @ n, 0), 0, 1))

    def split(
        self, u: np.ndarray, v: np.ndarray, keep: np.ndarray | None = None
    ) -> tuple[list[Line], list[Line]]:
        """The parts of a curve of the surface in sight, and those behind it."""
        z, d = self.at(u, v)
        if np.abs(np.diff(z)).sum() < 1e-4:
            return [], []  # a pole
        shown = self.seen(z, d)
        kept = np.ones(len(z), dtype=bool) if keep is None else keep
        return _runs(z, shown & kept), _runs(z, ~shown & kept)


def _runs(z: Line, kept: np.ndarray) -> list[Line]:
    edges = np.flatnonzero(np.diff(kept.astype(np.int8), prepend=0, append=0))
    return [z[a:b] for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a > 2]


# --- what draws it -------------------------------------------------------------------------------

RENDERS = [
    "Maillage",
    "Nuage de points",
    "Lignes en travers",
    "Lignes en long",
    "Diagonales",
    "Spirale",
    "Tranches",
    "Ombré",
    "Contour seul",
]
MESH, CLOUD, ACROSS, ALONG, DIAGONAL, SPIRAL, SLICES, SHADED, OUTLINE = range(1, 10)
AXES = ["Hauteur", "Largeur", "Profondeur"]
VIEWS = ["Une vue", "Trois vues", "Quatre vues", "Rotation en images"]
FINE = 1201  # points along one line

Curve = tuple[np.ndarray, np.ndarray]


def _ruled(body: _Body, across: int, along: int) -> list[Curve]:
    """Lines of the two families of the surface, `across` of constant u, `along` of constant
    v; where the surface closes on itself, its first line is its last."""
    fine = np.linspace(0, 1, FINE)
    us: np.ndarray = (
        np.arange(across + (0 if body.wraps_u else 1)) / max(across, 1) if across else fine[:0]
    )
    vs: np.ndarray = (
        np.arange(along + (0 if body.wraps_v else 1)) / max(along, 1) if along else fine[:0]
    )
    out = [(np.full_like(fine, k), fine) for k in us]
    return out + [(fine, np.full_like(fine, k)) for k in vs]


def _wrapped(u: np.ndarray, v: np.ndarray) -> list[Curve]:
    """A curve whose u runs past 1, cut where it comes back to 0."""
    turn = np.floor(u + 1e-9)
    cuts = np.flatnonzero(np.diff(turn)) + 1
    return [
        (a - np.floor(a[len(a) // 2]), b)
        for a, b in zip(np.split(u, cuts), np.split(v, cuts), strict=True)
        if len(a) > 2
    ]


def _curves(body: _Body, p: P) -> list[Curve]:
    render = int(p["render"])
    across, along = int(p["across"]), int(p["along"])
    if render == MESH:
        return _ruled(body, across, along)
    if render == ACROSS:
        return _ruled(body, across, 0)
    if render == ALONG:
        return _ruled(body, 0, along)
    t = np.linspace(0, 1, FINE)
    if render == DIAGONAL:
        out: list[Curve] = []
        slant = float(p["slant"])
        for way in (1, -1) if bool(p["both_ways"]) else (1,):
            for k in range(across):
                u = k / across + way * slant * t
                if body.wraps_u:
                    out += [(np.clip(a, 0, 1), b) for a, b in _wrapped(u + 100, t)]
                else:
                    u = u if way * slant > 0 else u + abs(slant)
                    u = np.mod(u, 1)
                    cuts = np.flatnonzero(np.abs(np.diff(u)) > 0.5) + 1
                    parts = zip(np.split(u, cuts), np.split(t, cuts), strict=True)
                    out += [(a, b) for a, b in parts if len(a) > 2]
        return out
    # a spiral: one line all over the surface, wound around the way that closes
    turns = int(p["windings"])
    t = np.linspace(0, 1, max(turns * 180, FINE))
    wound = np.mod(turns * t, 1)
    if body.wraps_u or body.wraps_v:
        return [(wound, t)] if body.wraps_u else [(t, wound)]
    return [(1 - np.abs(1 - 2 * np.mod(turns * t / 2, 1)), t)]  # back and forth


def _halton(k: np.ndarray) -> np.ndarray:
    """0 to 1, each next one far from the ones before: which line of a shading goes first."""
    out, f = np.zeros(len(k)), 0.5
    k = k.astype(np.int64).copy()
    while k.any():
        out += f * (k & 1)
        k >>= 1
        f /= 2
    return out


def _on_grid(view: _View, values: np.ndarray, levels: np.ndarray) -> list[Curve]:
    """The curves of the surface where a value known on the grid of the view has a level."""
    rows, cols = values.shape
    out = []
    for ln in iso_lines(values, levels, offset=0.0, min_points=3):
        out.append((np.clip(ln.real / (cols - 1), 0, 1), np.clip(ln.imag / (rows - 1), 0, 1)))
    return out


def _outline(view: _View) -> list[Curve]:
    """Where the surface turns away from the eye, and its free edges."""
    z = view.grid
    du, dv = np.gradient(z, axis=1), np.gradient(z, axis=0)
    facing = du.real * dv.imag - du.imag * dv.real
    size = np.abs(du) * np.abs(dv)
    # by the sine of the angle: it crosses zero cleanly, however stretched the grid is there
    out = _on_grid(view, facing / np.maximum(size, 1e-12), np.array([0.0]))
    t = np.linspace(0, 1, FINE)
    if view.body.edge_u:
        out += [(np.full_like(t, k), t) for k in (0.0, 1.0)]
    if view.body.edge_v:
        out += [(t, np.full_like(t, k)) for k in (0.0, 1.0)]
    return out


def _points(view: _View, count: int, rng: np.random.Generator) -> tuple[np.ndarray, np.ndarray]:
    """Points spread evenly over the surface itself: seen edge on, they gather, and the
    outline shows without a line. Those in sight, and those behind."""
    u, v = rng.random((2, count * 12))
    e = 1e-3
    here = view.body.at(u, v)
    du, dv = view.body.at(u + e, v) - here, view.body.at(u, v + e) - here
    area = np.linalg.norm(np.cross(du, dv, axis=0), axis=0)
    kept = np.flatnonzero(rng.random(len(u)) * np.percentile(area, 99) < area)[: count * 2]
    z, d = view.place(here[:, kept])
    shown = view.seen(z, d)
    return z[shown][:count], z[~shown][:count]


def _draw(view: _View, p: P, rng: np.random.Generator, share: int) -> _Seen:
    out = _Seen([], [])
    render = int(p["render"])

    def add(curves: list[Curve], keep: list[np.ndarray] | None = None) -> None:
        for i, (u, v) in enumerate(curves):
            front, back = view.split(u, v, None if keep is None else keep[i])
            out.front += front
            out.back += back

    if render == SLICES:
        axis = {1: 2, 2: 0, 3: 1}[int(p["axis"])]
        xyz = view.body.at(view.u.ravel(), view.v.ravel())[axis].reshape(view.u.shape)
        n = int(p["slices"])
        low, high = float(xyz.min()), float(xyz.max())
        if high - low > 1e-6:
            add(_on_grid(view, xyz, low + (np.arange(n) + 0.5) / n * (high - low)))
    elif render == SHADED:
        a, b = math.radians(float(p["light"])), math.radians(float(p["light_height"]))
        light = np.array([math.cos(a) * math.cos(b), math.sin(a) * math.cos(b), math.sin(b)])
        ways = int(p["shade_lines"])
        families = []
        if ways in (1, 3):
            families.append(_ruled(view.body, int(p["across"]), 0))
        if ways in (2, 3):
            families.append(_ruled(view.body, 0, int(p["along"])))
        for lines in families:
            # each line has a darkness from which it is drawn: the darker, the more lines
            first = _halton(np.arange(len(lines))) * 0.9 + 0.05
            keep = [
                view.dark(u, v, light) ** float(p["shade_contrast"]) > first[i]
                for i, (u, v) in enumerate(lines)
            ]
            add(lines, keep)
    elif render not in (CLOUD, OUTLINE):
        add(_curves(view.body, p))
    if render == OUTLINE or bool(p["outline"]):
        add(_outline(view))
    if render == CLOUD:
        front, back = _points(view, max(int(p["points"]) // share, 1), rng)
        out.front += [z[None] for z in front]
        out.back += [z[None] for z in back]
    if bool(p["cage"]):
        out.front += _cage(view)
    return out


def _edges(view: _View) -> list[tuple[np.ndarray, np.ndarray]]:
    """The twelve edges of the box the surface fits in, on the page, and how near they are."""
    xyz = view.body.at(view.u.ravel(), view.v.ravel())
    low, high = xyz.min(axis=1), xyz.max(axis=1)
    out = []
    t = np.linspace(0, 1, 400)
    for axis in range(3):
        others = [k for k in range(3) if k != axis]
        for i in range(4):
            edge = np.empty((3, len(t)))
            edge[axis] = low[axis] + t * (high[axis] - low[axis])
            edge[others[0]] = (low if i & 1 else high)[others[0]]
            edge[others[1]] = (low if i & 2 else high)[others[1]]
            out.append(view.place(edge))
    return out


def _cage(view: _View) -> list[Line]:
    """The box the surface fits in, drawn where nothing hides it."""
    out: list[Line] = []
    for z, d in _edges(view):
        if np.abs(np.diff(z)).sum() < 1e-4:
            continue  # seen from its end
        g = (z - view.low) * view.scale
        off = (g.real < 0) | (g.imag < 0)
        off |= (g.real > view.near.shape[1] - 1) | (g.imag > view.near.shape[0] - 1)
        out += _runs(z, off | view.seen(z, d))
    return out


def _axes(sheet: Sheet, at: complex, size: float, turn: np.ndarray) -> None:
    """The three axes as this view shows them, a named disc at the end of each."""
    ends = (turn[0] - 1j * turn[1]) * size
    r = size * 0.24
    for name, end in zip("XYZ", ends, strict=True):
        if abs(end) > r:  # an axis along the sight is a disc alone, at the middle
            start = end / abs(end) * (r if min(abs(ends)) <= r else 0)
            sheet.line(np.array([at + start, at + end - end / abs(end) * r]))
        else:
            end = 0j
        sheet.circle((at + end).real, (at + end).imag, r)
        sheet.text(name, (at + end).real, (at + end).imag, size=r * 1.1, align="center")


def _angles(p: P) -> list[tuple[float, float]]:
    yaw, pitch = float(p["yaw"]), float(p["pitch"])
    views = int(p["views"])
    if views == 2:
        return [(yaw, pitch), (0.0, 0.0), (0.0, 90.0)]  # from the front, from above
    if views == 3:
        return [(yaw, pitch), (0.0, 0.0), (90.0, 0.0), (0.0, 90.0)]
    if views == 4:
        n, whole = int(p["frames"]), float(p["frames_turn"])
        return [(yaw + whole * k / n, pitch) for k in range(n)]
    return [(yaw, pitch)]


def _extent(view: _View, cage: bool) -> tuple[complex, complex]:
    """The corner and the size of what a view draws: the surface, or the box around it."""
    if not cage:
        return view.low, view.span
    z = np.concatenate([z for z, _ in _edges(view)])
    low = complex(z.real.min(), z.imag.min())
    return low, complex(z.real.max(), z.imag.max()) - low


def _scale(cell: tuple[float, float], spans: list[complex], air: float) -> float:
    return min(
        min(cell[0] * air / max(v.real, 1e-9), cell[1] * air / max(v.imag, 1e-9)) for v in spans
    )


def _solid(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    w, h = x1 - x0, y1 - y0
    body = _Body(p, seed_of(rng))
    lens = 0.9 * float(p["lens"]) / 100
    views = [_View(body, a, b, float(p["roll"]), lens) for a, b in _angles(p)]
    extents = [_extent(v, bool(p["cage"])) for v in views]
    spans = [span for _, span in extents]
    n = len(views)
    axes = min(w, h) * 0.07 if bool(p["axes"]) else 0.0
    under = w >= h  # the axes under the views, or at their right on an upright sheet
    room = (w, h - 3.2 * axes) if under and n <= 3 else (w - 3.2 * axes, h) if n <= 3 else (w, h)
    if n > 3:
        axes = 0.0  # no room of their own in a table of views
    air = 0.9 if n > 1 else 0.999  # a finer curve than the grid measured may bulge
    # the table of views that draws them largest; three stay in line, as on a blueprint
    tables = [(n, 1) if under else (1, n)] if n <= 3 else [(c, -(-n // c)) for c in range(1, n + 1)]
    cols, rows = max(tables, key=lambda t: _scale((room[0] / t[0], room[1] / t[1]), spans, air))
    cell = (room[0] / cols, room[1] / rows)
    k = _scale(cell, spans, air)
    dot = float(p["dot"]) / 2 * np.exp(1j * np.linspace(0, TAU, 9))
    behind = int(p["behind"])
    for i, view in enumerate(views):
        corner = complex(x0 + (i % cols) * cell[0], y0 + (i // cols) * cell[1])
        centre = corner + complex(*cell) / 2
        shift = centre - k * (extents[i][0] + extents[i][1] / 2)
        seen = _draw(view, p, rng, n)

        def placed(lines: list[Line], shift: complex = shift) -> list[Line]:
            on = [ln * k + shift for ln in lines]
            return clip_box([ln[0] + dot if len(ln) == 1 else ln for ln in on], frame)

        sheet.layer(1, name="Surface")
        sheet.lines(placed(seen.front))
        if not bool(p["hidden"]):
            if behind == 2:
                sheet.layer(2, name="Arrière")
            sheet.lines(placed(seen.back))
        if axes:
            sheet.layer(1)
            at = (
                complex(centre.real, y1 - 1.5 * axes)
                if under
                else complex(x1 - 1.5 * axes, centre.imag)
            )
            _axes(sheet, at, axes * 1.15, view.turn)


def _grouped(group: str, *specs: tuple[ParamSpec, dict[str, list[int]] | None]) -> list[ParamSpec]:
    return [s.model_copy(update={"group": group, "when": when}) for s, when in specs]


SOLID = Effect(
    "solid",
    "Surface 3D",
    "Géométrie",
    "Une surface dans l'espace : treize formes, chacune avec ses réglages, en maillage, en "
    "points, en spirale, en tranches ou ombrée, déformée, sous une vue ou plusieurs.",
    [
        *_grouped(
            "Forme",
            (
                param("kind", "Surface", 1, choices=[s.name for s in SURFACES], editor="surface"),
                None,
            ),
            (param("lobes", "Lobes", 4, 1, 24, 1), {"kind": [1, 4]}),
        ),
        *(spec for s in SURFACES for spec in s.params),
        *_grouped(
            "Rendu",
            (param("render", "Rendu", 1, choices=RENDERS), None),
            (
                param(
                    "shade_lines",
                    "Lignes de l'ombre",
                    3,
                    choices=["En travers", "En long", "Les deux"],
                ),
                {"render": [SHADED]},
            ),
            (
                param("across", "Lignes en travers", 96, 2, 400, 1),
                {"render": [MESH, ACROSS, DIAGONAL, SHADED]},
            ),
            (
                param("along", "Lignes en long", 20, 2, 300, 1),
                {"render": [MESH, ALONG, SHADED]},
            ),
            (param("slant", "Pente", 0.5, 0.05, 6, 0.05, "tours"), {"render": [DIAGONAL]}),
            (param("both_ways", "Dans les deux sens", True), {"render": [DIAGONAL]}),
            (param("windings", "Tours de la spirale", 60, 2, 400, 1), {"render": [SPIRAL]}),
            (param("slices", "Tranches", 50, 2, 300, 1), {"render": [SLICES]}),
            (param("axis", "Couper selon", 1, choices=AXES), {"render": [SLICES]}),
            (
                param("points", "Points", 3000, 100, 20000, 100, help="Au plus, vues comprises."),
                {"render": [CLOUD]},
            ),
            (param("dot", "Taille des points", 0.6, 0.2, 5, 0.1, "mm"), {"render": [CLOUD]}),
            (param("light", "Lumière, direction", 135.0, -180, 180, 5, "°"), {"render": [SHADED]}),
            (param("light_height", "Lumière, hauteur", 35.0, 0, 90, 5, "°"), {"render": [SHADED]}),
            (param("shade_contrast", "Contraste", 1.3, 0.2, 5, 0.1), {"render": [SHADED]}),
            (
                param("outline", "Contour", False, help="Le bord de la forme, d'un trait."),
                {"render": [k for k in range(1, len(RENDERS) + 1) if k != OUTLINE]},
            ),
            (param("hidden", "Cacher l'arrière", True), None),
            (
                param(
                    "behind",
                    "Encre de l'arrière",
                    1,
                    choices=["La même", "Une autre"],
                    help="Avec « Stylos de l'effet ».",
                ),
                {"hidden": [0]},
            ),
        ),
        *_grouped(
            "Vue",
            (param("yaw", "Rotation", 30.0, -180, 180, 1, "°"), None),
            (
                param(
                    "pitch", "Inclinaison", 40.0, -90, 90, 1, "°", "0 : de face, 90 : de dessus."
                ),
                None,
            ),
            (param("roll", "Pencher", 0.0, -180, 180, 1, "°"), None),
            (param("lens", "Perspective", 0.0, 0, 100, 1, "%"), None),
            (param("views", "Vues", 1, choices=VIEWS), None),
            (param("frames", "Images", 6, 2, 24, 1), {"views": [4]}),
            (param("frames_turn", "Tour complet", 360.0, 10, 360, 5, "°"), {"views": [4]}),
            (param("axes", "Axes", False), {"views": [1, 2]}),
            (param("cage", "Boîte autour", False), None),
            (margin_param(), None),
        ),
        *_grouped(
            "Déformer",
            (param("stretch", "Étirer la hauteur", 100.0, 5, 400, 5, "%"), None),
            (param("twist", "Tordre", 0.0, -720, 720, 5, "°"), None),
            (param("taper", "Effiler le haut", 0.0, -150, 100, 1, "%"), None),
            (param("bend", "Courber", 0.0, -300, 300, 5, "°"), None),
            (param("rough", "Rugosité", 0.0, 0, 40, 1, "%"), None),
            (param("rough_scale", "Taille des bosses", 40.0, 3, 200, 1, "%"), None),
        ),
    ],
    _solid,
)

QUICK: dict[str, dict[str, ParamValue]] = {"solid": {"across": 8, "along": 4}}
