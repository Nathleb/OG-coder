"""Spirales (GNR-5) : des spirales d'Archimède semées sur la feuille, de taille aléatoire."""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet, param

TITLE = "Spirales"

PARAMS = [
    param("count", "Spirales", 7, 1, 100),
    param("spacing", "Écart des spires", 1.5, 0.3, 10, 0.1, "mm"),
    param("min_r", "Rayon min", 10.0, 2, 100, 1, "mm"),
    param("max_r", "Rayon max", 40.0, 2, 150, 1, "mm"),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    placed: list[tuple[float, float, float]] = []
    tries = 0
    while len(placed) < p["count"] and tries < 2000:
        tries += 1
        r = rng.uniform(p["min_r"], max(p["min_r"], p["max_r"]))
        cx = rng.uniform(r, sheet.width - r)
        cy = rng.uniform(r, sheet.height - r)
        if any(np.hypot(cx - x, cy - y) < r + q for x, y, q in placed):
            continue  # spirals do not overlap
        placed.append((cx, cy, r))
        turns = r / p["spacing"]
        t = np.linspace(0, 2 * np.pi * turns, int(turns * 90))
        rho = p["spacing"] * t / (2 * np.pi)
        a = t + rng.uniform(0, 2 * np.pi)
        sheet.line(cx + rho * np.cos(a) + 1j * (cy + rho * np.sin(a)))
