"""Composition of the workshop (CMP-1 to CMP-4): couches stacked like layers in a paint
program. Each couche is an effect (the open sketch, another sketch of the folder, or a
built-in effect) with its settings, its modifiers, a pen layer and a mode:

- draw: its lines are added;
- cover: added, and the lines of the couches below are erased under its silhouette;
- clip: not drawn; the couches below keep only what lies inside its silhouette;
- cut: not drawn; the couches below lose what lies inside its silhouette.

The list goes from the top couche to the bottom one, as in a layers panel.
"""

from __future__ import annotations

import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from .generators import ParamValue, clamp_values
from .lineops import clip, region_raster, silhouette
from .model import Drawing, Layer, LayerPen, Line
from .modifiers import MODIFIERS, ModContext, region_kept
from .progress import Tick

SELF = "self"  # the effect of a couche that runs the open sketch
SKETCH_PREFIX = "sketch:"  # followed by the file name of a sketch of the folder
SILHOUETTE_MM = 0.25  # cell of the rasters of the masks
MAX_PEN = 12


class Step(BaseModel):
    """An effect or a modifier and its settings."""

    id: str
    params: dict[str, ParamValue] = Field(default_factory=dict)


class Couche(BaseModel):
    uid: str = "1"  # stable id, part of the couche's seed so that reordering keeps drawings
    effect: Step = Field(default_factory=lambda: Step(id=SELF))
    mode: Literal["draw", "cover", "clip", "cut"] = "draw"
    gap: float = Field(1.0, ge=-30, le=60, description="silhouette widened by this, mm")
    pen: int = Field(0, ge=0, le=MAX_PEN, description="0: the layers of the effect")
    seed: int = Field(0, ge=0, le=99_999)
    visible: bool = True
    modifiers: list[Step] = Field(default_factory=list)


@dataclass
class Drawn:
    """What an effect drew: lines by layer, and the region it says it covers."""

    layers: dict[int, list[Line]]
    names: dict[int, str]
    region: Callable[[np.ndarray], np.ndarray] | None
    solid: bool = True  # closed lines cover their inside; text covers only its strokes
    pens: dict[int, LayerPen] = field(default_factory=dict)  # servo and feed of its layers


def couche_rng(seed: int, couche: Couche) -> np.random.Generator:
    return np.random.default_rng([int(seed), couche.seed, zlib.crc32(couche.uid.encode())])


def compose(
    couches: list[Couche],
    sheet: tuple[float, float],
    draw: Callable[[Couche, int], Drawn],
    tick: Tick,
) -> Drawing:
    """Run the couches from the bottom up. `draw(couche, index)` runs one effect."""
    width, height = sheet
    below: dict[int, list[Line]] = {}
    names: dict[int, str] = {}
    pens: dict[int, LayerPen] = {}
    shown = [(i, c) for i, c in enumerate(couches) if c.visible]
    for done, (index, couche) in enumerate(reversed(shown)):
        tick(f"Couche {index + 1}", done / max(len(shown), 1))
        drawn = draw(couche, index)
        rng = np.random.default_rng([couche.seed, zlib.crc32(couche.uid.encode()), 7])
        ctx = ModContext(width, height, rng)
        mods = [MODIFIERS[m.id] for m in couche.modifiers if m.id in MODIFIERS]
        layers = drawn.layers
        for step in couche.modifiers:
            mod = MODIFIERS.get(step.id)
            if mod is None:
                continue
            values = clamp_values(mod.params, step.params)
            layers = {k: mod.apply(v, values, ctx) for k, v in layers.items()}
        if couche.pen:
            merged = [ln for lines in layers.values() for ln in lines]
            layers = {couche.pen: merged}
            names.setdefault(couche.pen, f"Calque {couche.pen}")
        else:
            # the effect's layers keep their names and pen settings; a forced pen drops them
            for k in layers:
                if k not in names:
                    names[k] = drawn.names.get(k, f"Calque {k}")
                    if k in drawn.pens:
                        pens[k] = drawn.pens[k]
        if couche.mode != "draw" and below:
            mine = [ln for lines in layers.values() for ln in lines]
            if drawn.region is not None and region_kept(mods):
                mask = region_raster(drawn.region, width, height, SILHOUETTE_MM)
            else:
                mask = silhouette(mine, width, height, SILHOUETTE_MM, solid=drawn.solid)
            mask = mask.grown(couche.gap)
            keep_inside = couche.mode == "clip"
            below = {k: clip(v, mask, keep_inside) for k, v in below.items()}
        if couche.mode in ("draw", "cover"):
            for k, v in layers.items():
                below.setdefault(k, []).extend(v)
    out = []
    for k in sorted(below):
        if below[k]:
            pen = pens.get(k, LayerPen())
            name = names.get(k, f"Calque {k}")
            out.append(Layer(k, name, below[k], servo=pen.servo, feed=pen.feed))
    return Drawing(out)


