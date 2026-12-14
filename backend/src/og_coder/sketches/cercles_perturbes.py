"""Cercles concentriques perturbés (GNR-5) : le rayon de chaque cercle ondule avec le bruit.

Plusieurs groupes de cercles peuvent se poser sur la feuille, au hasard ou en grille ;
un groupe devant cache alors ce qu'il recouvre des groupes derrière lui.
"""

from typing import Any

import numpy as np
from shapely.geometry import LineString, Polygon, box
from shapely.ops import unary_union

from og_coder.sketch import Sheet, noise, param

TITLE = "Cercles perturbés"

PARAMS = [
    param("groups", "Groupes", 1, 1, 60, help="Nombre de groupes de cercles sur la feuille."),
    param("grid", "En grille", False, help="Groupes rangés en grille plutôt qu'au hasard."),
    param("radius", "Taille", 90.0, 2, 400, 1, "mm", "Rayon du plus grand groupe de cercles."),
    param("spacing", "Écart", 1.5, 0.3, 10, 0.1, "mm", "Écart entre deux cercles voisins."),
    param("sizes", "Tailles variées", 0.5, 0, 1, 0.05, help="0 : tous les groupes pareils."),
    param("wobble", "Perturbation", 4.0, 0, 30, 0.5, "mm"),
    param("growth", "Croissance", 1.0, 0, 3, 0.1, help="La perturbation grandit vers l'extérieur."),
    param("lobes", "Ondulations", 1.5, 0.2, 10, 0.1, help="Nombre de bosses autour d'un cercle."),
    param("drift", "Dérive", 0.05, 0, 0.5, 0.01, help="Écart de forme d'un cercle au suivant."),
    param("offset", "Décentrage", 0.0, 0, 20, 0.5, "mm", "Le centre des cercles erre."),
    param("squash", "Aplatissement", 0.0, 0, 0.9, 0.05, help="0 : ronds ; vers 1 : ellipses."),
    param("hide", "Cacher les recouvrements", True, help="Un groupe cache ceux de derrière."),
    param("layers", "Calques", 1, 1, 6, help="Les groupes se répartissent sur N calques (stylos)."),
    param("margin", "Marge", 10.0, 0, 60, 1, "mm"),
]


def _grid(sheet: Sheet, p: dict[str, Any]) -> tuple[int, int, float, float]:
    m, n = p["margin"], p["groups"]
    w, h = sheet.width - 2 * m, sheet.height - 2 * m
    cols = max(1, round(np.sqrt(n * w / h)))
    rows = int(np.ceil(n / cols))
    return cols, rows, w / cols, h / rows


Group = tuple[float, float, float]  # centre x, centre y, scale


def _centres(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> list[Group]:
    """(cx, cy, scale) of each group, front first."""
    m, n = p["margin"], p["groups"]
    if n == 1:
        return [(sheet.width / 2, sheet.height / 2, 1.0)]
    if p["grid"]:
        cols, _, cw, ch = _grid(sheet, p)
        return [
            (m + (k % cols + 0.5) * cw, m + (k // cols + 0.5) * ch, 1 - p["sizes"] * rng.random())
            for k in range(n)
        ]
    w, h = sheet.width - 2 * m, sheet.height - 2 * m
    out = [
        (rng.uniform(m, m + w), rng.uniform(m, m + h), 1 - p["sizes"] * rng.random())
        for _ in range(n)
    ]
    return sorted(out, key=lambda c: -c[2])  # the big ones in front


def _max_radius(sheet: Sheet, p: dict[str, Any]) -> float:
    """Radius of the biggest group: the size asked for, shrunk to fit a grid cell."""
    r = p["radius"]
    if p["grid"] and p["groups"] > 1:
        _, _, cw, ch = _grid(sheet, p)
        r = min(r, min(cw, ch) / 2 - p["wobble"])
    return float(max(r, p["spacing"]))


def _parts(geom: Any) -> list[LineString]:
    """The lines of what a clip leaves: a line, several, or a mix with points."""
    if isinstance(geom, LineString):
        return [] if geom.is_empty else [geom]
    return [part for g in getattr(geom, "geoms", []) for part in _parts(g)]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    t = np.linspace(0, 2 * np.pi, 720)
    ring_r = _max_radius(sheet, p)
    m = p["margin"]
    frame = box(m, m, sheet.width - m, sheet.height - m)
    covered: list[Polygon] = []
    for g, (cx, cy, scale) in enumerate(_centres(sheet, p, rng)):
        seed = int(rng.integers(1 << 30))
        rings = max(1, int(ring_r * scale / p["spacing"]))
        turn = rng.uniform(0, np.pi)
        c, s = np.cos(turn), np.sin(turn)
        shapes = []
        for i in range(1, rings + 1):
            k = (i / rings) ** p["growth"]
            lobes = p["lobes"]
            bump = noise(lobes * np.cos(t) + 10, lobes * np.sin(t) + i * p["drift"], seed)
            rho = i * p["spacing"] + p["wobble"] * k * bump
            ox = p["offset"] * noise(i * 0.03, 5.5, seed + 1)
            oy = p["offset"] * noise(7.5, i * 0.03, seed + 1)
            x, y = rho * np.cos(t), rho * np.sin(t) * (1 - p["squash"])
            shapes.append(np.column_stack([cx + ox + c * x - s * y, cy + oy + s * x + c * y]))
        hidden = unary_union(covered) if p["hide"] and covered else None
        sheet.layer(1 + g % p["layers"])
        for pts in shapes:
            visible = LineString(pts).intersection(frame)
            if hidden is not None:
                visible = visible.difference(hidden)
            for part in _parts(visible):
                sheet.line(np.asarray(part.coords))
        if p["hide"]:
            covered.append(Polygon(shapes[-1]).buffer(0))
