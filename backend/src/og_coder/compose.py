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

import hashlib
import math
import zlib
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import partial
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .cache import Lru
from .cleanup import Transform
from .edits import Edit, apply_edits
from .generators import ParamSpec, ParamValue, clamp_values
from .image import ImageParams
from .lineops import Raster, Region, clip, region_raster, silhouette
from .model import Drawing, Layer, LayerPen, Line
from .modifiers import FOLLOW, MODIFIERS, ModContext, region_kept
from .progress import Tick
from .traces import FIELD_STYLE, Trace, Zone, style_technique

SELF = "self"  # the effect of a couche that runs the open sketch
SKETCH_PREFIX = "sketch:"  # followed by the file name of a sketch of the folder
FIELD = "field"  # the effect of a Gris tracé couche (CMP-6)
DRAWING = "drawing"  # the effect of a couche whose lines come from a file, or are all by hand
IMAGE_SOURCE = 1  # the grey source that is the couche's image
SILHOUETTE_MM = 0.25  # cell of the rasters of the masks
MAX_PEN = 24
# a couche's position either way, mm, and its size, %: wide enough for a tiny file fitted to a
# sheet, or a G-code drawn far from its origin
MAX_SHIFT = 20_000.0
MAX_SCALE = 100_000.0


class Step(BaseModel):
    """An effect or a modifier and its settings."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    id: str
    params: dict[str, ParamValue] = Field(default_factory=dict)
    locks: list[str] = Field(default_factory=list, max_length=500)  # settings chance keeps


# what chance keeps, which changes nothing that is drawn: left out of the keys of the caches
CHANCE_ONLY: dict[str, Any] = {
    "locked": True,
    "effect": {"locks"},
    "modifiers": {"__all__": {"locks"}},
    "trace": {"generators": {"__all__": {"locks"}}},
}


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
    scale: float = Field(100.0, gt=0, le=MAX_SCALE, description="%")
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
    # the grey of the couche's image, for a modifier that follows it (NaN out of the image)
    gray: Callable[[np.ndarray, np.ndarray], np.ndarray] | None = None


def couche_rng(seed: int, couche: Couche) -> np.random.Generator:
    return np.random.default_rng([int(seed), couche.seed, zlib.crc32(couche.uid.encode())])


@dataclass
class Part:
    """A couche's own lines on the sheet, by output layer, and what put them there."""

    layers: dict[int, list[Line]]
    transform: Transform
    key: str = ""  # of everything it comes from; empty: not cached


Parts = dict[str, Part]  # by couche uid


def _moved_region(region: Region, tr: Transform) -> Region:
    return lambda z: region((z - tr.t) / tr.k)


def _moved(layers: dict[int, list[Line]], tr: Transform) -> dict[int, list[Line]]:
    if tr.k == 1:
        return {k: [ln + tr.t for ln in v] for k, v in layers.items()} if tr.t else layers
    return {k: [ln * tr.k + tr.t for ln in v] for k, v in layers.items()}


@dataclass
class _Shaped:
    """One couche once modified, retouched and placed: its lines by output layer, what it
    names and sets of those layers, and the mask it lays on the couches below it."""

    layers: dict[int, list[Line]]
    place: Transform
    names: dict[int, str]
    pens: dict[int, LayerPen]
    colors: dict[int, str]
    mask: Raster | None  # cover, clip and cut only


@dataclass
class _Below:
    """What the couches drew so far, from the bottom up, and their parts."""

    lines: dict[int, list[Line]] = field(default_factory=dict)
    names: dict[int, str] = field(default_factory=dict)
    pens: dict[int, LayerPen] = field(default_factory=dict)
    colors: dict[int, str] = field(default_factory=dict)
    parts: Parts = field(default_factory=dict)

    def copy(self) -> _Below:
        """Another state to go on from: its lists are its own, the lines shared."""
        lines = {k: list(v) for k, v in self.lines.items()}
        return _Below(lines, dict(self.names), dict(self.pens), dict(self.colors), dict(self.parts))


