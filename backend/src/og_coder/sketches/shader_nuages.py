"""Shader : nuages tordus. Un bruit fractal dont les coordonnées sont elles-mêmes déplacées
par du bruit (domain warping) : marbre, fumée, courants.
"""

from typing import Any

import numpy as np

from og_coder.sketch import STYLES, Sheet, fbm, param, shader_style

TITLE = "Shader nuages"

PARAMS = [
    param("scale", "Échelle", 90.0, 10, 400, 5, "mm", "Taille des formes."),
    param("octaves", "Détail", 3, 1, 8, help="Couches de bruit, de plus en plus fines."),
    param("warp", "Torsion", 1.4, 0, 6, 0.1, help="Force du déplacement des coordonnées."),
    param("bands", "Veines", 0.0, 0, 20, 0.5, help="0 : nuages ; plus haut : marbre veiné."),
    param("contrast", "Contraste", 1.6, 0.2, 5, 0.1),
    param("style", "Technique", 5, choices=STYLES, help="Ce qui trace le gris."),
    param("density", "Densité", 1.0, 0.3, 3, 0.05, help="Plus haut : plus de traits."),
    param("margin", "Marge", 10.0, 0, 50, 1, "mm"),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    m = p["margin"]
    seed = int(rng.integers(1 << 20))
    o = p["octaves"]

    def shade(x: np.ndarray, y: np.ndarray) -> Any:
        u, v = x / p["scale"], y / p["scale"]
        # warp twice: the noise reads its coordinates moved by noise (after I. Quilez)
        qx, qy = fbm(u, v, o, seed), fbm(u + 5.2, v + 1.3, o, seed + 1)
        rx = fbm(u + p["warp"] * qx + 1.7, v + p["warp"] * qy + 9.2, o, seed + 2)
        ry = fbm(u + p["warp"] * qx + 8.3, v + p["warp"] * qy + 2.8, o, seed + 3)
        n = fbm(u + p["warp"] * rx, v + p["warp"] * ry, o, seed + 4)
        if p["bands"] > 0:
            n = np.sin(p["bands"] * n * np.pi)
        return 0.5 + 0.5 * np.tanh(p["contrast"] * n)

    technique, settings = shader_style(p["style"], p["density"])
    sheet.render(
        shade, technique, step=0.5, frame=(m, m, sheet.width - m, sheet.height - m), **settings
    )
