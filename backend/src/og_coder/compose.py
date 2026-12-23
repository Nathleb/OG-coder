"""Composition of a sheet (CMP-1 to CMP-10): couches stacked like layers in a paint program.
Each couche is an effect (a sketch of the folder, a built-in effect, or the lines of a file:
an SVG, a G-code, merged couches) with its settings, the image it reads if any, its modifiers,
the retouches made by hand, its size, rotation and position, a pen layer and a mode:

- draw: its lines are added;
- cover: added, and the lines of the couches below are erased under its silhouette;
- clip: not drawn; the couches below keep only what lies inside its silhouette;
- cut: not drawn; the couches below lose what lies inside its silhouette.

The list goes from the top couche to the bottom one, as in a layers panel. A Gris tracé
couche (CMP-6, the effect `field`) also has a `Trace`: the zone of its grey and the
techniques that draw it.
Ready-made compositions are in `EXAMPLES`; `random_example` draws one at random.
"""

from __future__ import annotations

import math
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .cleanup import Transform
from .edits import Edit, apply_edits
from .generators import ParamSpec, ParamValue, clamp_values
from .image import ImageParams
from .lineops import Region, clip, region_raster, silhouette
from .model import Drawing, Layer, LayerPen, Line
from .modifiers import MODIFIERS, ModContext, region_kept
from .progress import Tick
from .traces import FIELD_STYLE, Trace, Zone, style_technique

SELF = "self"  # the effect of a couche that runs the open sketch
SKETCH_PREFIX = "sketch:"  # followed by the file name of a sketch of the folder
FIELD = "field"  # the effect of a Gris tracé couche (CMP-6)
DRAWING = "drawing"  # the effect of a couche whose lines come from a file, or are all by hand
IMAGE_SOURCE = 1  # the grey source that is the couche's image
SILHOUETTE_MM = 0.25  # cell of the rasters of the masks
MAX_PEN = 24
MAX_SHIFT = 2000.0  # mm, a couche's position either way


class Step(BaseModel):
    """An effect or a modifier and its settings."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    id: str
    params: dict[str, ParamValue] = Field(default_factory=dict)


class SheetImage(BaseModel):
    """An image on the sheet and its treatment (PRE-1 to PRE-6). Couches name it: those that
    name the same one share its settings."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    asset: str = ""  # its file in the store; "": the image the document was opened with
    name: str = ""
    params: ImageParams = Field(default_factory=ImageParams)


