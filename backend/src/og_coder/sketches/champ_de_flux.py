"""Champ de flux sur bruit (GNR-5) : des lignes qui suivent un champ d'angles tiré du bruit."""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet, noise, param

TITLE = "Champ de flux"

PARAMS = [
    param("lines", "Lignes", 600, 10, 5000, help="Nombre de lignes, parties de points au hasard."),
    param("steps", "Pas par ligne", 120, 5, 1000, help="Longueur des lignes, en pas de 0,5 mm."),
    param("scale", "Échelle du bruit", 60.0, 5, 400, 5, "mm", "Taille des tourbillons."),
    param("turns", "Torsion", 1.5, 0, 6, 0.1, help="Amplitude de l'angle, en tours."),
    param("margin", "Marge", 10.0, 0, 50, 1, "mm"),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    m = p["margin"]
    seed = int(rng.integers(1 << 30))
    x = rng.uniform(m, sheet.width - m, p["lines"])
    y = rng.uniform(m, sheet.height - m, p["lines"])
    pts = [x + 1j * y]
    for _ in range(p["steps"]):
        a = noise(x / p["scale"], y / p["scale"], seed) * np.pi * p["turns"]
        x = x + 0.5 * np.cos(a)
        y = y + 0.5 * np.sin(a)
        pts.append(x + 1j * y)
    paths = np.array(pts).T  # one row per line
    for row in paths:
        inside = (row.real > m) & (row.real < sheet.width - m)
        inside &= (row.imag > m) & (row.imag < sheet.height - m)
        # keep the part from the start up to the first exit from the margins
        end = int(np.argmin(inside)) if not inside.all() else len(row)
        sheet.line(row[:end])
