"""Harmonographe (GNR-5) : la courbe de deux pendules qui s'amortissent, en un seul trait.

Plusieurs tracés se superposent, chacun tourné et un peu désaccordé du précédent.
"""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet, param

TITLE = "Harmonographe"

PARAMS = [
    param("copies", "Tracés", 1, 1, 24, help="Courbes superposées, tournées et désaccordées."),
    param("fx", "Fréquence X", 2.0, 1, 9, 0.01, help="Avec Y : 2 et 3 font 2 et 3 lobes."),
    param("fy", "Fréquence Y", 3.0, 1, 9, 0.01, help="Voir Fréquence X."),
    param("detune", "Désaccord", 0.006, 0, 0.1, 0.001, help="Fait tourner la figure."),
    param("damping", "Amortissement", 0.003, 0, 0.05, 0.0005, help="0 : ne rétrécit pas."),
    param("turns", "Durée", 100, 10, 2000, help="Nombre d'oscillations tracées."),
    param("spread", "Rotation entre tracés", 8.0, 0, 180, 1, "°"),
    param("vary", "Variation", 0.002, 0, 0.05, 0.001, help="Désaccord ajouté à chaque tracé."),
    param("size", "Taille", 90.0, 10, 100, 1, "%"),
    param("layers", "Calques", 1, 1, 6, help="Les tracés se répartissent sur N calques (stylos)."),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    cx, cy = sheet.width / 2, sheet.height / 2
    radius = p["size"] / 100 * min(cx, cy) / 2  # each pendulum swings this far, two per axis
    steps = int(p["turns"] * 120)
    t = np.linspace(0, 2 * np.pi * p["turns"], steps)
    phases = rng.uniform(0, 2 * np.pi, 4)
    for k in range(p["copies"]):
        d = p["detune"] + k * p["vary"]
        decay = np.exp(-p["damping"] * t)
        x = np.sin(p["fx"] * t + phases[0]) + np.sin((p["fy"] + d) * t + phases[1])
        y = np.sin(p["fy"] * t + phases[2]) + np.sin((p["fx"] - d) * t + phases[3])
        z = (x + 1j * y) * decay * radius * np.exp(1j * np.deg2rad(k * p["spread"]))
        sheet.layer(1 + k % p["layers"])
        sheet.line(cx + z.real + 1j * (cy + z.imag))