class Couche(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    uid: str = "1"  # stable id, part of the couche's seed so that reordering keeps drawings
    name: str = ""  # its output layer's name when set
    effect: Step = Field(default_factory=lambda: Step(id=SELF))
    mode: Literal["draw", "cover", "clip", "cut"] = "draw"
    gap: float = Field(1.0, ge=-30, le=60, description="silhouette widened by this, mm")
    pen: int = Field(0, ge=0, le=MAX_PEN, description="0: the layers of the effect")
    seed: int = Field(0, ge=0, le=99_999)
    visible: bool = True
    locked: bool = False  # CMP-5: a new draw at random keeps it as it is
    modifiers: list[Step] = Field(default_factory=list)
    trace: Trace | None = None  # CMP-6: a Gris tracé couche's zone and techniques
    image: str | None = None  # the image it reads: a key of the document's images
    zone: Zone | None = None  # CMP-11: its lines kept to this part of its image
    asset: str | None = None  # the file of a drawing couche; None: an empty one, to draw on
    edits: list[Edit] = Field(default_factory=list, max_length=5000)  # CMP-10
    # CMP-8: its size, rotation and position, applied after its modifiers and retouches, mm
    # rightwards and upwards like the placement's offset; its surface and its image follow
    scale: float = Field(100.0, gt=0, le=2000, description="%")
    rotation: float = Field(0.0, ge=-360, le=360, description="degrees, anticlockwise")
    dx: float = Field(0.0, ge=-MAX_SHIFT, le=MAX_SHIFT)
    dy: float = Field(0.0, ge=-MAX_SHIFT, le=MAX_SHIFT)

    def transform(self, pivot: complex) -> Transform:
        """Its size and rotation about a point, then its position, in page space (Y down)."""
        shift = complex(self.dx, -self.dy)
        if self.scale == 100 and self.rotation % 360 == 0:
            return Transform(1.0, shift)
        k = self.scale / 100 * complex(np.exp(-1j * np.radians(self.rotation)))
        return Transform(k, pivot - pivot * k + shift)

    @model_validator(mode="before")
    @classmethod
    def _field_style(cls, data: Any) -> Any:
        """A Gris tracé couche saved with a style and a density gets the technique that
        draws like them (CMP-6)."""
        if not isinstance(data, dict) or data.get("trace") is not None:
            return data
        effect = data.get("effect")
        step = effect.model_dump() if isinstance(effect, Step) else effect
        if not isinstance(step, dict) or step.get("id") != FIELD:
            return data
        params = dict(step.get("params") or {})
        try:
            style = int(float(params.pop("style", FIELD_STYLE)))
            density = float(params.pop("density", 1.0))
        except (TypeError, ValueError):
            style, density = FIELD_STYLE, 1.0
        trace = Trace(generators=[style_technique(style, density)])
        return {**data, "effect": {"id": FIELD, "params": params}, "trace": trace}


IMAGE_KEY = "image"  # the first image of a document


def draws_image(couche: Couche) -> bool:
    """A Gris tracé couche of its image (CMP-7), drawn on the pixels of that image."""
    return (
        couche.effect.id == FIELD
        and couche.image is not None
        and couche.effect.params.get("field") == IMAGE_SOURCE
    )


def image_couche(
    uid: str, name: str, pen: int, trace: Trace | None = None, image: str = IMAGE_KEY
) -> Couche:
    """A Gris tracé couche of an image, over the whole image (CMP-7)."""
    return Couche(
        uid=uid,
        name=name,
        effect=Step(id=FIELD, params={"field": IMAGE_SOURCE, "margin": 0}),
        pen=pen,
        trace=trace or Trace(),
        image=image,
    )


@dataclass
class Drawn:
    """What an effect drew: lines by layer, and the region it says it covers."""

    layers: dict[int, list[Line]]
    names: dict[int, str]
    region: Callable[[np.ndarray], np.ndarray] | None
    solid: bool = True  # closed lines cover their inside; text covers only its strokes
    pens: dict[int, LayerPen] = field(default_factory=dict)  # servo and feed of its layers
    colors: dict[int, str] = field(default_factory=dict)  # GEN-12: of its layers
    pivot: complex | None = None  # what its size turns about; None: the centre of the sheet


def couche_rng(seed: int, couche: Couche) -> np.random.Generator:
    return np.random.default_rng([int(seed), couche.seed, zlib.crc32(couche.uid.encode())])


@dataclass
class Part:
    """A couche's own lines on the sheet, by output layer, and what put them there."""

    layers: dict[int, list[Line]]
    transform: Transform


Parts = dict[str, Part]  # by couche uid


def _moved_region(region: Region, tr: Transform) -> Region:
    return lambda z: region((z - tr.t) / tr.k)


def _moved(layers: dict[int, list[Line]], tr: Transform) -> dict[int, list[Line]]:
    if tr.k == 1:
        return {k: [ln + tr.t for ln in v] for k, v in layers.items()} if tr.t else layers
    return {k: [ln * tr.k + tr.t for ln in v] for k, v in layers.items()}


def compose(
    couches: list[Couche],
    sheet: tuple[float, float],
    draw: Callable[[Couche, int], Drawn],
    tick: Tick,
    parts: Parts | None = None,
) -> Drawing:
    """Run the couches from the bottom up. `draw(couche, index)` runs one effect, whose
    result may be cached: the couche's modifiers, retouches (CMP-10) and place on the sheet
    (CMP-8) apply here. `parts` receives the lines of each couche, before the couches above
    it cover or mask them."""
    width, height = sheet
    below: dict[int, list[Line]] = {}
    names: dict[int, str] = {}
    pens: dict[int, LayerPen] = {}
    colors: dict[int, str] = {}
    shown = [(i, c) for i, c in enumerate(couches) if c.visible]
    for done, (index, couche) in enumerate(reversed(shown)):
        stage = f"Couche {index + 1}"
        tick(stage, done / max(len(shown), 1))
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
            tick(stage, None)  # a modifier may take a while on a dense couche
            layers = {k: mod.apply(v, values, ctx) for k, v in layers.items()}
        pivot = complex(width / 2, height / 2) if drawn.pivot is None else drawn.pivot
        place = couche.transform(pivot)
        whole = layers  # the retouches take ink off, never surface
        if couche.edits:
            tick(stage, None)
            layers = apply_edits(layers, couche.edits, couche.pen or 1)
        layers = _moved(layers, place)
        if couche.pen:
            merged = [ln for lines in layers.values() for ln in lines]
            layers = {couche.pen: merged}
            names.setdefault(couche.pen, couche.name or f"Calque {couche.pen}")
        else:
            # the effect's layers keep their names and pen settings; a forced pen drops them
            for k in layers:
                if k not in names:
                    own = drawn.names.get(k)
                    # a file's layers keep their own names, an effect's take the couche's
                    first, then = (own, couche.name) if couche.asset else (couche.name, own)
                    names[k] = first or then or f"Calque {k}"
                    if k in drawn.pens:
                        pens[k] = drawn.pens[k]
        if parts is not None:
            parts[couche.uid] = Part(layers, place)
        for k, color in drawn.colors.items():
            colors.setdefault(couche.pen or k, color)
        if couche.mode != "draw" and below:
            tick(stage, None)
            if drawn.region is not None and region_kept(mods):
                region = _moved_region(drawn.region, place)
                mask = region_raster(region, width, height, SILHOUETTE_MM)
            else:
                mine = [ln for lines in _moved(whole, place).values() for ln in lines]
                mask = silhouette(mine, width, height, SILHOUETTE_MM, solid=drawn.solid)
            mask = mask.grown(couche.gap)
            tick(stage, None)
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
            out.append(Layer(k, name, below[k], colors.get(k), servo=pen.servo, feed=pen.feed))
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


# --- compositions drawn at random (CMP-5) ------------------------------------------------------

# effects whose surface makes a good mask for the couches below; text only covers or cuts,
# its thin strokes would keep almost nothing
_MASKS = ("shape", "zones", "text", "packing", "subdivision", "grid")
_CLIPS = ("shape", "zones", "packing", "subdivision", "grid")
# effects that draw one figure, not the whole sheet: a modifier that keeps one wedge or
# tile of the sheet would often keep nothing of them
_FIGURES = ("shape", "text", "spirograph")
_WHOLE_SHEET_MODS = ("kaleido", "tiles", "mirror", "frame")
# effects that need text of the user's, or are a technique of the image rather than a picture
_NOT_RANDOM = ("ascii", "text_wall", "text_path")
# settings that make a computation longer as they grow: never raised
_COSTLY = ("iterations", "tries", "points", "nodes", "sources", "rings", "copies", "count")
# settings that make it longer as they shrink (a cell, a step): never lowered
_FINE = ("cell", "step", "spacing", "fill_spacing", "r_min", "min_size", "dot", "every")
_SMALLEST = 0.6
_LARGEST = 2.2
_MODES = ("draw", "cover", "clip", "cut")


def _random_value(spec: ParamSpec, rng: np.random.Generator) -> ParamValue | None:
    """A value of the setting drawn near its default, or None to keep the default."""
    if spec.type == "text" or spec.name in ("margin", "field") or rng.random() < 0.4:
        return None
    if spec.type == "bool":
        return bool(rng.random() < 0.5)
    lo = spec.min if spec.min is not None else -math.inf
    hi = spec.max if spec.max is not None else math.inf
    if spec.choices:
        return int(rng.integers(int(lo), int(hi) + 1))
    if spec.name in ("cx", "cy"):
        return float(round(rng.uniform(30, 70)))
    default = float(spec.default)
    top = 1.0 if spec.name in _COSTLY else _LARGEST
    bottom = 1.0 if spec.name in _FINE else _SMALLEST
    if default > 0:
        value = default * math.exp(rng.uniform(math.log(bottom), math.log(top)))
    else:
        span = (hi - lo) if math.isfinite(hi - lo) else 10.0
        value = default + rng.uniform(-0.25, 0.25) * span
    value = min(max(value, lo), hi)
    if spec.type == "int":
        return round(value)
    step = spec.step or 0.01
    return float(round(value / step) * step)


def _random_step(item_id: str, params: list[ParamSpec], rng: np.random.Generator) -> Step:
    chosen: dict[str, ParamValue] = {}
    for spec in params:
        value = _random_value(spec, rng)
        if value is not None:
            chosen[spec.name] = value
    return Step(id=item_id, params=chosen)


def _random_couche(k: int, count: int, rng: np.random.Generator) -> Couche:
    """The couche at position k (0 on top) of a composition of `count` drawn at random."""
    from .effects import EFFECTS

    pool = [e for e in EFFECTS.values() if e.id not in _NOT_RANDOM]
    masks = [e for e in pool if e.id in _MASKS]
    clips = [e for e in pool if e.id in _CLIPS]
    bottom = k == count - 1  # the list goes from the top couche down
    mode = "draw" if bottom else str(rng.choice(_MODES, p=[0.3, 0.3, 0.25, 0.15]))
    choices = pool if mode == "draw" else clips if mode == "clip" else masks
    effect = choices[int(rng.integers(len(choices)))]
    mods = [
        m for m in MODIFIERS.values() if not (effect.id in _FIGURES and m.id in _WHOLE_SHEET_MODS)
    ]
    picked = rng.choice(len(mods), size=int(rng.choice([0, 1, 1, 2])), replace=False)
    modifiers = [_random_step(mods[i].id, mods[i].params, rng) for i in picked]  # drawn first
    return Couche(
        uid=f"h{k + 1}",
        effect=_random_step(effect.id, effect.params, rng),
        mode=mode,
        gap=float(rng.choice([0.0, 1.0, 2.0])),
        pen=int(rng.integers(1, 4)) if count > 1 and rng.random() < 0.6 else 0,
        modifiers=modifiers,
    )


def _couche_name(c: Couche) -> str:
    from .effects import EFFECTS

    effect = EFFECTS[c.effect.id].name if c.effect.id in EFFECTS else c.effect.id
    return effect + "".join(f" + {MODIFIERS[m.id].name}" for m in c.modifiers if m.id in MODIFIERS)


def _new_settings(c: Couche, rng: np.random.Generator) -> Couche:
    """The same effect and modifiers with their settings drawn again and a new seed; a
    setting that is not drawn (a text) keeps its value."""
    from .effects import EFFECTS

    def again(step: Step, params: list[ParamSpec] | None) -> Step:
        drawn = _random_step(step.id, params, rng).params if params else {}
        return Step(id=step.id, params={**step.params, **drawn})

    spec = EFFECTS.get(c.effect.id)
    return c.model_copy(
        update={
            "effect": again(c.effect, spec.params if spec else None),
            "modifiers": [
                again(m, MODIFIERS[m.id].params if m.id in MODIFIERS else None) for m in c.modifiers
            ],
            "seed": int(rng.integers(0, 99_999)),
        }
    )


def kept_by_chance(couche: Couche) -> bool:
    """CMP-5: chance leaves a locked couche alone, and what is the user's own: an image, the
    lines of a file, merged couches."""
    return couche.locked or couche.image is not None or couche.effect.id == DRAWING


def reroll(couches: list[Couche], seed: int, settings_only: bool) -> list[Couche]:
    """CMP-5: the composition drawn again at random, the couches `kept_by_chance` as they are.
    With `settings_only`, each other couche keeps its effect, mode and modifiers and draws
    their settings again; otherwise it is drawn anew in its place (and with no couche
    kept, the whole composition is, its number of couches too)."""
    if not settings_only and not any(kept_by_chance(c) for c in couches):
        return random_example(seed).couches
    rng = np.random.default_rng([seed, 4022])
    out = []
    for k, c in enumerate(couches):
        if kept_by_chance(c):
            out.append(c)
        elif settings_only:
            out.append(_new_settings(c, rng))
        else:
            out.append(_random_couche(k, len(couches), rng).model_copy(update={"uid": c.uid}))
    return out


def random_example(seed: int) -> Example:
    """A composition drawn at random from the effects and modifiers (CMP-5): one to three
    couches, the lower ones drawn, the upper ones drawn, covering, keeping or cutting the
    ones below, each with up to two modifiers, its settings drawn near their defaults. The
    same seed gives the same composition."""
    rng = np.random.default_rng([seed, 4021])
    count = int(rng.choice([1, 2, 2, 3]))
    couches = [_random_couche(k, count, rng) for k in range(count)]
    names = [_couche_name(c) for c in couches]
    return Example(
        name=f"Hasard n° {seed}",
        description=" · ".join(names),
        couches=couches,
    )
