"""Modifiers of a couche (CMP-3): operations on its lines, applied in the order of its list.
They deform (noise, swirl, waves, lens, polar wrap), repeat (copies, kaleidoscope,
mirror, echoes), restyle (hand-drawn, dashes, bold, over and under, coils, fading), share the
lines out between pens or fill the closed shapes of the couche."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import numpy as np

from .effect_kit import EffectSpec
from .generators import ParamSpec
from .lineops import (
    STROKE_MM,
    Raster,
    clip,
    contours,
    flatten,
    hatch,
    map_points,
    offset,
    shapes,
    silhouette,
    solid_fill,
    unflatten,
)
from .marks import INK_STYLES, MARKERS, coordinates, negative_ink
from .mirror_tiles import TILES, mirror_tiles
from .model import Line
from .settings_help import explained
from .sketch import fbm, noise, param
from .strokes import (
    COILS,
    ECHOES,
    FADES,
    SHARES,
    coils,
    echoes,
    faded,
    interlace,
    pen_list,
    shared,
)

P = dict[str, Any]
STEP = 0.5  # mm between points of a resampled line, before a deformation


@dataclass
class ModContext:
    width: float
    height: float
    rng: np.random.Generator
    # the grey of the couche's image at points in mm (0 black, 1 white, NaN out of it), if any
    gray: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None

    @property
    def centre(self) -> complex:
        return complex(self.width / 2, self.height / 2)

    def at(self, p: P) -> complex:
        return complex(self.width * float(p["cx"]) / 100, self.height * float(p["cy"]) / 100)

    def seed(self) -> int:
        return int(self.rng.integers(1 << 30))


Apply = Callable[[list[Line], P, ModContext], list[Line]]
Split = Callable[[list[Line], P, ModContext], dict[int, list[Line]]]


@dataclass(frozen=True)
class Modifier:
    id: str
    name: str
    category: str
    description: str
    params: list[ParamSpec]
    apply: Apply
    moves: bool = True  # changes where the lines are: the effect's own region no longer holds
    split: Split | None = None  # gives the lines of the whole couche to output layers of its own

    @property
    def spec(self) -> EffectSpec:
        return EffectSpec(
            id=self.id,
            name=self.name,
            category=self.category,
            description=self.description,
            params=explained(self.id, self.params),
        )


def _centre() -> list[ParamSpec]:
    return [
        param("cx", "Centre x", 50.0, -50, 150, 1, "%"),
        param("cy", "Centre y", 50.0, -50, 150, 1, "%"),
    ]


# --- deformations ----------------------------------------------------------------------------


def _warp(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    amp, scale, octaves = float(p["amplitude"]), float(p["scale"]), int(p["octaves"])
    seed = ctx.seed()

    def move(z: np.ndarray) -> np.ndarray:
        u, v = z.real / scale, z.imag / scale
        dx = fbm(u, v, octaves, seed)
        dy = fbm(u + 31.7, v - 12.4, octaves, seed + 7)
        return np.asarray(z + amp * (dx + 1j * dy))

    return map_points(lines, move, STEP)


def _swirl(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    c, radius, turns = ctx.at(p), float(p["radius"]), float(p["turns"])

    def move(z: np.ndarray) -> np.ndarray:
        d = z - c
        t = np.clip(1 - np.abs(d) / radius, 0, 1)
        return np.asarray(c + d * np.exp(1j * 2 * np.pi * turns * t * t))

    return map_points(lines, move, STEP)


def _waves(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    amp, period = float(p["amplitude"]), max(float(p["period"]), 0.5)
    rot = np.exp(1j * np.radians(float(p["angle"])))

    def move(z: np.ndarray) -> np.ndarray:
        along = (z * np.conj(rot)).real
        return np.asarray(z + 1j * rot * amp * np.sin(2 * np.pi * along / period))

    return map_points(lines, move, STEP)


def _lens(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    c, radius, power = ctx.at(p), float(p["radius"]), float(p["strength"])

    def move(z: np.ndarray) -> np.ndarray:
        d = z - c
        r = np.abs(d) / radius
        k = np.where(r < 1, np.power(np.maximum(r, 1e-9), power) / np.maximum(r, 1e-9), 1.0)
        return np.asarray(c + d * k)

    return map_points(lines, move, STEP)


def _polar(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    """The sheet rolled into a disc: x becomes the angle, y the distance to the centre."""
    kept = [ln for ln in lines if len(ln)]
    if not kept:
        return []
    every = np.concatenate(kept)
    x0, y0 = every.real.min(), every.imag.min()
    w = max(float(every.real.max() - x0), 1e-6)
    h = max(float(every.imag.max() - y0), 1e-6)
    c = ctx.centre
    outer = min(ctx.width, ctx.height) / 2 * float(p["size"]) / 100
    hole = float(p["hole"]) / 100
    turns = float(p["turns"])

    def move(z: np.ndarray) -> np.ndarray:
        # the drawing's own extent, not the sheet's: its margins leave no gap
        a = 2 * np.pi * turns * (z.real - x0) / w
        t = (z.imag - y0) / h
        r = outer * (1 - (1 - hole) * t if p["inside_out"] else hole + (1 - hole) * t)
        return np.asarray(c + r * np.exp(1j * (a - np.pi / 2)))

    return map_points(lines, move, STEP)


# --- repetitions -----------------------------------------------------------------------------


def _transform(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    c = ctx.centre
    k = float(p["scale"]) / 100 * np.exp(1j * np.radians(float(p["angle"])))
    shift = complex(float(p["dx"]), float(p["dy"]))
    return [c + (ln - c) * k + shift for ln in lines]


def _repeat(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    c = ctx.at(p)
    out: list[Line] = []
    scale, angle = float(p["scale"]) / 100, np.radians(float(p["angle"]))
    shift = complex(float(p["dx"]), float(p["dy"]))
    for i in range(int(p["copies"])):
        k = scale**i * np.exp(1j * angle * i)
        out += [c + (ln - c) * k + shift * i for ln in lines]
    return out


def _kaleido(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    c = ctx.at(p)
    n = int(p["segments"])
    wedge = 2 * np.pi / n
    start = np.radians(float(p["angle"]))

    def inside(z: np.ndarray) -> np.ndarray:
        a = np.mod(np.angle(z - c) - start, 2 * np.pi)
        return np.asarray(a < wedge)

    part = [ln - c for ln in clip(lines, inside)]
    turn = np.exp(1j * start)
    out: list[Line] = []
    for k in range(n):
        if p["mirror"] and k % 2:
            # reflected across the wedge's edge, so that neighbours meet
            out += [
                c + np.conj(ln * np.conj(turn)) * turn * np.exp(1j * wedge * (k + 1)) for ln in part
            ]
        else:
            out += [c + ln * np.exp(1j * wedge * k) for ln in part]
    return out


def _tiles(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    return mirror_tiles(
        lines,
        int(p["shape"]),
        float(p["size"]),
        float(p["angle"]),
        ctx.at(p),
        (ctx.width, ctx.height),
        bool(p["folds"]),
    )


def _negative(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    ink = negative_ink(
        lines,
        (ctx.width, ctx.height),
        float(p["width"]),
        int(p["style"]),
        float(p["dot"]),
        float(p["spacing"]),
        float(p["chaos"]),
        ctx.rng,
    )
    return (list(lines) if p["keep"] else []) + ink


def _coordinates(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    marks = coordinates(
        lines,
        float(p["every"]),
        int(p["marker"]),
        float(p["marker_size"]),
        bool(p["labels"]),
        float(p["text_size"]),
        ctx.height,
    )
    return (list(lines) if p["keep"] else []) + marks


MIRRORS = ["Gauche sur droite", "Haut sur bas", "Les quatre quarts"]


def _mirror(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    c = ctx.centre
    kind = int(p["axis"])
    out = list(lines)
    if kind in (1, 3):
        out = clip(out, lambda z: z.real <= c.real)
        out += [2 * c.real - np.conj(ln) for ln in out]
    if kind in (2, 3):
        out = clip(out, lambda z: z.imag <= c.imag)
        out += [np.conj(ln) + 2j * c.imag for ln in out]
    return out


# --- strokes ---------------------------------------------------------------------------------


def _hand(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    """Each line wobbles on its own, as drawn by hand; its ends overshoot a little."""
    pts = flatten(lines, STEP)
    if pts is None:
        return []
    amp, scale = float(p["amplitude"]), max(float(p["scale"]), 0.5)
    seed = ctx.seed()
    seg = np.abs(np.diff(pts.z, prepend=pts.z[:1]))
    seg[np.r_[True, pts.line[1:] != pts.line[:-1]]] = 0
    s = np.cumsum(seg)
    s -= np.repeat(s[np.r_[True, pts.line[1:] != pts.line[:-1]]], np.bincount(pts.line))
    lid = pts.line * 7.31
    pts.z = pts.z + amp * (noise(s / scale, lid, seed) + 1j * noise(s / scale, lid + 3.3, seed + 1))
    return unflatten(pts)


def _dash(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    pts = flatten(lines, 0.2)
    if pts is None:
        return []
    seg = np.abs(np.diff(pts.z, prepend=pts.z[:1]))
    new = np.r_[True, pts.line[1:] != pts.line[:-1]]
    seg[new] = 0
    s = np.cumsum(seg)
    s -= np.repeat(s[new], np.bincount(pts.line))
    period = float(p["dash"]) + float(p["gap"])
    keep = np.mod(s, period) < float(p["dash"])
    return unflatten(pts, keep, thin=True)


def _bold(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    out = list(lines)
    s = float(p["spacing"])
    for k in range(1, int(p["passes"])):
        d = s * ((k + 1) // 2) * (1 if k % 2 else -1)
        out += [offset(ln, d) for ln in lines]
    return out


def _echo(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    way, count, spacing = int(p["way"]), int(p["count"]), float(p["spacing"])
    out = echoes(lines, way, count, spacing, float(p["grow"]), bool(p["rounded"]))
    return (list(lines) if p["keep"] else []) + out


def _interlace(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    return interlace(lines, float(p["gap"]), float(p["ribbon"]), bool(p["flip"]))


def _coil(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    out = coils(lines, int(p["style"]), float(p["size"]), float(p["period"]), bool(p["thin"]))
    return (list(lines) if p["keep"] else []) + out


def _fade(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    begin, end = float(p["begin"]) / 100, float(p["end"]) / 100
    way, angle, piece = int(p["way"]), float(p["angle"]), float(p["piece"])
    return faded(lines, way, angle, ctx.at(p), begin, end, piece, ctx.rng)


def _share(lines: list[Line], p: P, ctx: ModContext) -> dict[int, list[Line]]:
    way, angle, blend = int(p["way"]), float(p["angle"]), float(p["blend"]) / 100
    pens = pen_list(str(p["pens"]))
    return shared(lines, pens, way, angle, ctx.at(p), blend, bool(p["cut"]), ctx.rng)


# --- fill and frame --------------------------------------------------------------------------

FILL_STYLES = [
    "Hachures",
    "Hachures croisées",
    "Contours concentriques",
    "Points",
    "Aplat (feutre)",
]
MARKER = 5  # the solid fill of a wide pen


def _fill(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    """The closed shapes of the couche (and its strokes, widened) filled."""
    if int(p["style"]) == MARKER:
        widen = float(p["widen"])
        region = shapes(lines, widen + STROKE_MM / 2 if widen > 0 else 0.0)
        solid = solid_fill(
            region,
            float(p["pen"]),
            float(p["overlap"]) / 100,
            float(p["angle"]),
            outline=bool(p["outline"]),
        )
        return (list(lines) if p["keep"] else []) + solid
    res = 0.25
    sil = silhouette(lines, ctx.width, ctx.height, res, strokes=float(p["widen"]) > 0)
    sil = sil.grown(float(p["widen"]))
    s, angle, style = float(p["spacing"]), float(p["angle"]), int(p["style"])
    fill: list[Line] = []
    if style in (1, 2):
        fill += clip(hatch(ctx.width, ctx.height, s, angle), sil)
        if style == 2:
            fill += clip(hatch(ctx.width, ctx.height, s, angle + 90), sil)
    elif style == 3:
        from scipy import ndimage

        depth = ndimage.distance_transform_edt(np.pad(sil.mask, 1)) * res
        for level in np.arange(s, float(depth.max()), s):
            fill += [ln - complex(res, res) for ln in contours(depth[1:-1, 1:-1] >= level, res)]
    else:
        g = np.arange(s / 2, ctx.width, s)
        h = np.arange(s / 2, ctx.height, s)
        xs, ys = np.meshgrid(g, h)
        z = (xs + 1j * ys).ravel()
        z = z[sil(z)]
        fill += [np.array([c, c + 0.2]) for c in z]
    return (list(lines) if p["keep"] else []) + fill


FRAMES = ["Rectangle", "Cercle", "Losange"]


def _frame(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    m = float(p["margin"])
    c = ctx.centre
    kind = int(p["shape"])
    hw, hh = ctx.width / 2 - m, ctx.height / 2 - m
    if kind == 1:

        def inside(z: np.ndarray) -> np.ndarray:
            return np.asarray((np.abs(z.real - c.real) <= hw) & (np.abs(z.imag - c.imag) <= hh))
    elif kind == 2:

        def inside(z: np.ndarray) -> np.ndarray:
            return np.asarray(np.abs(z - c) <= min(hw, hh))
    else:

        def inside(z: np.ndarray) -> np.ndarray:
            return np.asarray(np.abs(z.real - c.real) / hw + np.abs(z.imag - c.imag) / hh <= 1)

    out = clip(lines, inside, keep_inside=not p["outside"])
    if p["draw"]:
        if kind == 1:
            out.append(
                c
                + np.array(
                    [-hw - 1j * hh, hw - 1j * hh, hw + 1j * hh, -hw + 1j * hh, -hw - 1j * hh]
                )
            )
        elif kind == 2:
            t = np.linspace(0, 2 * np.pi, 721)
            out.append(c + min(hw, hh) * np.exp(1j * t))
        else:
            out.append(c + np.array([-hw, -1j * hh, hw, 1j * hh, -hw]))
    return out


FOLLOW = "follow"  # the modifier that reads the couche's image
FOLLOWS = ["Vagues", "Relief", "Traits effacés", "Tirets"]


def _follow(lines: list[Line], p: P, ctx: ModContext) -> list[Line]:
    """The lines of any effect made to show the couche's image; without one, left alone."""
    if ctx.gray is None:
        return lines
    pts = flatten(lines, 0.4)
    if pts is None:
        return []
    z = pts.z
    kind, period, size = int(p["kind"]), float(p["period"]), float(p["amplitude"])
    out = np.isnan(ctx.gray(z.real, z.imag))
    # a relief rises smoothly: the grey around each point, not the grain of the picture
    around = [0j]
    if kind == 2:
        around += [size * 0.15 * r * np.exp(1j * k * np.pi / 4) for k in range(8) for r in (1, 2)]
    reads = np.stack([ctx.gray((z + a).real, (z + a).imag) for a in around])
    gray = np.where(np.isnan(reads), 1.0, reads).mean(axis=0)
    dark = np.clip(0.5 - (gray - 0.5) * float(p["contrast"]), 0, 1)
    if bool(p["invert"]):
        dark = 1 - dark
    dark[out] = 0  # nothing to show out of the image, inverted or not
    kept = ~out if bool(p["inside"]) else np.ones(len(z), dtype=bool)
    if kind == 2:  # a relief seen from the side: the dark rises
        pts.z = z + size * dark * np.exp(-1j * np.radians(float(p["angle"])))
        return unflatten(pts, kept)
    if kind == 3:
        # each line has its own threshold, spread evenly over a pattern's successive lines
        rank = (np.arange(len(lines)) * 0.6180339887 + 0.5) % 1
        return unflatten(pts, kept & (dark > 0.04 + 0.92 * rank[pts.line]))
    first = np.diff(pts.line, prepend=-1) != 0
    step = np.abs(np.diff(z, prepend=z[:1]))
    step[first] = 0
    along = np.cumsum(step)  # on from line to line: a dash never starts again at each one
    if kind == 4:
        return unflatten(pts, kept & (dark > 0.04 + 0.92 * ((along / period) % 1)))
    ahead = np.diff(z, append=z[-1:])
    last = np.append(np.flatnonzero(first)[1:], len(z)) - 1
    ahead[last] = ahead[np.maximum(last - 1, 0)]
    side = 1j * ahead / np.maximum(np.abs(ahead), 1e-9)
    pts.z = z + side * size / 2 * dark * np.sin(2 * np.pi * along / period)
    return unflatten(pts, kept)


