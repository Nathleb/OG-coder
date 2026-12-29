"""Generators: modules that declare their parameters and return polylines (GEN-1, GEN-2).

A generator works on the preprocessed image (float array, 0 is black) and
the zone of its layer (GEN-4, boolean array), and returns lines in pixel
units, x right and y down, the image covering [0, width] x [0, height]. The
interface builds its settings from `spec`. The full list is `techniques.GENERATORS`.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import contourpy
import numpy as np
from numba import njit
from pydantic import BaseModel, ConfigDict, Field
from skan import Skeleton, summarize
from skimage import morphology

from .lineops import flatten, unflatten
from .model import Line

ParamValue = float | int | bool | str
MAX_TEXT = 100_000  # characters of a text parameter: a whole .txt file for a text portrait


class ParamSpec(BaseModel):
    name: str
    label: str
    type: Literal["float", "int", "bool", "text"]
    default: ParamValue
    min: float | None = None
    max: float | None = None
    step: float | None = None
    unit: str = ""
    help: str = ""
    # an int parameter may name its values: choices[0] is min, choices[1] is min + 1, ...
    choices: list[str] | None = None
    # shown only when each of these other settings has one of these values: the settings of
    # one surface among several, say
    when: dict[str, list[int]] | None = None
    group: str = ""  # the heading it is under, for an effect with many settings
    editor: str = ""  # a text edited by a tool of the interface, not typed ("motif")


class GeneratorChoice(BaseModel):
    """A technique of the Tracés step and its settings (GEN-3)."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    id: str = "centerline"
    params: dict[str, ParamValue] = Field(default_factory=dict)
    locks: list[str] = Field(default_factory=list, max_length=500)  # settings chance keeps


class GeneratorSpec(BaseModel):
    id: str
    name: str
    description: str
    params: list[ParamSpec]


MM_PER_PX = "mm_per_px"  # the size of a pixel on paper, given to the techniques that ask


@dataclass(frozen=True)
class Generator:
    spec: GeneratorSpec
    run: Callable[[np.ndarray, np.ndarray, dict[str, ParamValue]], list[Line]]
    # its settings in mm (a pen width) need the size of a pixel on paper: its values then
    # hold it under MM_PER_PX, placement included, and a placement change recomputes it
    mm: bool = False
    # a quick preview on a smaller image keeps its look (draft_settings): false when the
    # technique counts in pixels in ways its settings do not say
    draft: bool = True

    def generate(
        self,
        gray: np.ndarray,
        given: dict[str, ParamValue] | None = None,
        zone: np.ndarray | None = None,
        mm_per_px: float = 1.0,
    ) -> list[Line]:
        zone = np.ones(gray.shape, dtype=bool) if zone is None else zone
        return self.run(gray, zone, self.values(given or {}, mm_per_px))

    def values(self, given: dict[str, ParamValue], mm_per_px: float = 1.0) -> dict[str, ParamValue]:
        out = clamp_values(self.spec.params, given)
        if self.mm:
            out[MM_PER_PX] = float(mm_per_px)
        return out


