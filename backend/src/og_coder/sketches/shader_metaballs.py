"""Shader : métaballes. Des boules qui fusionnent quand elles se rapprochent, comme des
gouttes de mercure ; le champ de chaque boule décroît avec la distance.
"""

from typing import Any

import numpy as np

from og_coder.sketch import STYLES, Sheet, param, shader_style

TITLE = "Shader métaballes"

PARAMS = [
    param("balls", "Boules", 7, 1, 40),
    param("radius", "Rayon", 30.0, 5, 120, 1, "mm"),
    param("sizes", "Tailles variées", 0.5, 0, 1, 0.05),
    param(
        "edge",
        "Bord",
        1.0,
        0.2,
        3,
        0.05,
        help="Où passe la surface : plus haut, boules plus fines.",
    ),
    param("softness", "Douceur", 0.5, 0.05, 3, 0.05, help="Dégradé autour de la surface."),
    param("inside", "Intérieur sombre", True, help="Décoché : les boules restent blanches."),
    param("style", "Technique", 5, choices=STYLES, help="Ce qui trace le gris."),
    param("density", "Densité", 1.0, 0.3, 3, 0.05, help="Plus haut : plus de traits."),
    param("margin", "Marge", 10.0, 0, 50, 1, "mm"),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    m = p["margin"]
    centres = rng.uniform([m, m], [sheet.width - m, sheet.height - m], size=(p["balls"], 2))
    radii = p["radius"] * (1 - p["sizes"] * rng.random(p["balls"]))

    def shade(x: np.ndarray, y: np.ndarray) -> Any:
        field = np.zeros_like(x)
        for (cx, cy), r in zip(centres, radii, strict=True):
            field += r**2 / ((x - cx) ** 2 + (y - cy) ** 2 + 1e-6)
        level = np.tanh((field - p["edge"]) / p["softness"])
        return 0.5 - 0.5 * level if p["inside"] else 0.5 + 0.5 * level

    technique, settings = shader_style(p["style"], p["density"])
    sheet.render(
        shade, technique, step=0.5, frame=(m, m, sheet.width - m, sheet.height - m), **settings
    )
