"""Grille déformée (GNR-5) : une grille régulière, déplacée par le bruit."""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet, noise, param

TITLE = "Grille déformée"

PARAMS = [
    param("cell", "Pas de la grille", 5.0, 1, 50, 0.5, "mm"),
    param("amount", "Déformation", 6.0, 0, 50, 0.5, "mm", "Déplacement maximal d'un point."),
    param("scale", "Échelle du bruit", 50.0, 5, 400, 5, "mm"),
    param("margin", "Marge", 15.0, 0, 50, 1, "mm"),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    seed = int(rng.integers(1 << 30))
    m, c = p["margin"], p["cell"]
    xs = np.arange(m, sheet.width - m + 1e-9, c)
    ys = np.arange(m, sheet.height - m + 1e-9, c)
    fine = 0.5  # mm between points along a line

    def warp(x: np.ndarray, y: np.ndarray) -> np.ndarray:
        dx = noise(x / p["scale"], y / p["scale"], seed) * p["amount"]
        dy = noise(x / p["scale"] + 31.7, y / p["scale"] + 17.3, seed) * p["amount"]
        return np.asarray(x + dx + 1j * (y + dy))

    along_x = np.arange(xs[0], xs[-1] + 1e-9, fine)
    along_y = np.arange(ys[0], ys[-1] + 1e-9, fine)
    for y in ys:
        sheet.line(warp(along_x, np.full_like(along_x, y)))
    for x in xs:
        sheet.line(warp(np.full_like(along_y, x), along_y))