MODIFIERS: dict[str, Modifier] = {
    m.id: m
    for m in [
        Modifier(
            FOLLOW,
            "Suivre une image",
            "Image",
            "N'importe quel effet se met à montrer une image : ses traits ondulent, se soulèvent "
            "ou s'effacent selon ses gris.",
            [
                param(
                    "kind",
                    "Comment",
                    1,
                    choices=FOLLOWS,
                    help="Vagues et relief gardent les traits entiers ; les deux autres les "
                    "coupent, avec plus de levées du stylo.",
                ),
                param("amplitude", "Amplitude", 2.0, 0, 40, 0.1, "mm", "Vagues et relief."),
                param("period", "Période", 2.0, 0.5, 40, 0.1, "mm", "Vagues et tirets."),
                param("angle", "Direction", 90.0, -180, 180, 1, "°", "Relief : 90, vers le haut."),
                param("contrast", "Contraste", 1.4, 0.1, 5, 0.1),
                param("invert", "Inverser", False),
                param("inside", "Couper hors de l'image", True),
            ],
            _follow,
        ),
        Modifier(
            "warp",
            "Déformation par bruit",
            "Déformer",
            "Chaque point glisse selon un bruit fractal : tout ondule doucement.",
            [
                param("amplitude", "Amplitude", 6.0, 0, 100, 0.5, "mm"),
                param("scale", "Échelle", 60.0, 2, 500, 2, "mm"),
                param("octaves", "Détail", 3, 1, 8),
            ],
            _warp,
        ),
        Modifier(
            "swirl",
            "Tourbillon",
            "Déformer",
            "Tout tourne autour d'un centre, plus fort près du centre.",
            [
                *_centre(),
                param("radius", "Rayon", 100.0, 5, 600, 1, "mm"),
                param("turns", "Tours", 0.5, -4, 4, 0.05),
            ],
            _swirl,
        ),
        Modifier(
            "waves",
            "Ondulation",
            "Déformer",
            "Une vague régulière déplace les traits.",
            [
                param("amplitude", "Amplitude", 3.0, 0, 50, 0.1, "mm"),
                param("period", "Période", 30.0, 0.5, 300, 0.5, "mm"),
                param("angle", "Angle", 0.0, -180, 180, 1, "°"),
            ],
            _waves,
        ),
        Modifier(
            "lens",
            "Loupe",
            "Déformer",
            "Grossit (force < 1) ou resserre (force > 1) dans un disque.",
            [
                *_centre(),
                param("radius", "Rayon", 70.0, 5, 600, 1, "mm"),
                param("strength", "Force", 0.5, 0.1, 4, 0.05),
            ],
            _lens,
        ),
        Modifier(
            "polar",
            "Enroulement polaire",
            "Déformer",
            "La feuille roulée en disque : la largeur devient le tour, la hauteur le rayon. "
            "Une grille "
            "devient une cible, des lignes des rayons.",
            [
                param("size", "Taille", 95.0, 10, 200, 1, "%"),
                param("hole", "Trou central", 10.0, 0, 90, 1, "%"),
                param("turns", "Tours", 1.0, 0.1, 6, 0.05),
                param("inside_out", "Haut au centre", False),
            ],
            _polar,
        ),
        Modifier(
            "transform",
            "Transformation",
            "Répéter",
            "Agrandir, tourner, déplacer, autour du centre de la feuille.",
            [
                param("scale", "Échelle", 100.0, 1, 500, 1, "%"),
                param("angle", "Rotation", 0.0, -180, 180, 1, "°"),
                param("dx", "Décalage x", 0.0, -500, 500, 0.5, "mm"),
                param("dy", "Décalage y", 0.0, -500, 500, 0.5, "mm"),
            ],
            _transform,
            moves=True,
        ),
        Modifier(
            "repeat",
            "Répétition",
            "Répéter",
            "Des copies, chacune un peu plus petite, tournée ou décalée : échos, spirales, "
            "tunnels.",
            [
                param("copies", "Copies", 8, 1, 200),
                param("scale", "Échelle par copie", 90.0, 10, 150, 0.5, "%"),
                param("angle", "Rotation par copie", 5.0, -180, 180, 0.5, "°"),
                param("dx", "Décalage x par copie", 0.0, -100, 100, 0.1, "mm"),
                param("dy", "Décalage y par copie", 0.0, -100, 100, 0.1, "mm"),
                *_centre(),
            ],
            _repeat,
        ),
        Modifier(
            "kaleido",
            "Kaléidoscope",
            "Répéter",
            "Une part du dessin tournée autour du centre, en miroir ou non : une rosace.",
            [
                param("segments", "Parts", 8, 2, 48),
                param("mirror", "En miroir", True),
                param("angle", "Angle de départ", 0.0, -180, 180, 1, "°"),
                *_centre(),
            ],
            _kaleido,
        ),
        Modifier(
            "mirror",
            "Symétrie",
            "Répéter",
            "Une moitié du dessin reflétée sur l'autre.",
            [param("axis", "Axe", 1, choices=MIRRORS)],
            _mirror,
        ),
        Modifier(
            "tiles",
            "Pavage en miroir",
            "Répéter",
            "La part du dessin dans une tuile (triangle ou carré) reflétée de tuile en tuile "
            "sur toute la feuille, comme dans un kaléidoscope à trois ou quatre miroirs ; "
            "les plis peuvent être tracés, pour un découpage.",
            [
                param("shape", "Tuile", 1, choices=TILES),
                param("size", "Taille", 50.0, 5, 300, 1, "mm"),
                param("angle", "Rotation", 0.0, -180, 180, 1, "°"),
                *_centre(),
                param("folds", "Tracer les plis", False),
            ],
            _tiles,
        ),
        Modifier(
            "hand",
            "Main levée",
            "Trait",
            "Chaque trait tremble un peu, comme tracé à la main.",
            [
                param("amplitude", "Tremblement", 0.6, 0, 10, 0.05, "mm"),
                param("scale", "Longueur d'onde", 12.0, 0.5, 200, 0.5, "mm"),
            ],
            _hand,
        ),
        Modifier(
            "dash",
            "Pointillés",
            "Trait",
            "Les traits coupés en tirets.",
            [
                param("dash", "Tiret", 2.0, 0.2, 50, 0.1, "mm"),
                param("gap", "Espace", 1.5, 0.2, 50, 0.1, "mm"),
            ],
            _dash,
            moves=False,
        ),
        Modifier(
            "bold",
            "Gras",
            "Trait",
            "Chaque trait doublé à côté de lui-même : un trait plus épais.",
            [
                param("passes", "Passages", 3, 1, 12),
                param("spacing", "Écart", 0.3, 0.05, 3, 0.05, "mm"),
            ],
            _bold,
            moves=False,
        ),
        Modifier(
            "negative",
            "Encre négative",
            "Trait",
            "Les traits épaissis, et seul leur bord tracé : en points d'encre, d'un trait "
            "ou en tirets. Le trait devient un tube vide.",
            [
                param("width", "Épaisseur", 4.0, 0.5, 40, 0.1, "mm"),
                param("style", "Bord", 1, choices=INK_STYLES),
                param("dot", "Taille des points", 0.6, 0.1, 5, 0.05, "mm"),
                param("spacing", "Pas", 0.9, 0.2, 10, 0.05, "mm"),
                param(
                    "chaos",
                    "Désordre",
                    0.3,
                    0,
                    2,
                    0.05,
                    help="Les points sortent du bord et changent de taille.",
                ),
                param("keep", "Garder le trait", False),
            ],
            _negative,
        ),
        Modifier(
            "coordinates",
            "Coordonnées",
            "Trait",
            "Des repères le long des traits, avec la position de chacun écrite à côté "
            "(X depuis la gauche, Y depuis le bas de la feuille), comme les notes d'une "
            "machine.",
            [
                param("every", "Un repère tous les", 30.0, 2, 500, 1, "mm"),
                param("marker", "Repère", 1, choices=MARKERS),
                param("marker_size", "Taille du repère", 2.0, 0.5, 20, 0.1, "mm"),
                param("labels", "Écrire la position", True),
                param("text_size", "Taille du texte", 1.6, 0.5, 10, 0.1, "mm"),
                param("keep", "Garder le trait", True),
            ],
            _coordinates,
            moves=False,
        ),
        Modifier(
            "echo",
            "Contours en écho",
            "Répéter",
            "Le bord du dessin répété vers l'extérieur ou l'intérieur, comme des ondes autour "
            "d'un caillou.",
            [
                param("way", "Sens", 1, choices=ECHOES),
                param("count", "Échos", 6, 1, 60),
                param("spacing", "Écart", 2.0, 0.2, 40, 0.1, "mm"),
                param("grow", "Progression", 1.0, 0.7, 1.5, 0.01),
                param("rounded", "Coins arrondis", True),
                param("keep", "Garder le dessin", True),
            ],
            _echo,
        ),
        Modifier(
            "interlace",
            "Entrelacs",
            "Trait",
            "À chaque croisement, un trait passe dessus et l'autre s'interrompt : le dessin a "
            "l'air tressé.",
            [
                param("gap", "Jeu", 0.8, 0.1, 10, 0.1, "mm"),
                param("ribbon", "Largeur du ruban", 0.0, 0, 20, 0.1, "mm"),
                param("flip", "Inverser dessus et dessous", False),
            ],
            _interlace,
        ),
        Modifier(
            "coil",
            "Ressort",
            "Trait",
            "Chaque trait devient une suite de boucles, de vagues ou de zigzags qui le suit.",
            [
                param("style", "Forme", 1, choices=COILS),
                param("size", "Largeur", 3.0, 0.2, 40, 0.1, "mm"),
                param("period", "Pas", 2.0, 0.3, 40, 0.1, "mm"),
                param("thin", "Affiner les bouts", False),
                param("keep", "Garder le trait", False),
            ],
            _coil,
        ),
        Modifier(
            "fade",
            "Estompe",
            "Trait",
            "Des morceaux de trait effacés au hasard, de plus en plus nombreux : le dessin se "
            "dissout.",
            [
                param("way", "Où", 1, choices=FADES),
                param("angle", "Direction", 0.0, -180, 180, 5, "°", when={"way": [1]}),
                param("cx", "Centre x", 50.0, -50, 150, 1, "%", when={"way": [2, 3]}),
                param("cy", "Centre y", 50.0, -50, 150, 1, "%", when={"way": [2, 3]}),
                param("begin", "Début", 20.0, 0, 100, 1, "%"),
                param("end", "Fin", 100.0, 0, 150, 1, "%"),
                param("piece", "Taille des morceaux", 4.0, 0.5, 100, 0.5, "mm"),
            ],
            _fade,
            moves=False,
        ),
        Modifier(
            "pens",
            "Dégradé de stylos",
            "Stylos",
            "Répartit les traits de la couche entre plusieurs stylos de votre boîte.",
            [
                param("pens", "Stylos", "1,2,3", editor="pens"),
                param("way", "Répartir", 1, choices=SHARES),
                param("angle", "Direction", 0.0, -180, 180, 5, "°", when={"way": [1, 3]}),
                param("cx", "Centre x", 50.0, -50, 150, 1, "%", when={"way": [2, 3]}),
                param("cy", "Centre y", 50.0, -50, 150, 1, "%", when={"way": [2, 3]}),
                param("blend", "Mélange", 20.0, 0, 100, 5, "%", when={"way": [1, 2, 3, 5]}),
                param("cut", "Couper les traits", True, when={"way": [1, 2, 3]}),
            ],
            lambda lines, p, ctx: [ln for v in _share(lines, p, ctx).values() for ln in v],
            moves=False,
            split=_share,
        ),
        Modifier(
            "fill",
            "Remplissage",
            "Remplir",
            "Remplit les formes fermées de la couche (et ses traits élargis) de hachures, "
            "de contours concentriques, de points, ou d'un aplat au feutre : des "
            "allers-retours de la largeur de la pointe, avec très peu de levers.",
            [
                param("style", "Style", 1, choices=FILL_STYLES),
                param("spacing", "Pas", 1.2, 0.2, 30, 0.1, "mm", "Sauf pour l'aplat au feutre."),
                param("angle", "Angle", 45.0, -180, 180, 1, "°"),
                param(
                    "pen",
                    "Largeur de la pointe",
                    4.0,
                    0.5,
                    15,
                    0.1,
                    "mm",
                    "Aplat au feutre : largeur du trait du feutre ou du surligneur. L'encre "
                    "reste dans la forme ; les parties plus fines que la pointe restent vides.",
                ),
                param(
                    "overlap",
                    "Chevauchement",
                    15.0,
                    0,
                    60,
                    1,
                    "%",
                    "Aplat au feutre : part de la largeur que deux passages voisins partagent. "
                    "Plus il est grand, moins il reste de blanc entre eux.",
                ),
                param(
                    "outline",
                    "Contour",
                    True,
                    help="Aplat au feutre : trace d'abord le bord de la forme, pour un bord net ; "
                    "sans lui, les allers-retours laissent des festons au bord.",
                ),
                param(
                    "widen",
                    "Élargir les traits",
                    0.0,
                    0,
                    30,
                    0.25,
                    "mm",
                    "Pour remplir un texte : ses lettres épaissies.",
                ),
                param("keep", "Garder les contours", True),
            ],
            _fill,
            moves=False,
        ),
        Modifier(
            "frame",
            "Cadre",
            "Remplir",
            "Garde ce qui est dans un cadre (ou en dehors), et peut le tracer.",
            [
                param("shape", "Forme", 1, choices=FRAMES),
                param("margin", "Marge", 15.0, -100, 200, 1, "mm"),
                param("outside", "Garder le dehors", False),
                param("draw", "Tracer le cadre", False),
            ],
            _frame,
        ),
    ]
}


def modifier_specs() -> list[EffectSpec]:
    return [m.spec for m in MODIFIERS.values()]


def region_kept(modifiers: list[Modifier]) -> bool:
    return not any(m.moves for m in modifiers)


__all__ = ["MODIFIERS", "ModContext", "Modifier", "Raster", "modifier_specs", "region_kept"]