def _number(value: ParamValue, default: ParamValue) -> float:
    """A setting as a finite number; a text or a value that is not finite gives the default."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        num = math.nan
    return num if math.isfinite(num) else float(default)


def clamp_values(params: list[ParamSpec], given: dict[str, ParamValue]) -> dict[str, ParamValue]:
    """Declared parameters only, defaults filled in, numbers clamped to their bounds."""
    out: dict[str, ParamValue] = {}
    for p in params:
        v = given.get(p.name, p.default)
        if p.type == "bool":
            out[p.name] = bool(v)
            continue
        if p.type == "text":
            out[p.name] = str(v)[:MAX_TEXT]
            continue
        num = _number(v, p.default)
        if p.min is not None:
            num = max(num, p.min)
        if p.max is not None:
            num = min(num, p.max)
        out[p.name] = round(num) if p.type == "int" else num
    return out


THRESHOLD = ParamSpec(
    name="threshold",
    label="Seuil",
    type="float",
    default=55,
    min=0,
    max=100,
    step=1,
    unit="%",
    help="Les pixels plus sombres que ce gris sont de l'encre. 55 % reprend l'ancienne chaîne.",
)
SPECKS = ParamSpec(
    name="specks",
    label="Taches",
    type="int",
    default=0,
    min=0,
    max=10000,
    step=5,
    unit="px²",
    help="Efface les taches isolées et bouche les trous de moins de cette surface, "
    "avant la vectorisation. 0 : désactivé.",
)


def zone_mask(gray: np.ndarray, darker_than: float, lighter_than: float) -> np.ndarray:
    """GEN-4: pixels darker than A % and at least as light as B %. Pure black is in a band from
    0 %, pure white in one up to 100 %, and two bands that meet share no pixel."""
    below = gray <= 1.0 if darker_than >= 100 else gray < darker_than / 100
    return np.asarray(below & (gray >= lighter_than / 100))


def ink_mask(gray: np.ndarray, zone: np.ndarray, threshold: float, specks: int) -> np.ndarray:
    """Dark pixels of the zone, without specks and holes smaller than `specks` px² (NET-1)."""
    mask = (gray < threshold / 100) & zone
    if specks > 0:
        mask = morphology.remove_small_objects(mask, max_size=specks - 1)
        mask = morphology.remove_small_holes(mask, max_size=specks - 1)
    return np.asarray(mask, dtype=bool)


def _contours(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    mask = ink_mask(gray, zone, float(v["threshold"]), int(v["specks"]))
    padded = np.pad(mask, 1).astype(np.float32)  # closes the shapes that touch the border
    # pixel (i, j) covers [j, j + 1] x [i, i + 1]; undo the padding
    return iso_lines(padded, np.array([0.5]), offset=-0.5)


CONTOURS = Generator(
    GeneratorSpec(
        id="contours",
        name="Contours par seuil",
        description="Contours fermés des zones plus sombres que le seuil.",
        params=[THRESHOLD, SPECKS],
    ),
    _contours,
)

SPURS = ParamSpec(
    name="spurs",
    label="Branches min",
    type="float",
    default=10,
    min=0,
    max=200,
    step=1,
    unit="px",
    help="Supprime les petites branches qui partent d'un trait (barbules du squelette) et les "
    "traits isolés plus courts que cette longueur. Principale source de petits tracés. "
    "0 : désactivé.",
)
PRUNE_PASSES = 3  # removing a spur can turn the branch it hung on into a new spur


# Zhang-Suen thinning as scikit-image does it (BSD-3-Clause, skimage/morphology/
# _skeletonize_various_cy.pyx): for each pattern of the 8 neighbours, 1 removes the pixel in
# the first sub-step, 2 in the second, 3 in both. Neighbour bits: NW 1, N 2, NE 4, E 8,
# SE 16, S 32, SW 64, W 128.
_THIN_LUT = np.array(
    [
        0,
        0,
        0,
        1,
        0,
        0,
        1,
        3,
        0,
        0,
        3,
        1,
        1,
        0,
        1,
        3,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        2,
        0,
        2,
        0,
        3,
        0,
        3,
        3,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        3,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        2,
        0,
        0,
        0,
        3,
        0,
        2,
        2,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        2,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        2,
        0,
        0,
        0,
        2,
        0,
        0,
        0,
        3,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        3,
        0,
        0,
        0,
        3,
        0,
        2,
        0,
        0,
        0,
        3,
        1,
        0,
        0,
        1,
        3,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        1,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        1,
        3,
        1,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        2,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        2,
        3,
        1,
        3,
        0,
        0,
        1,
        3,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        1,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        2,
        3,
        0,
        1,
        0,
        0,
        0,
        1,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        0,
        3,
        3,
        0,
        1,
        0,
        0,
        0,
        0,
        2,
        2,
        0,
        0,
        2,
        0,
        0,
        0,
    ],
    dtype=np.uint8,
)


@njit(cache=True)
def _neighbours(img: np.ndarray, r: int, c: int) -> int:
    h, w = img.shape
    code, bit = 0, 1
    for dr, dc in ((-1, -1), (-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1)):
        rr, cc = r + dr, c + dc
        if 0 <= rr < h and 0 <= cc < w and img[rr, cc]:
            code |= bit
        bit <<= 1
    return code


@njit(cache=True)
def _thin_kernel(mask: np.ndarray, lut: np.ndarray) -> np.ndarray:
    img = mask.copy()
    h, w = img.shape
    cand = np.empty((h * w, 2), np.int64)  # the pixels that may go: on the border of the ink
    m = 0
    for r in range(h):
        for c in range(w):
            if img[r, c] and _neighbours(img, r, c) != 255:
                cand[m, 0], cand[m, 1] = r, c
                m += 1
    seen = np.zeros((h, w), np.bool_)
    gone = np.empty((h * w, 2), np.int64)
    nxt = np.empty((h * w, 2), np.int64)
    changed = True
    while changed:
        changed = False
        for step in (1, 2):
            k = 0
            for i in range(m):  # decided on the image as the sub-step found it
                r, c = cand[i, 0], cand[i, 1]
                if img[r, c] and lut[_neighbours(img, r, c)] & step:
                    gone[k, 0], gone[k, 1] = r, c
                    k += 1
            if k == 0:
                continue
            changed = True
            for i in range(k):
                img[gone[i, 0], gone[i, 1]] = False
            # next candidates: the ones still inked, and the ink around what went
            n = 0
            for i in range(m):
                r, c = cand[i, 0], cand[i, 1]
                if img[r, c] and not seen[r, c]:
                    seen[r, c] = True
                    nxt[n, 0], nxt[n, 1] = r, c
                    n += 1
            for i in range(k):
                for dr in range(-1, 2):
                    for dc in range(-1, 2):
                        rr, cc = gone[i, 0] + dr, gone[i, 1] + dc
                        if 0 <= rr < h and 0 <= cc < w and img[rr, cc] and not seen[rr, cc]:
                            seen[rr, cc] = True
                            nxt[n, 0], nxt[n, 1] = rr, cc
                            n += 1
            for i in range(n):
                seen[nxt[i, 0], nxt[i, 1]] = False
            cand, nxt = nxt, cand
            m = n
    return img


def thin(mask: np.ndarray) -> np.ndarray:
    """The same pixels as skimage's `skeletonize`, each sub-step visiting only the border of
    the ink instead of the whole image: several times faster on thick strokes."""
    return _thin_kernel(np.ascontiguousarray(mask, dtype=np.bool_), _THIN_LUT)


def _centerline(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    mask = ink_mask(gray, zone, float(v["threshold"]), int(v["specks"]))
    skel = thin(mask)
    if skel.sum() < 2:
        return []
    min_len = float(v["spurs"])
    sk = Skeleton(skel)
    for _ in range(PRUNE_PASSES if min_len > 0 else 0):
        summary = summarize(sk, separator="_")
        # 0: isolated line, 1: line with a free end (spur)
        short = (summary.branch_type <= 1) & (summary.branch_distance < min_len)
        if not short.any() or short.all():
            break
        sk = sk.prune_paths(summary.index[short])
    lines = []
    for i in range(sk.n_paths):
        rc = sk.path_coordinates(i)
        if len(rc) >= 2:
            # pixel (i, j) covers [j, j + 1] x [i, i + 1]: its centre is (j + 0.5, i + 0.5)
            lines.append((rc[:, 1] + 0.5) + 1j * (rc[:, 0] + 0.5))
    return lines


CENTERLINE = Generator(
    GeneratorSpec(
        id="centerline",
        name="Ligne centrale",
        # replaces autotrace -centerline
        description="Axe des traits sombres, pour un dessin au trait ou une gravure scannée.",
        params=[THRESHOLD, SPECKS, SPURS],
    ),
    _centerline,
)


def runs(inside: np.ndarray) -> list[tuple[int, int]]:
    """(start, end) index pairs of the True runs, end exclusive."""
    edges = np.diff(np.concatenate([[0], inside.astype(np.int8), [0]]))
    return list(zip(np.flatnonzero(edges == 1), np.flatnonzero(edges == -1), strict=True))


GOLDEN = (5**0.5 - 1) / 2


def hatch_pass(
    gray: np.ndarray, zone: np.ndarray, angle: float, spacing: float, follow: bool
) -> list[Line]:
    h, w = gray.shape
    a = np.deg2rad(angle)
    u = complex(np.cos(a), np.sin(a))  # along the lines
    n = u * 1j  # across the lines
    centre = complex(w / 2, h / 2)
    half = float(np.hypot(w, h)) / 2
    t = np.arange(-half, half, 0.5)
    lines: list[Line] = []
    for k in range(int(-half // spacing), int(half // spacing) + 1):
        pts = centre + n * (k * spacing) + u * t
        col, row = np.floor(pts.real).astype(int), np.floor(pts.imag).astype(int)
        inside = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        if not inside.any():
            continue
        r, c = row[inside], col[inside]
        draw = zone[r, c]
        if follow:
            # line k is drawn where the grey is darker than its own level, levels spread
            # evenly over [0, 1): in a grey g a share 1 - g of the lines is drawn
            draw &= gray[r, c] < (k * GOLDEN) % 1.0
        ok = np.zeros(len(pts), dtype=bool)
        ok[inside] = draw
        for start, end in runs(ok):
            if end - start >= 2:
                lines.append(np.array([pts[start], pts[end - 1]]))
    return lines


def _hatching(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    angle, spacing, follow = float(v["angle"]), float(v["spacing"]), bool(v["follow"])
    lines = hatch_pass(gray, zone, angle, spacing, follow)
    if v["crossed"]:
        lines += hatch_pass(gray, zone, angle + 90, spacing, follow)
    return lines


HATCHING = Generator(
    GeneratorSpec(
        id="hatching",
        name="Hachures",
        description="Lignes parallèles dans la zone du calque, plus serrées dans les "
        "sombres quand la densité suit le gris.",
        params=[
            ParamSpec(
                name="angle",
                label="Angle",
                type="float",
                default=45,
                min=-180,
                max=180,
                step=5,
                unit="°",
                help="Direction des lignes : 0 horizontal, 90 vertical.",
            ),
            ParamSpec(
                name="spacing",
                label="Espacement",
                type="float",
                default=6,
                min=1,
                max=100,
                step=0.5,
                unit="px",
                help="Écart entre deux lignes voisines, au plus serré (dans le noir).",
            ),
            ParamSpec(
                name="follow",
                label="Densité selon le gris",
                type="bool",
                default=True,
                help="Plus de lignes dans les sombres, moins dans les clairs. Décoché : un "
                "aplat régulier sur toute la zone.",
            ),
            ParamSpec(
                name="crossed",
                label="Croisées",
                type="bool",
                default=False,
                help="Ajoute une seconde série de lignes à angle droit.",
            ),
        ],
    ),
    _hatching,
)


def clip_to_mask(lines: list[Line], mask: np.ndarray) -> list[Line]:
    """Keep the parts of the lines whose points fall in the mask."""
    if mask.all():
        return lines
    pts = flatten(lines)  # every point at once: a contour map has thousands of lines
    if pts is None:
        return []
    h, w = mask.shape
    col = np.clip(np.floor(pts.z.real).astype(np.int64), 0, w - 1)
    row = np.clip(np.floor(pts.z.imag).astype(np.int64), 0, h - 1)
    return unflatten(pts, mask[row, col])


def _levels(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    n = int(v["levels"])
    low, high = sorted((float(v["low"]) / 100, float(v["high"]) / 100))
    levels = np.linspace(low, high, n) if n > 1 else np.array([(low + high) / 2])
    return clip_to_mask(iso_lines(gray, levels), zone)


def iso_lines(
    values: np.ndarray, levels: np.ndarray, offset: float = 0.5, min_points: int = 2
) -> list[Line]:
    """The lines where `values` equal each level. Sample (i, j) sits at (j, i) + offset: 0.5
    puts it at its pixel's centre, -0.5 undoes a padding of one. contourpy, in C++, is about
    10 times faster than skimage's find_contours on a large image."""
    gen = contourpy.contour_generator(
        z=np.asarray(values, dtype=np.float64), line_type=contourpy.LineType.Separate
    )
    lines: list[Line] = []
    for found in gen.multi_lines(np.asarray(levels, dtype=np.float64)):
        for c in found:
            xy = np.asarray(c)
            if len(xy) >= min_points:
                lines.append((xy[:, 0] + offset) + 1j * (xy[:, 1] + offset))
    return lines


LEVELS = Generator(
    GeneratorSpec(
        id="levels",
        name="Courbes de niveau",
        description="N contours réguliers du gris, comme une carte topographique. "
        "Un léger flou de l'image les adoucit.",
        params=[
            ParamSpec(
                name="levels",
                label="Niveaux",
                type="int",
                default=8,
                min=1,
                max=50,
                step=1,
                help="Nombre de courbes, réparties régulièrement dans la plage de gris.",
            ),
            ParamSpec(
                name="low",
                label="Gris le plus sombre",
                type="float",
                default=10,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="Première courbe, côté sombre.",
            ),
            ParamSpec(
                name="high",
                label="Gris le plus clair",
                type="float",
                default=90,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="Dernière courbe, côté clair.",
            ),
        ],
    ),
    _levels,
)