class Example(BaseModel):
    """A ready-made composition (CMP-4), to start from."""

    name: str
    description: str
    couches: list[Couche]


def _c(
    uid: str,
    effect: str,
    mode: str = "draw",
    *mods: Step,
    gap: float = 1.0,
    pen: int = 0,
    **params: ParamValue,
) -> Couche:
    return Couche.model_validate(
        {
            "uid": uid,
            "effect": {"id": effect, "params": params},
            "mode": mode,
            "gap": gap,
            "pen": pen,
            "modifiers": [m.model_dump() for m in mods],
        }
    )


def _m(mod: str, **params: ParamValue) -> Step:
    return Step(id=mod, params=params)


EXAMPLES = [
    Example(
        name="Lettres de corail",
        description="Un texte sert de masque à une réaction-diffusion.",
        couches=[
            _c("t", "text", "clip", gap=7, text="OG", size=170, font=8),
            _c("r", "reaction", kind=1, cell=0.5),
        ],
    ),
    Example(
        name="Étoile sur moiré",
        description="Deux trames presque parallèles font un moiré ; une étoile remplie le cache.",
        couches=[
            _c(
                "s",
                "shape",
                "cover",
                _m("fill", style=3, spacing=2),
                gap=2,
                kind=3,
                size=150,
                sides=7,
            ),
            _c("a", "pattern", spacing=1.5, angle=30),
            _c("b", "pattern", pen=2, spacing=1.5, angle=33),
        ],
    ),
    Example(
        name="Rosace de Truchet",
        description="Les tuiles de Truchet repliées en kaléidoscope, dans un cercle.",
        couches=[
            _c(
                "k",
                "sketch:truchet.py",
                "draw",
                _m("kaleido", segments=10),
                _m("frame", shape=2, draw=True),
            ),
        ],
    ),
    Example(
        name="Cible 10 PRINT",
        description="Une mosaïque de / et de \\ enroulée en disque.",
        couches=[_c("g", "glyphs", "draw", _m("polar", hole=15), chars="/\\", cell=5)],
    ),
    Example(
        name="Tissage",
        description="Des lignes de flux passent par-dessus une croissance différentielle.",
        couches=[
            _c("f", "sketch:champ_de_flux.py", "cover", gap=1.2, pen=2, lines=300),
            _c("g", "growth", iterations=1200),
        ],
    ),
    Example(
        name="Ramifications dans un cercle",
        description="Des nervures qui partent du bord vers le centre, gardées dans un disque.",
        couches=[
            _c("o", "shape", size=170),
            _c("m", "shape", "clip", gap=-2, size=170),
            _c("v", "veins", roots=3, root_count=12, spread=2, sources=4000),
        ],
    ),
    Example(
        name="Bulles sur la houle",
        description="Un empilement de cercles cache des vagues.",
        couches=[
            _c("p", "packing", "cover", gap=1.5, r_max=30, r_min=3, tries=4000, fill=3),
            _c("w", "pattern", kind=7, spacing=2.5, amplitude=3, period=25),
        ],
    ),
    Example(
        name="Spirale de mots dans un cœur",
        description="Un texte en spirale, découpé par un cœur.",
        couches=[
            _c("h", "shape", "clip", gap=0, kind=4, size=170),
            _c("t", "text_path", size=4, spacing=5.5),
        ],
    ),
    Example(
        name="Attracteur tourbillonnant",
        description="Un attracteur étrange tordu par un tourbillon.",
        couches=[_c("a", "attractor", "draw", _m("swirl", radius=140, turns=0.6))],
    ),
    Example(
        name="Mondrian à main levée",
        description="Une subdivision déformée par un bruit et tracée en tremblant.",
        couches=[
            _c(
                "s",
                "subdivision",
                "draw",
                _m("warp", amplitude=8, scale=120),
                _m("hand", amplitude=0.4),
            ),
        ],
    ),
    Example(
        name="Labyrinthe polaire",
        description="Un labyrinthe enroulé en cible.",
        couches=[_c("m", "maze", "draw", _m("polar", hole=12), cell=5)],
    ),
    Example(
        name="Portrait typographique",
        description="Joignez une image : le texte grossit et s'épaissit dans ses sombres.",
        couches=[_c("t", "text_wall", size=4)],
    ),
]