def _shape(
    couche: Couche, drawn: Drawn, sheet: tuple[float, float], tick: Callable[[], None]
) -> _Shaped:
    width, height = sheet
    rng = np.random.default_rng([couche.seed, zlib.crc32(couche.uid.encode()), 7])
    ctx = ModContext(width, height, rng, drawn.gray)
    mods = [MODIFIERS[m.id] for m in couche.modifiers if m.id in MODIFIERS]
    layers = drawn.layers
    for step in couche.modifiers:
        mod = MODIFIERS.get(step.id)
        if mod is None:
            continue
        values = clamp_values(mod.params, step.params)
        tick()  # a modifier may take a while on a dense couche
        layers = {k: mod.apply(v, values, ctx) for k, v in layers.items()}
    pivot = complex(width / 2, height / 2) if drawn.pivot is None else drawn.pivot
    place = couche.transform(pivot)
    whole = layers  # the retouches take ink off, never surface
    if couche.edits:
        tick()
        layers = apply_edits(layers, couche.edits, couche.pen or 1)
    layers = _moved(layers, place)
    names: dict[int, str] = {}
    pens: dict[int, LayerPen] = {}
    if couche.pen:
        layers = {couche.pen: [ln for lines in layers.values() for ln in lines]}
        names[couche.pen] = couche.name or f"Calque {couche.pen}"
    else:
        # the effect's layers keep their names and pen settings; a forced pen drops them
        for k in layers:
            own = drawn.names.get(k)
            # a file's layers keep their own names, an effect's take the couche's
            first, then = (own, couche.name) if couche.asset else (couche.name, own)
            names[k] = first or then or f"Calque {k}"
            if k in drawn.pens:
                pens[k] = drawn.pens[k]
    colors: dict[int, str] = {}
    for k, color in drawn.colors.items():
        colors.setdefault(couche.pen or k, color)
    mask = None
    if couche.mode != "draw":
        tick()
        if drawn.region is not None and region_kept(mods):
            region = _moved_region(drawn.region, place)
            mask = region_raster(region, width, height, SILHOUETTE_MM)
        else:
            mine = [ln for lines in _moved(whole, place).values() for ln in lines]
            mask = silhouette(mine, width, height, SILHOUETTE_MM, solid=drawn.solid)
        mask = mask.grown(couche.gap)
    return _Shaped(layers, place, names, pens, colors, mask)


def _lay(
    below: _Below, couche: Couche, shaped: _Shaped, key: str, tick: Callable[[], None]
) -> None:
    """One couche on the ones below it: it covers or masks them, then adds its lines."""
    for k, name in shaped.names.items():
        if k not in below.names:
            below.names[k] = name
            if k in shaped.pens:
                below.pens[k] = shaped.pens[k]
    for k, color in shaped.colors.items():
        below.colors.setdefault(k, color)
    below.parts[couche.uid] = Part(shaped.layers, shaped.place, key)
    if shaped.mask is not None and below.lines:
        tick()
        keep_inside = couche.mode == "clip"
        below.lines = {k: clip(v, shaped.mask, keep_inside) for k, v in below.lines.items()}
    if couche.mode in ("draw", "cover"):
        for k, v in shaped.layers.items():
            below.lines.setdefault(k, []).extend(v)


def _digest(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode()).hexdigest()


def compose(
    couches: list[Couche],
    sheet: tuple[float, float],
    draw: Callable[[Couche, int], Drawn],
    tick: Tick,
    parts: Parts | None = None,
    keys: list[str] | None = None,
    cache: Lru | None = None,
) -> Drawing:
    """Run the couches from the bottom up. `draw(couche, index)` runs one effect, whose
    result may be cached: the couche's modifiers, retouches (CMP-10) and place on the sheet
    (CMP-8) apply here. `parts` receives the lines of each couche, before the couches above
    it cover or mask them.

    With `keys` (of everything each couche's drawing comes from) and a `cache`, a couche
    that did not change is not shaped again, and the couches below the lowest one that
    changed are not laid again: their state is taken where it was."""
    shown = [(i, c) for i, c in enumerate(couches) if c.visible]
    order = list(reversed(shown))
    own: list[str] = []
    chain: list[str] = []
    if keys is not None and cache is not None:
        size = repr(list(sheet))
        for index, couche in order:
            own.append(_digest(keys[index], couche.model_dump_json(exclude=CHANCE_ONLY), size))
            chain.append(_digest(chain[-1] if chain else "", own[-1]))
    below = _Below()
    start = 0
    for n in range(len(chain) - 1, -1, -1):  # the highest state already laid
        hit = cache.peek("below-" + chain[n]) if cache is not None else None
        if isinstance(hit, _Below):
            below, start = hit.copy(), n + 1
            break
    for done in range(start, len(order)):
        index, couche = order[done]
        stage = f"Couche {index + 1}"
        tick(stage, done / max(len(order), 1))
        step = partial(tick, stage, None)
        shaped = cache.peek("shape-" + own[done]) if cache is not None and own else None
        if not isinstance(shaped, _Shaped):
            shaped = _shape(couche, draw(couche, index), sheet, step)
            if cache is not None and own:
                cache.put("shape-" + own[done], shaped)
        _lay(below, couche, shaped, own[done] if own else "", step)
        if cache is not None and chain:
            cache.put("below-" + chain[done], below.copy())
    if parts is not None:
        parts.update(below.parts)
    out = []
    for k in sorted(below.lines):
        if below.lines[k]:
            pen = below.pens.get(k, LayerPen())
            name = below.names.get(k, f"Calque {k}")
            color = below.colors.get(k)
            out.append(Layer(k, name, below.lines[k], color, servo=pen.servo, feed=pen.feed))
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

