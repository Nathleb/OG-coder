"""Fill techniques: spiral, concentric fill, tonal hatching and marker fill.

Same contract as `generators.py`: grey array (0 is black), zone of the layer,
declared parameters; lines in pixel units.
"""

from __future__ import annotations

import numpy as np
import shapely
from scipy import ndimage
from skimage import measure

from .generators import (
    MM_PER_PX,
    SPECKS,
    THRESHOLD,
    Generator,
    GeneratorSpec,
    ParamSpec,
    ParamValue,
    hatch_pass,
    ink_mask,
    runs,
)
from .lineops import mask_shapes, solid_fill
from .model import Line

# --- spiral --------------------------------------------------------------------------------


def _spiral(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    h, w = gray.shape
    spacing, amp = float(v["spacing"]), float(v["amplitude"])
    f = float(v["frequency"]) / 100  # periods per px along the spiral
    lightest = float(v["lightest"]) / 100
    centre = complex(w * float(v["centre_x"]) / 100, h * float(v["centre_y"]) / 100)
    # farthest corner: the spiral covers the whole image
    reach = max(abs(centre - complex(x, y)) for x in (0, w) for y in (0, h))
    step = float(np.clip(1 / (10 * f), 0.5, 2.0)) if amp > 0 else 1.0
    # Archimedean spiral r = spacing * theta / 2 pi; its length to theta is about
    # spacing * theta^2 / (4 pi), so points evenly spaced along it are at these angles
    total = np.pi * reach**2 / spacing
    s = np.arange(0.0, total, step)
    theta = np.sqrt(4 * np.pi * s / spacing)
    r = spacing * theta / (2 * np.pi)
    radial = np.exp(1j * theta)
    base = centre + r * radial
    col, row = np.floor(base.real).astype(int), np.floor(base.imag).astype(int)
    inside = (col >= 0) & (col < w) & (row >= 0) & (row < h)
    dark = np.zeros(len(s))
    draw = np.zeros(len(s), dtype=bool)
    g = gray[row[inside], col[inside]]
    dark[inside] = 1.0 - g
    draw[inside] = zone[row[inside], col[inside]] & (g <= lightest)
    pts = base + radial * (amp * dark * np.sin(2 * np.pi * f * s))
    return [pts[a:b] for a, b in runs(draw) if b - a >= 2]


SPIRAL = Generator(
    GeneratorSpec(
        id="spiral",
        name="Spirale",
        description="GEN-16 : une seule spirale depuis le centre, qui ondule plus fort dans les "
        "sombres : l'image entière en un trait, coupé seulement par les blancs laissés vides.",
        params=[
            ParamSpec(
                name="spacing",
                label="Pas",
                type="float",
                default=5,
                min=1,
                max=100,
                step=0.5,
                unit="px",
                help="Écart entre deux tours de la spirale.",
            ),
            ParamSpec(
                name="amplitude",
                label="Amplitude",
                type="float",
                default=2.2,
                min=0,
                max=50,
                step=0.1,
                unit="px",
                help="Écart maximal de l'onde, dans le noir. Au-delà de la moitié du pas, les "
                "tours voisins se touchent.",
            ),
            ParamSpec(
                name="frequency",
                label="Fréquence",
                type="float",
                default=25,
                min=1,
                max=50,
                step=1,
                unit="/100 px",
                help="Nombre d'ondes sur 100 px de spirale.",
            ),
            ParamSpec(
                name="lightest",
                label="Blanc laissé vide",
                type="float",
                default=100,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="La spirale se lève là où le gris est plus clair. 100 : jamais.",
            ),
            ParamSpec(
                name="centre_x",
                label="Centre horizontal",
                type="float",
                default=50,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="Position du centre de la spirale, de la gauche (0) à la droite (100).",
            ),
            ParamSpec(
                name="centre_y",
                label="Centre vertical",
                type="float",
                default=50,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="Position du centre de la spirale, du haut (0) au bas (100).",
            ),
        ],
    ),
    _spiral,
)

# --- concentric fill -----------------------------------------------------------------------


def _concentric(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    mask = ink_mask(gray, zone, float(v["threshold"]), int(v["specks"]))
    if not mask.any():
        return []
    spacing, rings = float(v["spacing"]), int(v["rings"])
    # distance to the paper, inside the ink; padded so shapes on the border close
    dist = ndimage.distance_transform_edt(np.pad(mask, 1))
    top = float(dist.max())
    levels = np.arange(spacing / 2, top, spacing)
    if rings > 0:
        levels = levels[:rings]
    lines: list[Line] = []
    for level in levels:
        for c in measure.find_contours(dist, float(level)):
            if len(c) >= 3:
                lines.append((c[:, 1] - 0.5) + 1j * (c[:, 0] - 0.5))
    return lines


CONCENTRIC = Generator(
    GeneratorSpec(
        id="concentric",
        name="Remplissage concentrique",
        description="GEN-17 : les zones plus sombres que le seuil, remplies de contours qui se "
        "resserrent vers l'intérieur, comme des courbes de niveau de la forme.",
        params=[
            THRESHOLD,
            ParamSpec(
                name="spacing",
                label="Espacement",
                type="float",
                default=4,
                min=1,
                max=100,
                step=0.5,
                unit="px",
                help="Écart entre deux contours voisins.",
            ),
            ParamSpec(
                name="rings",
                label="Contours max",
                type="int",
                default=0,
                min=0,
                max=200,
                step=1,
                help="Nombre de contours depuis le bord. 0 : la forme est remplie entièrement.",
            ),
            SPECKS,
        ],
    ),
    _concentric,
)

# --- tonal hatching ------------------------------------------------------------------------

TONAL_ANGLES = (0.0, 90.0, 45.0, -45.0)  # added one by one as the grey darkens


def _tonal(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    angle, spacing = float(v["angle"]), float(v["spacing"])
    passes = int(v["passes"])
    lightest = float(v["lightest"]) / 100
    # tones read at the scale of the hatching: the noise of the image would break every line
    tone = ndimage.gaussian_filter(gray.astype(np.float64), spacing / 2)
    lines: list[Line] = []
    for k in range(passes):
        # pass k covers the greys darker than its level, levels spread evenly below the lightest
        level = lightest * (passes - k) / passes
        lines += hatch_pass(gray, zone & (tone < level), angle + TONAL_ANGLES[k], spacing, False)
    return lines


TONAL = Generator(
    GeneratorSpec(
        id="tonal",
        name="Hachures tonales",
        description="GEN-18 : hachures de gravure, une direction dans les gris clairs, puis une "
        "deuxième, une troisième et une quatrième à mesure que le gris fonce.",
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
                help="Direction de la première série ; les suivantes tournent de 90° puis 45°.",
            ),
            ParamSpec(
                name="spacing",
                label="Espacement",
                type="float",
                default=5,
                min=1,
                max=100,
                step=0.5,
                unit="px",
                help="Écart entre deux lignes d'une même série.",
            ),
            ParamSpec(
                name="passes",
                label="Séries",
                type="int",
                default=4,
                min=1,
                max=4,
                step=1,
                help="Nombre de directions au plus, dans le noir.",
            ),
            ParamSpec(
                name="lightest",
                label="Blanc laissé vide",
                type="float",
                default=85,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="Aucune hachure là où le gris est plus clair.",
            ),
        ],
    ),
    _tonal,
)


# --- marker fill ---------------------------------------------------------------------------


def _without_specks(region: shapely.Geometry, area: float) -> shapely.Geometry:
    """The region without its parts and holes smaller than `area`."""
    kept = []
    for poly in getattr(region, "geoms", [region]):
        if isinstance(poly, shapely.Polygon) and poly.area >= area:
            holes = [h for h in poly.interiors if shapely.Polygon(h).area >= area]
            kept.append(shapely.Polygon(poly.exterior, holes))
    return shapely.MultiPolygon(kept) if kept else shapely.GeometryCollection()


def _marker(gray: np.ndarray, zone: np.ndarray, v: dict[str, ParamValue]) -> list[Line]:
    mm = float(v[MM_PER_PX])
    pen = float(v["pen"]) / mm  # px
    mask = ink_mask(gray, zone, float(v["threshold"]), 0)
    if not mask.any():
        return []
    # the outline smoothed at the scale of the pen: no staircase of pixels, no sliver
    region = mask_shapes(mask, 1.0, smooth=max(pen / 4, 1.0))
    region = _without_specks(region, float(v["specks"]) / mm**2)
    return solid_fill(
        region, pen, float(v["overlap"]) / 100, float(v["angle"]), outline=bool(v["outline"])
    )


MARKER = Generator(
    GeneratorSpec(
        id="marker",
        name="Aplats",
        description="GEN-25 : la zone du calque remplie d'une couleur unie au feutre ou au "
        "surligneur, en allers-retours de la largeur de la pointe, avec très peu de levers. "
        "Avec la séparation des couleurs, chaque couleur a son aplat.",
        params=[
            ParamSpec(
                name="pen",
                label="Largeur de la pointe",
                type="float",
                default=4,
                min=0.5,
                max=15,
                step=0.1,
                unit="mm",
                help="Largeur du trait du feutre ou du surligneur, sur le papier. L'encre reste "
                "dans la zone ; les parties plus fines que la pointe restent vides.",
            ),
            ParamSpec(
                name="overlap",
                label="Chevauchement",
                type="float",
                default=15,
                min=0,
                max=60,
                step=1,
                unit="%",
                help="Part de la largeur que deux passages voisins partagent. Plus il est "
                "grand, moins il reste de blanc entre eux, mais l'encre fonce où elle se "
                "superpose.",
            ),
            ParamSpec(
                name="angle",
                label="Angle",
                type="float",
                default=45,
                min=-180,
                max=180,
                step=5,
                unit="°",
                help="Direction des passages : 0 horizontal, 90 vertical.",
            ),
            ParamSpec(
                name="outline",
                label="Contour",
                type="bool",
                default=True,
                help="Trace d'abord le bord de chaque forme, pour un bord net ; sans lui, les "
                "allers-retours laissent des festons au bord.",
            ),
            ParamSpec(
                name="threshold",
                label="Seuil",
                type="float",
                default=95,
                min=0,
                max=100,
                step=1,
                unit="%",
                help="Seuls les pixels plus sombres que ce gris sont remplis : le papier reste "
                "blanc. 100 : toute la zone du calque, même une couleur très pâle.",
            ),
            ParamSpec(
                name="specks",
                label="Taches minimales",
                type="float",
                default=4,
                min=0,
                max=500,
                step=1,
                unit="mm²",
                help="Les taches et les trous plus petits sont ignorés.",
            ),
        ],
    ),
    _marker,
    mm=True,
)
