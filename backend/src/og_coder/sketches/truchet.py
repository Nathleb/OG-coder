"""Tuiles de Truchet (GNR-5) : des quarts de cercle posés sur une grille, qui se raccordent
d'une tuile à l'autre en longs chemins sinueux.

Le sens de chaque tuile est tiré au hasard, ou suit le bruit pour former de grandes zones.
"""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet, noise, param

TITLE = "Tuiles de Truchet"

PARAMS = [
    param("tile", "Tuile", 10.0, 2, 60, 0.5, "mm"),
    param("lines", "Traits par tuile", 3, 1, 10, help="Arcs parallèles dans chaque coin."),
    param(
        "width",
        "Largeur du ruban",
        0.7,
        0.05,
        1,
        0.05,
        help="Écart entre le premier et le dernier arc.",
    ),
    param("order", "Ordre", 0.0, 0, 1, 0.05, help="0 : sens au hasard ; 1 : par zones du bruit."),
    param("scale", "Échelle du bruit", 60.0, 5, 400, 5, "mm"),
    param("straight", "Lignes droites", False, help="Des diagonales au lieu des arcs."),
    param("margin", "Marge", 15.0, 0, 60, 1, "mm"),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    seed = int(rng.integers(1 << 30))
    c, m, n = p["tile"], p["margin"], p["lines"]
    cols = int((sheet.width - 2 * m) // c)
    rows = int((sheet.height - 2 * m) // c)
    x0 = (sheet.width - cols * c) / 2
    y0 = (sheet.height - rows * c) / 2
    # radii within 0.3 to 0.7 tile: arcs of opposite corners never cross (0.7 < half diagonal)
    radii = c / 2 + np.linspace(-1, 1, n) * 0.2 * p["width"] * c if n > 1 else np.array([c / 2])
    a = np.linspace(0, np.pi / 2, 24)
    for j in range(rows):
        for i in range(cols):
            x, y = x0 + i * c, y0 + j * c
            chance = rng.uniform(-1, 1) * (1 - p["order"])
            flip = noise((x + c / 2) / p["scale"], (y + c / 2) / p["scale"], seed) * p["order"]
            corners = [(0, 0, 0), (1, 1, 2)] if chance + flip > 0 else [(1, 0, 1), (0, 1, 3)]
            for kx, ky, quarter in corners:
                centre = complex(x + kx * c, y + ky * c)
                for r in radii:
                    if p["straight"]:
                        ends = r * np.exp(1j * (np.array([0, np.pi / 2]) + quarter * np.pi / 2))
                        sheet.line(centre + ends)
                    else:
                        sheet.line(centre + r * np.exp(1j * (a + quarter * np.pi / 2)))