# effects that draw one figure, not the whole sheet: a modifier that keeps one wedge or
# tile of the sheet would often keep nothing of them
_FIGURES = ("shape", "text", "spirograph")
_WHOLE_SHEET_MODS = ("kaleido", "tiles", "mirror", "frame")
# effects that need text of the user's, or are a technique of the image rather than a picture
_NOT_RANDOM = ("ascii", "text_wall", "text_path")
# settings that make a computation longer as they grow: never raised
_COSTLY = (
    "iterations",
    "tries",
    "points",
    "nodes",
    "sources",
    "rings",
    "copies",
    "count",
    "order",
    "branches",
)
# settings a draw keeps at their default: the place a fractal is looked at, which chance
# would move to where there is nothing to see
_KEPT = ("margin", "field", "zoom", "x", "y", "c_re", "c_im")
# settings that make it longer as they shrink (a cell, a step): never lowered
_FINE = ("cell", "step", "spacing", "fill_spacing", "r_min", "min_size", "dot", "every")
_SMALLEST = 0.6
_LARGEST = 2.2


def _random_value(spec: ParamSpec, rng: np.random.Generator) -> ParamValue | None:
    """A value of the setting drawn near its default, or None to keep the default."""
    if spec.type == "text" or spec.name in _KEPT or rng.random() < 0.4:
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
    # drawn within what the bounds leave of the change, so that a setting whose range is
    # narrow next to its default (an angle of 137.5 in [130, 145]) is not piled on its bounds
    if default > 0:
        low, high = max(default * bottom, lo), min(default * top, hi)
        value = math.exp(rng.uniform(math.log(low), math.log(high))) if low < high else default
    else:
        span = (hi - lo) if math.isfinite(hi - lo) else 10.0
        low, high = max(default - 0.25 * span, lo), min(default + 0.25 * span, hi)
        value = rng.uniform(low, high) if low < high else default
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
    """The couche at position k (0 on top) of a composition of `count` drawn at random: an
    effect drawn, never covering nor masking the couches below (the user's choice)."""
    from .effects import EFFECTS

    pool = [e for e in EFFECTS.values() if e.id not in _NOT_RANDOM]
    effect = pool[int(rng.integers(len(pool)))]
    mods = [
        m
        for m in MODIFIERS.values()
        if m.id != FOLLOW and not (effect.id in _FIGURES and m.id in _WHOLE_SHEET_MODS)
    ]
    picked = rng.choice(len(mods), size=int(rng.choice([0, 1, 1, 2])), replace=False)
    modifiers = [_random_step(mods[i].id, mods[i].params, rng) for i in picked]  # drawn first
    return Couche(
        uid=f"h{k + 1}",
        effect=_random_step(effect.id, effect.params, rng),
        pen=int(rng.integers(1, 4)) if count > 1 and rng.random() < 0.6 else 0,
        modifiers=modifiers,
    )


def _couche_name(c: Couche) -> str:
    from .effects import EFFECTS

    effect = EFFECTS[c.effect.id].name if c.effect.id in EFFECTS else c.effect.id
    return effect + "".join(f" + {MODIFIERS[m.id].name}" for m in c.modifiers if m.id in MODIFIERS)


def _new_settings(c: Couche, rng: np.random.Generator) -> Couche:
    """The same effect and modifiers with their settings drawn again and a new seed; a
    setting that is not drawn (a text) or that is locked keeps its value."""
    from .effects import EFFECTS

    def again(step: Step, params: list[ParamSpec] | None) -> Step:
        drawn = _random_step(step.id, params, rng).params if params else {}
        kept = {k: v for k, v in drawn.items() if k not in step.locks}
        return step.model_copy(update={"params": {**step.params, **kept}})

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


def has_locks(couche: Couche) -> bool:
    """Some settings of its effect or modifiers are locked: chance keeps its effect."""
    return bool(couche.effect.locks) or any(m.locks for m in couche.modifiers)


def reroll(couches: list[Couche], seed: int, settings_only: bool) -> list[Couche]:
    """CMP-5: the composition drawn again at random, the couches `kept_by_chance` as they are.
    With `settings_only`, each other couche keeps its effect, mode and modifiers and draws
    their settings again, its locked settings kept; otherwise it is drawn anew in its place,
    unless some of its settings are locked, which keeps its effect (and with no couche
    kept, the whole composition is, its number of couches too)."""
    if not settings_only and not any(kept_by_chance(c) or has_locks(c) for c in couches):
        return random_example(seed).couches
    rng = np.random.default_rng([seed, 4022])
    out = []
    for k, c in enumerate(couches):
        if kept_by_chance(c):
            out.append(c)
        elif settings_only or has_locks(c):
            out.append(_new_settings(c, rng))
        else:
            out.append(_random_couche(k, len(couches), rng).model_copy(update={"uid": c.uid}))
    return out


def random_example(seed: int) -> Example:
    """A composition drawn at random from the effects and modifiers (CMP-5): one to three
    couches, each drawn (never covering nor masking), with up to two modifiers, its settings
    drawn near their defaults. The same seed gives the same composition."""
    rng = np.random.default_rng([seed, 4021])
    count = int(rng.choice([1, 2, 2, 3]))
    couches = [_random_couche(k, count, rng) for k in range(count)]
    names = [_couche_name(c) for c in couches]
    return Example(
        name=f"Hasard n° {seed}",
        description=" · ".join(names),
        couches=couches,
    )
