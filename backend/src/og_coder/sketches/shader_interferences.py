"""Shader : interférences. Des ondes partent de quelques sources et s'additionnent ;
une technique de l'étape Tracés dessine le gris obtenu.
"""

from typing import Any

import numpy as np

from og_coder.sketch import STYLES, Sheet, param, shader_style

TITLE = "Shader interférences"

PARAMS = [
    param("sources", "Sources", 3, 1, 12, help="Points d'où partent les ondes."),
    param("wavelength", "Longueur d'onde", 18.0, 2, 120, 0.5, "mm"),
    param("falloff", "Atténuation", 0.5, 0, 3, 0.05, help="Les ondes faiblissent en s'éloignant."),
    param("contrast", "Contraste", 1.0, 0.2, 4, 0.1),
    param("style", "Technique", 5, choices=STYLES, help="Ce qui trace le gris."),
    param("density", "Densité", 1.0, 0.3, 3, 0.05, help="Plus haut : plus de traits."),
    param("margin", "Marge", 10.0, 0, 50, 1, "mm"),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    m = p["margin"]
    src = rng.uniform([m, m], [sheet.width - m, sheet.height - m], size=(p["sources"], 2))
    phase = rng.uniform(0, 2 * np.pi, p["sources"])
    size = min(sheet.width, sheet.height)

    def shade(x: np.ndarray, y: np.ndarray) -> Any:
        total = np.zeros_like(x)
        for (sx, sy), ph in zip(src, phase, strict=True):
            d = np.hypot(x - sx, y - sy)
            total += np.cos(2 * np.pi * d / p["wavelength"] + ph) / (1 + p["falloff"] * d / size)
        v = 0.5 + 0.5 * np.tanh(p["contrast"] * total / np.sqrt(p["sources"]))
        return v

    technique, settings = shader_style(p["style"], p["density"])
    sheet.render(
        shade, technique, step=0.5, frame=(m, m, sheet.width - m, sheet.height - m), **settings
    )
