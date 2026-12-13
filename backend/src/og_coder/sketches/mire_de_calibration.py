"""Mire de calibration (GNR-5) : la même case tracée à plusieurs angles de servo et vitesses,
pour voir si l'angle change l'appui du stylo et quel trait donne chaque réglage.

Une ligne par valeur de S (le M3 S... qui baisse le stylo), une colonne par vitesse. Chaque
case est un calque à elle, avec son S et sa vitesse : un carré hachuré serré (le
remplissage), un trait droit, un cercle et un zigzag. Les étiquettes sont sur le calque 1,
au réglage du profil machine, et se tracent en premier ; puis les cases par S croissant.
Le servo n'a qu'environ 19 positions réelles de 100 à 1000 : 19 paliers les couvrent.
"""

from typing import Any

import numpy as np

from og_coder.glyphs import text_width
from og_coder.sketch import Sheet, param

TITLE = "Mire de calibration"

PARAMS = [
    param("s_min", "S min", 100, 0, 1000, 10, help="Plus petite valeur de S (M3 S...)."),
    param("s_max", "S max", 1000, 0, 1000, 10, help="Plus grande valeur de S."),
    param("s_steps", "Paliers de S", 10, 1, 40, help="Nombre de lignes, de S min à S max."),
    param("f_min", "Vitesse min", 1500.0, 100, 10000, 100, "mm/min"),
    param("f_max", "Vitesse max", 1500.0, 100, 10000, 100, "mm/min"),
    param("f_steps", "Paliers de vitesse", 1, 1, 10, help="Nombre de colonnes."),
    param(
        "cell",
        "Taille d'une case",
        12.0,
        4,
        40,
        0.5,
        "mm",
        "Réduite si la mire ne tient pas sur la feuille.",
    ),
    param("hatch", "Pas des hachures", 0.5, 0.2, 3, 0.1, "mm", "Écart des hachures du carré."),
    param("margin", "Marge", 10.0, 0, 40, 1, "mm"),
    param(
        "frame",
        "Cadre de la zone utile",
        False,
        help="Trace aussi le bord de la zone utile et des croix dans les coins, sur le "
        "calque des étiquettes.",
    ),
]

FONT = "futural"
GAP = 0.3  # space between cells, in cells
BLOCK_GAP = 8.0  # between two blocks of rows side by side, mm


def _steps(lo: float, hi: float, n: int) -> list[int]:
    values = np.linspace(min(lo, hi), max(lo, hi), int(n)) if n > 1 else [lo]
    return sorted({round(float(v)) for v in values})


def _cell(sheet: Sheet, x: float, y: float, c: float, hatch: float) -> None:
    """The test pattern of one cell, its top-left corner at (x, y), c mm wide."""
    q = 0.42 * c  # the square and the circle
    # hatched square: one back-and-forth line, so the pen stays down over the whole fill
    rows = np.arange(0.0, q + 1e-9, max(hatch, 0.05))
    pts = []
    for i, dy in enumerate(rows):
        a, b = (x, x + q) if i % 2 == 0 else (x + q, x)
        pts += [complex(a, y + dy), complex(b, y + dy)]
    sheet.line(np.array(pts))
    sheet.circle(x + c - q / 2, y + q / 2, q / 2)
    sheet.line([(x, y + 0.62 * c), (x + c, y + 0.62 * c)])
    teeth = 6
    zx = x + np.linspace(0, c, 2 * teeth + 1)
    zy = y + np.where(np.arange(2 * teeth + 1) % 2 == 0, 0.98 * c, 0.76 * c)
    sheet.line(zx + 1j * zy)


def _cross(sheet: Sheet, x: float, y: float, arm: float) -> None:
    sheet.line([(x - arm, y), (x + arm, y)])
    sheet.line([(x, y - arm), (x, y + arm)])


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    servos = _steps(p["s_min"], p["s_max"], p["s_steps"])
    feeds = _steps(p["f_min"], p["f_max"], p["f_steps"])
    m, want = float(p["margin"]), float(p["cell"])
    size = float(np.clip(0.3 * want, 2.0, 3.5))  # labels, mm
    title = 1.6 * size
    label_w = max(text_width(f"S{s}", FONT, size) for s in servos) + size
    top = title * 1.8 + size * 1.8  # the title and the row of speeds
    room_w = sheet.width - 2 * m
    room_h = sheet.height - 2 * m - top
    cols = len(feeds)

    def fit(blocks: int) -> float:
        """The cell size when the rows are split into this many blocks side by side."""
        rows = -(-len(servos) // blocks)
        width = (room_w - blocks * label_w - (blocks - 1) * BLOCK_GAP) / blocks
        return min(
            want,
            width / (cols + GAP * (cols - 1)),
            room_h / (rows + GAP * (rows - 1)),
        )

    # the fewest blocks that give the largest cells: a long column of S uses the sheet's width
    blocks = max(range(1, len(servos) + 1), key=lambda b: (fit(b), -b))
    c = max(fit(blocks), 1.0)
    rows = -(-len(servos) // blocks)
    pitch = c * (1 + GAP)
    block_w = label_w + cols * pitch - GAP * c + BLOCK_GAP
    head = min(size, 0.9 * pitch / max(text_width(f"F{f}", FONT, 1.0) for f in feeds))
    side = min(size, 0.8 * c)

    def corner(i: int) -> tuple[float, float]:
        """Top-left corner of the first cell of the row of servos[i]."""
        b, r = divmod(i, rows)
        return m + b * block_w + label_w, m + top + r * pitch

    sheet.layer(1, name="Étiquettes")
    sheet.text("Mire de calibration", m, m + title / 2, title, FONT)
    for b in range(-(-len(servos) // rows)):
        x0, y0 = corner(b * rows)
        for j, f in enumerate(feeds):
            sheet.text(f"F{f}", x0 + j * pitch + c / 2, y0 - size, head, FONT, align="center")
    for i, s in enumerate(servos):
        x0, y0 = corner(i)
        sheet.text(f"S{s}", x0 - size, y0 + c / 2, side, FONT, align="right")
    if p["frame"]:
        w, h = sheet.width, sheet.height
        sheet.rect(0, 0, w, h)
        arm = min(5.0, w / 20, h / 20)
        for cx, cy in ((arm, arm), (w - arm, arm), (arm, h - arm), (w - arm, h - arm)):
            _cross(sheet, cx, cy, arm * 0.8)
        _cross(sheet, w / 2, h / 2, arm)

    index = 2
    for i, s in enumerate(servos):
        x0, y0 = corner(i)
        for j, f in enumerate(feeds):
            sheet.layer(index, name=f"S{s} · F{f}", servo=s, feed=f)
            _cell(sheet, x0 + j * pitch, y0, c, p["hatch"])
            index += 1
