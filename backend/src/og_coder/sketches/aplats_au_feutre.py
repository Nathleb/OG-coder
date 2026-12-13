"""Aplats au feutre (GNR-5) : une mire pour régler un feutre large ou un surligneur.

Des carrés remplis en allers-retours de la largeur de la pointe : une colonne par
chevauchement des passages, une ligne par angle (0°, 45°, 90°), et une dernière ligne avec
le contour tracé d'abord. Chaque carré est un calque à lui, à la vitesse choisie (les
surligneurs aiment la lenteur) : tracez-le avec le feutre à essayer, et gardez le réglage
du carré sans blanc ni bavure. Les étiquettes sont sur le calque 1, à tracer avec un stylo
fin.
"""

from typing import Any

import numpy as np
import shapely

from og_coder.glyphs import text_width
from og_coder.lineops import solid_fill
from og_coder.sketch import Sheet, param

TITLE = "Aplats au feutre"

PARAMS = [
    param(
        "pen",
        "Largeur de la pointe",
        4.0,
        0.5,
        15,
        0.1,
        "mm",
        "Largeur du trait du feutre ou du surligneur.",
    ),
    param("cell", "Taille d'un carré", 25.0, 10, 80, 1, "mm", "Réduite si la mire ne tient pas."),
    param("o_min", "Chevauchement min", 0.0, 0, 60, 1, "%"),
    param("o_max", "Chevauchement max", 40.0, 0, 60, 1, "%"),
    param("o_steps", "Colonnes", 5, 1, 10, help="Nombre de chevauchements essayés."),
    param(
        "feed",
        "Vitesse",
        1000.0,
        100,
        10000,
        100,
        "mm/min",
        "Vitesse de tracé des carrés ; les étiquettes gardent celle du profil machine.",
    ),
    param("margin", "Marge", 10.0, 0, 40, 1, "mm"),
]

FONT = "EMSReadability"
ANGLES = (0.0, 45.0, 90.0)
OUTLINE_ANGLE = 45.0  # the last row: the outline traced first, then the passes
GAP = 0.3  # space between squares, in squares


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    lo, hi = sorted((float(p["o_min"]), float(p["o_max"])))
    count = int(p["o_steps"])
    overlaps = sorted({round(float(v)) for v in np.linspace(lo, hi, count)}) if count > 1 else [lo]
    rows = [(a, False) for a in ANGLES] + [(OUTLINE_ANGLE, True)]
    m, pen = float(p["margin"]), float(p["pen"])
    size = 3.0  # labels, mm
    title = 4.5
    row_names = [f"{a:g}°" + (" + contour" if outline else "") for a, outline in rows]
    label_w = max(text_width(t, FONT, size) for t in row_names) + size
    top = title * 1.8 + size * 1.8
    cols = len(overlaps)
    room_w = sheet.width - 2 * m - label_w
    room_h = sheet.height - 2 * m - top
    c = min(
        float(p["cell"]),
        room_w / (cols + GAP * (cols - 1)),
        room_h / (len(rows) + GAP * (len(rows) - 1)),
    )
    c = max(c, 1.0)
    pitch = c * (1 + GAP)
    x0, y0 = m + label_w, m + top

    sheet.layer(1, name="Étiquettes")
    sheet.text(f"Aplats au feutre · pointe {pen:g} mm", m, m + title / 2, title, FONT)
    for j, o in enumerate(overlaps):
        sheet.text(f"{o} %", x0 + j * pitch + c / 2, y0 - size, size, FONT, align="center")
    for i, name in enumerate(row_names):
        sheet.text(name, x0 - size, y0 + i * pitch + c / 2, size, FONT, align="right")

    index = 2
    for i, (angle, outline) in enumerate(rows):
        for j, o in enumerate(overlaps):
            name = f"Chevauchement {o} % · {angle:g}°" + (" · contour" if outline else "")
            sheet.layer(index, name=name, feed=float(p["feed"]))
            x, y = x0 + j * pitch, y0 + i * pitch
            sheet.lines(solid_fill(shapely.box(x, y, x + c, y + c), pen, o / 100, angle, outline))
            index += 1
