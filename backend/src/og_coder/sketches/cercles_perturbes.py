"""Cercles concentriques perturbés (GNR-5) : le rayon de chaque cercle ondule avec le bruit."""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet, noise, param

PARAMS = [
    param("rings", "Cercles", 60, 1, 400),
    param("spacing", "Écart", 1.5, 0.3, 10, 0.1, "mm"),
    param("wobble", "Perturbation", 4.0, 0, 30, 0.5, "mm"),
    param("growth", "Croissance", 1.0, 0, 3, 0.1, help="La perturbation grandit vers l'extérieur."),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    seed = int(rng.integers(1 << 30))
    cx, cy = sheet.width / 2, sheet.height / 2
    t = np.linspace(0, 2 * np.pi, 720, endpoint=False)
    for i in range(1, p["rings"] + 1):
        r = i * p["spacing"]
        k = (i / p["rings"]) ** p["growth"]
        rho = r + p["wobble"] * k * noise(1.5 * np.cos(t) + 10, 1.5 * np.sin(t) + i * 0.05, seed)
        sheet.polygon(cx + rho * np.cos(t) + 1j * (cy + rho * np.sin(t)))
