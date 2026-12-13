"""Trame sur l'image (GNR-4) : des lignes qui ondulent plus fort là où l'image est sombre.

Joignez une image au sketch ; sans image, les lignes restent droites.
"""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet, param

TITLE = "Trame image"

PARAMS = [
    param("spacing", "Pas", 2.0, 0.5, 20, 0.1, "mm"),
    param("amplitude", "Amplitude", 0.9, 0, 10, 0.1, "mm"),
    param("period", "Période", 1.2, 0.2, 20, 0.1, "mm"),
    param("margin", "Marge", 10.0, 0, 50, 1, "mm"),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    m = p["margin"]
    x = np.arange(m, sheet.width - m, p["period"] / 8)
    phase = rng.uniform(0, 2 * np.pi)
    for y in np.arange(m, sheet.height - m, p["spacing"]):
        dark = 1 - sheet.gray(x, np.full_like(x, y))
        wave = p["amplitude"] * dark * np.sin(2 * np.pi * x / p["period"] + phase)
        sheet.line(x + 1j * (y + wave))
