"""Imported documents and the steps before cleanup, cached by step (ARC-2).

A vector document (SVG, G-code) is already a drawing. An image document goes through
preprocessing, then its couches (CMP-7): each Gris tracé couche of the image runs its
techniques on the grey image, in its zone, each technique's lines cached on its own
settings, so a change of placement or cleanup reruns none. A sketch document runs a Python
file, read again at each computation so an edited file applies (GNR-2), with an optional
image (GNR-4). Both stack couches of effects (CMP-1).
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, NamedTuple

import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from .cleanup import (
    PLACEMENT_FIELDS,
    CleanupParams,
    CleanupResult,
    Frame,
    placement,
    run_cleanup,
)
from .colors import dominant_colors, nearest_color, to_lab
from .compose import (
    FIELD,
    SELF,
    SKETCH_PREFIX,
    Couche,
    Drawn,
    Parts,
    compose,
    couche_rng,
    draws_image,
    image_couche,
)
from .effects import EFFECTS, FIELD_STEP, Effect, Keep, draw_field
from .generators import GeneratorChoice, ParamSpec, ParamValue, clamp_values
from .image import ImageParams, fill_transparent, frame, opaque, preprocess, to_jpeg, to_png
from .lineops import grid_region
from .model import Drawing, Line
from .progress import Tick, interruptible, no_tick, time_limit
from .sketch import (
    SEED_PARAM,
    LoadedSketch,
    Sheet,
    SketchError,
    code_version,
    load_sketch,
    run_sketch,
    sketch_error,
    sketch_values,
)
from .techniques import GENERATORS
from .traces import Trace

CACHE_SIZE = 16  # generator results: several couches and techniques at once

__all__ = ["GeneratorChoice", "Pen"]  # also used by the projects and the scripts


class Pen(BaseModel):
    """STY-2: the pen of a layer, as the preview draws it: ink colour and tip width, and
    whether the preview shows it (APE-3). Not used by the computation; unset, the preview
    picks a colour and the width of its view."""

    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    width: float | None = Field(None, gt=0, le=20, description="tip width, mm")
    hidden: bool = Field(False, description="APE-3: left out of the preview, not the export")


def image_couches(composition: list[Couche] | None) -> list[Couche]:
    """CMP-7: the couches of an image; without any yet, one Gris tracé couche of its image."""
    if composition is not None:
        return composition
    return [image_couche("image", "Calque 1", 1)]


def _colors(couches: list[Couche]) -> list[str]:
    """GEN-12: the colours of the couches, each keeping the pixels nearest its own."""
    return list(
        dict.fromkeys(
            c.trace.color.lower()
            for c in couches
            if c.effect.id == FIELD and c.trace is not None and c.trace.color
        )
    )


class Shading(NamedTuple):
    """How a Gris tracé couche of the image reads it: inside a margin, mm, its grey's
    contrast and inversion (CMP-6)."""

    margin: float
    contrast: float
    invert: bool


def _shading(couche: Couche) -> Shading:
    p = clamp_values(EFFECTS[FIELD].params, couche.effect.params)
    return Shading(float(p["margin"]), float(p["field_contrast"]), bool(p["field_invert"]))


@dataclass
class Source:
    """What the cleanup starts from, in mm before placement."""

    drawing: Drawing
    frame: Frame | None  # the area that placement fits and scales: the image, if any
    image_key: str | None = None
    image_rect: Frame | None = None  # where the image lies, if not on the frame (sketches)
    couches: Parts = field(default_factory=dict)  # CMP-8: each couche's lines, to drag it


DRAFT_RESOLUTION = 600  # px, long side of the image of a quick preview

# how a setting with this unit changes when the image is scaled by k
_PX_SCALE = {"px": 1.0, "px²": 2.0, "/100 px": -1.0}  # the power of k


def _px_settings(choices: list[GeneratorChoice]) -> list[tuple[GeneratorChoice, ParamSpec, float]]:
    """The settings in pixels of these techniques, with their values."""
    out = []
    for choice in choices:
        gen = GENERATORS.get(choice.id)
        for spec in gen.spec.params if gen else []:
            value = choice.params.get(spec.name, spec.default)
            if spec.unit in _PX_SCALE and type(value) in (int, float):
                out.append((choice, spec, float(value)))
    return out


def draft_settings(image: ImageParams, couches: list[Couche]) -> tuple[ImageParams, list[Couche]]:
    """The settings of a quick preview (ARC-7): the image at DRAFT_RESOLUTION, and every
    setting in pixels of the couches that draw the image scaled with it, so the drawing keeps
    its density in mm, with less detail. The image stays larger when a setting would leave
    its bounds (a radius of one pixel)."""
    k = DRAFT_RESOLUTION / image.resolution
    traced = {id(c) for c in couches if draws_image(c) and c.trace is not None}
    choices = [g for c in couches if id(c) in traced and c.trace for g in c.trace.generators]
    gens = [GENERATORS.get(c.id) for c in choices]
    if any(g is not None and not g.draft for g in gens):
        return image, couches
    found = _px_settings(choices)
    for _, spec, value in found:
        power = _PX_SCALE[spec.unit]
        if power > 0 and spec.min and value > 0:
            k = max(k, (spec.min / value) ** (1 / power))
        if power < 0 and spec.max and value > 0:
            k = max(k, value / spec.max)
    if k >= 0.9:  # not worth it
        return image, couches
    scaled: dict[int, dict[str, ParamValue]] = {}
    for choice, spec, value in found:
        v = value * k ** _PX_SCALE[spec.unit]
        params = scaled.setdefault(id(choice), dict(choice.params))
        params[spec.name] = max(1, round(v)) if spec.type == "int" else v
    out = [
        c.model_copy(
            update={
                "trace": c.trace.model_copy(
                    update={
                        "generators": [
                            g.model_copy(update={"params": scaled.get(id(g), g.params)})
                            for g in c.trace.generators
                        ]
                    }
                )
            }
        )
        if id(c) in traced and c.trace is not None
        else c
        for c in couches
    ]
    resolution = max(200, round(image.resolution * k))
    return image.model_copy(update={"resolution": resolution, "blur": image.blur * k}), out


def _key(*parts: object) -> str:
    raw = json.dumps(
        [p.model_dump() if isinstance(p, BaseModel) else p for p in parts], sort_keys=True
    )
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


class _Lru(OrderedDict[str, object]):
    """A small cache shared by the requests of one document, which run in threads:
    the main computation and the variants (APE-8) of the same document at once."""

    def __init__(self, size: int = CACHE_SIZE) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._size = size

    def put(self, key: str, value: object) -> None:
        with self._lock:
            self[key] = value
            self.move_to_end(key)
            while len(self) > self._size:
                self.popitem(last=False)

    def peek(self, key: str) -> object | None:
        with self._lock:
            value = self.get(key)
            if value is not None:
                self.move_to_end(key)
            return value

    def fetch(self, key: str, make: Callable[[], object]) -> object:
        """The cached value, or `make()` stored; computed outside the lock."""
        value = self.peek(key)
        if value is None:
            value = make()
            self.put(key, value)
        return value


# the user's code may loop forever: loading a sketch and drawing it have a time limit, and
# cancelling the computation stops the drawing at once
LOAD_SECONDS = 10.0
DRAW_SECONDS = 120.0


def load_with_limit(code: str, name: str) -> LoadedSketch:
    try:
        with time_limit(LOAD_SECONDS):
            return load_sketch(code, name)
    except TimeoutError:
        raise SketchError(
            f"le chargement dépasse {LOAD_SECONDS:.0f} s : une boucle sans fin hors de draw ?"
        ) from None


def _run(sketch: LoadedSketch, values: dict[str, ParamValue], sheet: Sheet, name: str) -> Drawing:
    return _limited(lambda: run_sketch(sketch, values, sheet, name))


def _limited[T](job: Callable[[], T]) -> T:
    try:
        with time_limit(DRAW_SECONDS), interruptible():
            return job()
    except TimeoutError:
        raise SketchError(
            f"le dessin dépasse {DRAW_SECONDS:.0f} s : une boucle sans fin, ou trop de calcul ?"
        ) from None


SketchCode = Callable[[str], bytes]  # file name of a sketch of the folder -> its code


def _no_sketches(name: str) -> bytes:
    raise KeyError(name)


def _seed(values: dict[str, ParamValue] | None) -> int:
    return int((values or {}).get(SEED_PARAM, 1))


@dataclass
class _Ctx:
    """What the couches of one computation share: the sheet they draw on, in mm, and the
    image on it."""

    sheet: tuple[float, float]
    image: ImageParams
    gray: np.ndarray | None  # the grey image
    rect: Frame | None  # where it lies on the sheet
    image_key: str | None
    seed: int  # the seed of the sketch, or of the image (1)
    sketch_code: SketchCode
    colors: list[str]  # GEN-12: the colours of the couches
    paper: float  # the size on paper of one mm of the sheet, placement included
    mm_per_px: float = 1.0  # an image's pixel on the sheet
    sketch: tuple[str, LoadedSketch] | None = None  # the open sketch and its version
    values: dict[str, ParamValue] = field(default_factory=dict)  # its settings

    def new_sheet(self) -> Sheet:
        return Sheet(self.sheet[0], self.sheet[1], self.gray, self.rect)


@dataclass
class Document:
    name: str
    kind: Literal["svg", "gcode", "image", "sketch"]
    data: bytes  # the imported file, copied into a project when saved
    drawing: Drawing | None = None  # vector documents
    image: Image.Image | None = None  # image documents, RGB; the image given to a sketch
    # ENT-1: an image document with transparency, RGBA; its transparent pixels are out of
    # the drawing (`image` keeps them white for the colours)
    transparent: Image.Image | None = None
    path: Path | None = None  # sketch documents: the file read at each computation (GNR-2)
    # a sketch's attached image as given, (file name, bytes): its project keeps a copy
    image_file: tuple[str, bytes] | None = None
    _gray: _Lru = field(default_factory=_Lru)
    _png: _Lru = field(default_factory=_Lru)
    _params: _Lru = field(default_factory=_Lru)  # image settings by key, for the original view
    _lines: _Lru = field(default_factory=_Lru)
    _lab: _Lru = field(default_factory=_Lru)  # framed colour image and colour labels
    # loaded sketches and their drawings, and the drawing of each couche (CMP-1)
    _sketch: _Lru = field(default_factory=lambda: _Lru(64))
    # the last cleanups: another view of the same settings (APE-7) reruns none of them
    _cleaned: _Lru = field(default_factory=lambda: _Lru(4))
    # the couches composed (modifiers, masks), with each couche's own lines (CMP-8): a change
    # of placement or cleanup recomposes nothing
    _composed: _Lru = field(default_factory=lambda: _Lru(4))

    def set_image(self, image: Image.Image | None, file: tuple[str, bytes] | None) -> None:
        """Attach another image to a sketch (GNR-4); what was computed from the old one goes."""
        self.image, self.image_file = image, file
        for name in ("_gray", "_png", "_params", "_lines", "_lab"):
            setattr(self, name, _Lru())
        self._sketch = _Lru(64)
        self._composed = _Lru(4)

    def cleaned(
        self, src: Source, params: CleanupParams, sheet: tuple[float, float], tick: Tick = no_tick
    ) -> CleanupResult:
        """The cleanup of a source, kept by the source's lines and the settings, so it holds
        whatever the source was computed from (an edited sketch file included)."""
        digest = hashlib.sha1()
        for layer in src.drawing.layers:
            meta = (layer.id, layer.name, layer.color, layer.servo, layer.feed)
            digest.update(repr(meta).encode())
            for line in layer.lines:
                digest.update(np.ascontiguousarray(line).tobytes())
                digest.update(b"|")
        # keyed by the placement it gives, not the settings that make it: a setting that
        # leaves the drawing where it is (the margin out of the fit mode) reruns nothing
        frame = src.frame or src.drawing.bounds()
        tr = placement(frame, params, sheet) if frame is not None else None
        where = (
            None if tr is None else [complex(tr.k).real, complex(tr.k).imag, tr.t.real, tr.t.imag]
        )
        rest = params.model_dump(exclude=PLACEMENT_FIELDS)
        key = _key(digest.hexdigest(), rest, where, list(sheet), src.frame)
        result = self._cleaned.fetch(
            key, lambda: run_cleanup(src.drawing, params, sheet, src.frame, tick)
        )
        assert isinstance(result, CleanupResult)
        return result

    def gray(self, params: ImageParams, tick: Tick = no_tick) -> tuple[str, np.ndarray]:
        assert self.image is not None
        image = self.image if self.transparent is None else self._filled(tick)
        key = _key(params)
        self._params.put(key, params)
        value = self._gray.fetch(key, lambda: preprocess(image, params))
        assert isinstance(value, np.ndarray)
        return key, value

    def original(self, key: str) -> bytes | None:
        """The image as imported, framed like the processed image `key` (PRE-6)."""
        params, image = self._params.peek(key), self.image
        if image is None or not isinstance(params, ImageParams):
            return None
        value = self._png.fetch("original-" + key, lambda: to_jpeg(frame(image, params)))
        return value if isinstance(value, bytes) else None

    def code(self) -> bytes:
        """A sketch's code as it is on disk now; the last read if the file is gone."""
        if self.path is not None and self.path.is_file():
            self.data = self.path.read_bytes()
        return self.data

    def sketch(self) -> tuple[str, LoadedSketch]:
        """The sketch loaded from its current code, and its version; raises SketchError."""
        code = self.code()
        version = code_version(code)
        loaded = self._sketch.fetch(
            "sketch-" + version, lambda: load_with_limit(code.decode("utf-8", "replace"), self.name)
        )
        assert isinstance(loaded, LoadedSketch)
        return version, loaded

    def _sketch_source(
        self,
        image: ImageParams,
        values: dict[str, ParamValue],
        sheet: tuple[float, float],
        tick: Tick,
        composition: list[Couche] | None = None,
        sketch_code: SketchCode = _no_sketches,
        cleanup: CleanupParams | None = None,
    ) -> Source:
        version, loaded = self.sketch()
        image_key, gray, rect = None, None, None
        if self.image is not None:
            tick("Pré-traitement de l'image", None)
            image_key, gray = self.gray(image, tick)
            h, w = gray.shape
            k = min(sheet[0] / w, sheet[1] / h)  # the image fills the sheet, centred
            x0, y0 = (sheet[0] - w * k) / 2, (sheet[1] - h * k) / 2
            rect = (x0, y0, x0 + w * k, y0 + h * k)
        page = (0.0, 0.0, *sheet)

        if composition is None:
            key = _key(version, values, list(sheet), image_key)
            drawing = self._sketch.peek(key)
            if drawing is None:
                tick(f"Sketch : {self.name}", None)
                drawing = _run(loaded, values, Sheet(sheet[0], sheet[1], gray, rect), self.name)
                self._sketch.put(key, drawing)
            assert isinstance(drawing, Drawing)
            return Source(drawing, page, image_key, rect)

        ctx = _Ctx(
            sheet=sheet,
            image=image,
            gray=gray,
            rect=rect,
            image_key=image_key,
            seed=_seed(values),
            sketch_code=sketch_code,
            colors=_colors(composition),
            paper=placement(page, cleanup, sheet).scale if cleanup else 1.0,
            sketch=(version, loaded),
            values=values,
        )
        drawing, parts = self._compose(composition, sheet, ctx, tick)
        return Source(drawing, page, image_key, rect, parts)

    def _compose(
        self, couches: list[Couche], size: tuple[float, float], ctx: _Ctx, tick: Tick
    ) -> tuple[Drawing, Parts]:
        """The couches composed, cached on what each one's drawing comes from (its plan's
        key), the couches' settings and the sheet."""
        plans = {i: self._plan(c, i, ctx, tick) for i, c in enumerate(couches) if c.visible}
        key = _key(
            "composed",
            [plans[i][0] for i in sorted(plans)],
            [c.model_dump() for c in couches],
            list(size),
        )
        hit = self._composed.peek(key)
        if hit is None:
            parts: Parts = {}
            drawing = compose(couches, size, lambda c, i: plans[i][1](), tick, parts)
            hit = (drawing, parts)
            self._composed.put(key, hit)
        assert isinstance(hit, tuple)
        return hit

    def _plan(
        self, couche: Couche, index: int, ctx: _Ctx, tick: Tick
    ) -> tuple[str, Callable[[], Drawn]]:
        """The key of everything one couche's drawing comes from, and how to draw it
        (cached on that key; an image's techniques cache their own lines)."""
        eff = couche.effect
        if self.kind == "image" and draws_image(couche):
            return self._image_trace_key(couche, ctx), lambda: self._image_trace(
                couche, index, ctx, tick
            )
        extra: object = None
        params: dict[str, ParamValue]
        run: Callable[[], Drawn]
        if eff.id == SELF and ctx.sketch is not None:
            # the open sketch keeps its own settings and the seed of the sketch
            code_key, loaded = ctx.sketch
            params = sketch_values(loaded, ctx.values)
            own = np.random.default_rng(ctx.seed)
            run = lambda: self._draw_sketch(loaded, params, own, ctx.new_sheet(), self.name)  # noqa: E731
        elif eff.id.startswith(SKETCH_PREFIX):
            name = eff.id[len(SKETCH_PREFIX) :]
            try:
                code = ctx.sketch_code(name)
            except KeyError as exc:
                raise SketchError(f"couche {index + 1} : sketch introuvable, {name}") from exc
            code_key = code_version(code)
            other = self._sketch.fetch(
                "sketch-" + code_key,
                lambda: load_with_limit(code.decode("utf-8", "replace"), name),
            )
            assert isinstance(other, LoadedSketch)
            rng = couche_rng(ctx.seed, couche)
            params = sketch_values(other, eff.params)
            run = lambda: self._draw_sketch(other, params, rng, ctx.new_sheet(), name)  # noqa: E731
        else:
            effect = EFFECTS.get(eff.id)
            if effect is None:
                raise SketchError(f"couche {index + 1} : effet inconnu, {eff.id}")
            code_key = "builtin"
            params = clamp_values(effect.params, eff.params)
            rng = couche_rng(ctx.seed, couche)
            if eff.id == FIELD:
                trace = couche.trace or Trace()
                keep = self._keep(ctx, trace.color)
                extra = self._trace_key(trace, ctx, FIELD_STEP * ctx.paper)
                run = lambda: self._draw_trace(effect, params, rng, ctx, trace, keep)  # noqa: E731
            else:
                run = lambda: self._draw_effect(effect, params, rng, ctx.new_sheet())  # noqa: E731
        key = _key(
            "couche",
            eff.id,
            code_key,
            params,
            ctx.seed,
            couche.seed,
            couche.uid,
            list(ctx.sheet),
            ctx.image_key,
            extra,
        )

        def draw() -> Drawn:
            cached = self._sketch.peek(key)
            if cached is None:
                tick(f"Couche {index + 1}", None)
                try:
                    cached = _limited(run)
                except SketchError as exc:
                    raise SketchError(f"couche {index + 1} : {exc}") from exc
                self._sketch.put(key, cached)
            assert isinstance(cached, Drawn)
            return cached

        return key, draw

    @staticmethod
    def _trace_key(trace: Trace, ctx: _Ctx, mm_per_px: float) -> object:
        """What the lines of a Gris tracé couche depend on, beyond its effect's settings."""
        techniques = [
            [c.id, GENERATORS[c.id].values(c.params, round(mm_per_px, 9))]
            if c.id in GENERATORS
            else c.id
            for c in trace.generators
        ]
        color = trace.color.lower() if trace.color else None
        return [trace.darker_than, trace.lighter_than, color, ctx.colors, techniques]

    def _draw_trace(
        self,
        effect: Effect,
        values: dict[str, ParamValue],
        rng: np.random.Generator,
        ctx: _Ctx,
        trace: Trace,
        keep: Keep | None,
    ) -> Drawn:
        """CMP-6: a Gris tracé couche on a grid of the sheet (a computed grey, or the image of
        a sketch)."""
        sheet = ctx.new_sheet()
        try:
            draw_field(sheet, values, rng, trace, keep, ctx.paper)
        except Exception as exc:
            raise SketchError(f"{effect.name} : {type(exc).__name__}: {exc}") from exc
        return Drawn(
            dict(sheet._layers),
            dict(sheet._names),
            sheet.region,
            sheet.solid,
            dict(sheet._pens),
            trace.color,
        )

    def _keep(self, ctx: _Ctx, color: str | None) -> Keep | None:
        """The points of the sheet a Gris tracé couche keeps by the image: those nearest its
        colour (GEN-12) and opaque (ENT-1). Off the image, a colour keeps nothing."""
        if self.image is None or ctx.rect is None:
            return None
        mask = self.inside(ctx.image)
        if color:
            labels = self._color_labels(ctx.image, ctx.colors)
            mine = labels == ctx.colors.index(color.lower())
            mask = mine if mask is None else mine & mask
        if mask is None:
            return None
        kept, off = mask, not color
        x0, y0, x1, y1 = ctx.rect
        h, w = kept.shape

        def keep(xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
            col = np.floor((xs - x0) / (x1 - x0) * w).astype(np.int64)
            row = np.floor((ys - y0) / (y1 - y0) * h).astype(np.int64)
            on = (col >= 0) & (col < w) & (row >= 0) & (row < h)
            out = np.full(np.shape(xs), off, dtype=bool)
            out[on] = kept[row[on], col[on]]
            return out

        return keep

    @staticmethod
    def _draw_sketch(
        loaded: LoadedSketch,
        values: dict[str, ParamValue],
        rng: np.random.Generator,
        sheet: Sheet,
        name: str,
    ) -> Drawn:
        try:
            loaded.draw(sheet, values, rng)
        except SketchError:
            raise
        except Exception as exc:
            raise sketch_error(exc, name) from exc
        return Drawn(
            dict(sheet._layers), dict(sheet._names), sheet.region, sheet.solid, dict(sheet._pens)
        )

    @staticmethod
    def _draw_effect(
        effect: Effect, values: dict[str, ParamValue], rng: np.random.Generator, sheet: Sheet
    ) -> Drawn:
        try:
            effect.draw(sheet, values, rng)
        except Exception as exc:
            raise SketchError(f"{effect.name} : {type(exc).__name__}: {exc}") from exc
        return Drawn(
            dict(sheet._layers), dict(sheet._names), sheet.region, sheet.solid, dict(sheet._pens)
        )

    def lab(self, params: ImageParams) -> np.ndarray:
        """The framed image in CIELAB, at the working resolution (GEN-12)."""
        assert self.image is not None
        image = self.image
        value = self._lab.fetch(
            "lab-" + _key(params), lambda: to_lab(np.asarray(frame(image, params)))
        )
        assert isinstance(value, np.ndarray)
        return value

    def palette(self, params: ImageParams, count: int) -> list[str]:
        """GEN-12: the dominant colours of the framed image, paper excluded."""
        return dominant_colors(self.lab(params), count)

    def _color_labels(self, params: ImageParams, colors: list[str]) -> np.ndarray:
        value = self._lab.fetch(
            "labels-" + _key(params, colors), lambda: nearest_color(self.lab(params), colors)
        )
        assert isinstance(value, np.ndarray)
        return value

    def _filled(self, tick: Tick = no_tick) -> Image.Image:
        assert self.transparent is not None
        image = self.transparent
        value = self._gray.fetch("filled", lambda: fill_transparent(image, tick))
        assert isinstance(value, Image.Image)
        return value

    def inside(self, params: ImageParams) -> np.ndarray | None:
        """ENT-1: the pixels in the drawing, or None when the image is opaque."""
        image = self.transparent
        if image is None:
            return None
        value = self._gray.fetch("inside-" + _key(params), lambda: opaque(image, params))
        assert isinstance(value, np.ndarray)
        return value

    def png(self, key: str) -> bytes | None:
        cached = self._png.peek(key)
        if isinstance(cached, bytes):
            return cached
        gray = self._gray.peek(key)
        if not isinstance(gray, np.ndarray):
            return None
        params = self._params.peek(key)
        inside = self.inside(params) if isinstance(params, ImageParams) else None
        value = self._png.fetch(key, lambda: to_png(gray, inside))
        return value if isinstance(value, bytes) else None

    def source(
        self,
        image: ImageParams,
        sheet: tuple[float, float],
        tick: Tick = no_tick,
        sketch: dict[str, ParamValue] | None = None,
        composition: list[Couche] | None = None,
        sketch_code: SketchCode = _no_sketches,
        cleanup: CleanupParams | None = None,
    ) -> Source:
        """The drawing before cleanup. `cleanup` gives the placement, which the techniques
        with settings in mm (a pen width) need to know the size of a pixel on paper."""
        if self.drawing is not None:
            return Source(self.drawing, None)
        if self.kind == "sketch":
            return self._sketch_source(
                image, sketch or {}, sheet, tick, composition, sketch_code, cleanup
            )
        tick("Pré-traitement de l'image", None)
        image_key, gray = self.gray(image, tick)
        # pixels to mm: the image fills the sheet before placement, and its couches draw on it
        h, w = gray.shape
        mm_per_px = min(sheet[0] / w, sheet[1] / h)
        size = (w * mm_per_px, h * mm_per_px)
        image_frame = (0.0, 0.0, *size)
        couches = image_couches(composition)
        ctx = _Ctx(
            sheet=size,
            image=image,
            gray=gray,
            rect=image_frame,
            image_key=image_key,
            seed=_seed(sketch),
            sketch_code=sketch_code,
            colors=_colors(couches),
            paper=placement(image_frame, cleanup, sheet).scale if cleanup else 1.0,
            mm_per_px=mm_per_px,
        )
        drawing, parts = self._compose(couches, size, ctx, tick)
        return Source(drawing, image_frame, image_key, None, parts)

    def _image_trace_key(self, couche: Couche, ctx: _Ctx) -> str:
        """What a Gris tracé couche of the image is drawn from: the keys of its techniques'
        lines (image settings, zone, colours, pixel on paper), and the pixel on the sheet."""
        trace = couche.trace or Trace()
        shading = _shading(couche)
        on_paper = ctx.mm_per_px * ctx.paper
        lines = [
            self._lines_key(ctx.image, trace, ctx.colors, c, on_paper, shading)[0]
            for c in trace.generators
            if c.id in GENERATORS  # an unknown one fails when drawn
        ]
        return _key("image-trace", ctx.image_key, ctx.image, ctx.mm_per_px, ctx.colors, lines)

    def _image_trace(self, couche: Couche, index: int, ctx: _Ctx, tick: Tick) -> Drawn:
        """CMP-7: a Gris tracé couche of the image of an image document, drawn on its pixels;
        each technique's lines are cached on their own, so placement and cleanup rerun none."""
        trace = couche.trace or Trace()
        shading = _shading(couche)
        gray = self._shaded(ctx, shading)
        on_paper = ctx.mm_per_px * ctx.paper
        label = couche.name or f"Couche {index + 1}"
        lines: list[Line] = []
        for choice in trace.generators:
            lines += self._generate(ctx, gray, trace, choice, shading, on_paper, label, tick)
        k = ctx.mm_per_px
        mask: list[np.ndarray] = []

        def region(z: np.ndarray) -> np.ndarray:  # the zone, worked out when a mode asks
            if not mask:
                mask.append(self._mask(ctx, gray, trace, shading.margin))
            return grid_region(mask[0], k)(z)

        names = {1: couche.name} if couche.name else {}
        return Drawn({1: [ln * k for ln in lines]}, names, region, color=trace.color)

    def _shaded(self, ctx: _Ctx, shading: Shading) -> np.ndarray:
        """The grey image with a couche's contrast and inversion; as it is without them."""
        assert ctx.gray is not None
        gray = ctx.gray
        if shading.contrast == 1.0 and not shading.invert:
            return gray

        def make() -> np.ndarray:
            g = np.clip(0.5 + (gray - 0.5) * shading.contrast, 0.0, 1.0)
            return np.asarray(1.0 - g if shading.invert else g, dtype=np.float32)

        key = f"shaded-{ctx.image_key}-{shading.contrast}-{shading.invert}"
        value = self._gray.fetch(key, make)
        assert isinstance(value, np.ndarray)
        return value

    def _mask(self, ctx: _Ctx, gray: np.ndarray, trace: Trace, margin: float) -> np.ndarray:
        """The pixels of the image a couche draws: its zone of grey (GEN-4), its colour
        (GEN-12), opaque (ENT-1), inside its margin."""
        mask = trace.zone(gray)
        if trace.color:
            labels = self._color_labels(ctx.image, ctx.colors)
            mask &= labels == ctx.colors.index(trace.color.lower())
        inside = self.inside(ctx.image)
        if inside is not None:
            mask &= inside
        if margin > 0:
            h, w = mask.shape
            k = ctx.mm_per_px
            xs, ys = (np.arange(w) + 0.5) * k, (np.arange(h) + 0.5) * k
            cols = (xs >= margin) & (xs <= w * k - margin)
            rows = (ys >= margin) & (ys <= h * k - margin)
            mask &= rows[:, None] & cols[None, :]
        return mask

    @staticmethod
    def _lines_key(
        image: ImageParams,
        trace: Trace,
        colors: list[str],
        choice: GeneratorChoice,
        mm_per_px: float,
        shading: Shading,
    ) -> tuple[str, dict[str, ParamValue]]:
        """The cache key of a technique's lines, and its values."""
        gen = GENERATORS[choice.id]
        values = gen.values(choice.params, round(mm_per_px, 9))
        zone = [trace.darker_than, trace.lighter_than]
        color = trace.color.lower() if trace.color else None
        extra = {
            "generator": choice.id,
            "zone": zone,
            "color": color,
            "colors": colors,
            "margin": shading.margin,
            "shade": [shading.contrast, shading.invert],
        }
        return _key(image, values, extra), values

    def computed(
        self,
        image: ImageParams,
        composition: list[Couche] | None,
        sheet: tuple[float, float],
        cleanup: CleanupParams | None = None,
    ) -> bool:
        """Whether every technique of the couches that draw an image document's image already
        has its lines in the cache, so that computing it again costs nothing."""
        gray = self._gray.peek(_key(image))
        if not isinstance(gray, np.ndarray):
            return False
        h, w = gray.shape
        mm_per_px = min(sheet[0] / w, sheet[1] / h)
        image_frame = (0.0, 0.0, w * mm_per_px, h * mm_per_px)
        on_paper = mm_per_px * (placement(image_frame, cleanup, sheet).scale if cleanup else 1.0)
        couches = image_couches(composition)
        colors = _colors(couches)
        for couche in couches:
            if not (couche.visible and draws_image(couche)):
                continue
            trace = couche.trace or Trace()
            for choice in trace.generators:
                if choice.id not in GENERATORS:
                    return False
                key, _ = self._lines_key(image, trace, colors, choice, on_paper, _shading(couche))
                if self._lines.peek(key) is None:
                    return False
        return True

    def _generate(
        self,
        ctx: _Ctx,
        gray: np.ndarray,
        trace: Trace,
        choice: GeneratorChoice,
        shading: Shading,
        on_paper: float,
        label: str,
        tick: Tick,
    ) -> list[Line]:
        gen = GENERATORS.get(choice.id)
        if gen is None:
            raise KeyError(f"Générateur inconnu : {choice.id}")
        key, values = self._lines_key(ctx.image, trace, ctx.colors, choice, on_paper, shading)
        cached = self._lines.peek(key)
        if cached is None:
            tick(f"{label} : {gen.spec.name}", None)
            mask = self._mask(ctx, gray, trace, shading.margin)
            with interruptible():  # a technique has few ticks: a cancel stops it anyway
                cached = gen.run(gray, mask, values)
            self._lines.put(key, cached)
        assert isinstance(cached, list)
        return cached
