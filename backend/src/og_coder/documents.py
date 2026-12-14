"""Imported documents and the steps before cleanup, cached by step (ARC-2).

A vector document (SVG, G-code) is already a drawing. An image document goes
through preprocessing, then a generator; each step is cached on its own
settings, so a change of placement or cleanup reruns neither. A sketch document
runs a Python file, read again at each computation so an edited file applies
(GNR-2), with an optional image (GNR-4).
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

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
from .compose import SELF, SKETCH_PREFIX, Couche, Drawn, compose, couche_rng
from .effects import EFFECTS, Effect
from .generators import ParamSpec, ParamValue, clamp_values, zone_mask
from .image import ImageParams, fill_transparent, frame, opaque, preprocess, to_jpeg, to_png
from .model import Drawing, Layer, Line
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

CACHE_SIZE = 16  # generator results: several layers and techniques at once


class GeneratorChoice(BaseModel):
    id: str = "centerline"
    params: dict[str, ParamValue] = Field(default_factory=dict)


class Pen(BaseModel):
    """STY-2: the pen of a layer, as the preview draws it: ink colour and tip width. Not
    used by the computation; unset, the preview picks a colour and the width of its view."""

    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    width: float | None = Field(None, gt=0, le=20, description="tip width, mm")


class LayerSettings(BaseModel):
    """A layer of an image document: a zone of grey and its techniques (GEN-3, GEN-4)."""

    name: str = "Calque 1"
    darker_than: float = Field(100.0, ge=0, le=100, description="GEN-4: A, %")
    lighter_than: float = Field(0.0, ge=0, le=100, description="GEN-4: B, %")
    color: str | None = Field(
        None,
        pattern=r"^#[0-9a-fA-F]{6}$",
        description="GEN-12: the layer keeps the pixels nearer this colour than the other "
        "layers' colours and the paper",
    )
    generators: list[GeneratorChoice] = Field(default_factory=lambda: [GeneratorChoice()])
    pen: Pen | None = None  # STY-2, follows the layer when it moves
    hidden: bool = Field(False, description="APE-3: left out of the preview, not the export")


@dataclass
class Source:
    """What the cleanup starts from, in mm before placement."""

    drawing: Drawing
    frame: Frame | None  # the area that placement fits and scales: the image, if any
    image_key: str | None = None
    image_rect: Frame | None = None  # where the image lies, if not on the frame (sketches)


DRAFT_RESOLUTION = 600  # px, long side of the image of a quick preview

# how a setting with this unit changes when the image is scaled by k
_PX_SCALE = {"px": 1.0, "px²": 2.0, "/100 px": -1.0}  # the power of k


def _px_settings(layers: list[LayerSettings]) -> list[tuple[GeneratorChoice, ParamSpec, float]]:
    """The settings in pixels of these layers' techniques, with their values."""
    out = []
    for layer in layers:
        for choice in layer.generators:
            gen = GENERATORS.get(choice.id)
            for spec in gen.spec.params if gen else []:
                value = choice.params.get(spec.name, spec.default)
                if spec.unit in _PX_SCALE and type(value) in (int, float):
                    out.append((choice, spec, float(value)))
    return out


def draft_settings(
    image: ImageParams, layers: list[LayerSettings]
) -> tuple[ImageParams, list[LayerSettings]]:
    """The settings of a quick preview: the image at DRAFT_RESOLUTION, and every setting in
    pixels scaled with it, so the drawing keeps its density in mm, with less detail. The
    image stays larger when a setting would leave its bounds (a radius of one pixel)."""
    k = DRAFT_RESOLUTION / image.resolution
    gens = [GENERATORS.get(c.id) for la in layers for c in la.generators]
    if any(g is not None and not g.draft for g in gens):
        return image, layers
    found = _px_settings(layers)
    for _, spec, value in found:
        power = _PX_SCALE[spec.unit]
        if power > 0 and spec.min and value > 0:
            k = max(k, (spec.min / value) ** (1 / power))
        if power < 0 and spec.max and value > 0:
            k = max(k, value / spec.max)
    if k >= 0.9:  # not worth it
        return image, layers
    scaled: dict[int, dict[str, ParamValue]] = {}
    for choice, spec, value in found:
        v = value * k ** _PX_SCALE[spec.unit]
        params = scaled.setdefault(id(choice), dict(choice.params))
        params[spec.name] = max(1, round(v)) if spec.type == "int" else v
    out = [
        layer.model_copy(
            update={
                "generators": [
                    c.model_copy(update={"params": scaled.get(id(c), c.params)})
                    for c in layer.generators
                ]
            }
        )
        for layer in layers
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

    def set_image(self, image: Image.Image | None, file: tuple[str, bytes] | None) -> None:
        """Attach another image to a sketch (GNR-4); what was computed from the old one goes."""
        self.image, self.image_file = image, file
        for name in ("_gray", "_png", "_params", "_lines", "_lab"):
            setattr(self, name, _Lru())
        self._sketch = _Lru(64)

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

    def gray(self, params: ImageParams) -> tuple[str, np.ndarray]:
        assert self.image is not None
        image = self.image if self.transparent is None else self._filled()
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
    ) -> Source:
        version, loaded = self.sketch()
        image_key, gray, rect = None, None, None
        if self.image is not None:
            tick("Pré-traitement de l'image", None)
            image_key, gray = self.gray(image)
            h, w = gray.shape
            k = min(sheet[0] / w, sheet[1] / h)  # the image fills the sheet, centred
            x0, y0 = (sheet[0] - w * k) / 2, (sheet[1] - h * k) / 2
            rect = (x0, y0, x0 + w * k, y0 + h * k)

        def new_sheet() -> Sheet:
            return Sheet(sheet[0], sheet[1], gray, rect)

        if composition is None:
            key = _key(version, values, list(sheet), image_key)
            drawing = self._sketch.peek(key)
            if drawing is None:
                tick(f"Sketch : {self.name}", None)
                drawing = _run(loaded, values, new_sheet(), self.name)
                self._sketch.put(key, drawing)
            assert isinstance(drawing, Drawing)
            return Source(drawing, (0.0, 0.0, *sheet), image_key, rect)

        seed = int(values.get(SEED_PARAM, 1))

        def plan(couche: Couche, index: int) -> tuple[str, Callable[[], Drawn]]:
            """The key of a couche's drawing, and how to draw it."""
            eff = couche.effect
            if eff.id == SELF:
                # the open sketch keeps its own settings and the seed of the sketch
                params: dict[str, ParamValue] = sketch_values(loaded, values)
                own = np.random.default_rng(seed)
                code_key = version
                run = lambda: self._draw_sketch(loaded, params, own, new_sheet(), self.name)  # noqa: E731
            elif eff.id.startswith(SKETCH_PREFIX):
                name = eff.id[len(SKETCH_PREFIX) :]
                try:
                    code = sketch_code(name)
                except KeyError as exc:
                    raise SketchError(f"couche {index + 1} : sketch introuvable, {name}") from exc
                code_key = code_version(code)
                other = self._sketch.fetch(
                    "sketch-" + code_key,
                    lambda: load_with_limit(code.decode("utf-8", "replace"), name),
                )
                assert isinstance(other, LoadedSketch)
                rng = couche_rng(seed, couche)
                params = sketch_values(other, eff.params)
                run = lambda: self._draw_sketch(other, params, rng, new_sheet(), name)  # noqa: E731
            else:
                effect = EFFECTS.get(eff.id)
                if effect is None:
                    raise SketchError(f"couche {index + 1} : effet inconnu, {eff.id}")
                code_key = "builtin"
                params = clamp_values(effect.params, eff.params)
                rng = couche_rng(seed, couche)
                run = lambda: self._draw_effect(effect, params, rng, new_sheet())  # noqa: E731
            key = _key(
                "couche",
                eff.id,
                code_key,
                params,
                seed,
                couche.seed,
                couche.uid,
                list(sheet),
                image_key,
            )
            return key, run

        plans = {i: plan(c, i) for i, c in enumerate(composition) if c.visible}

        def draw(couche: Couche, index: int) -> Drawn:
            key, run = plans[index]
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

        # the couches composed: a change of placement or cleanup reruns neither the effects
        # nor their modifiers and masks
        key = _key(
            "composed",
            [plans[i][0] for i in sorted(plans)],
            [c.model_dump() for c in composition],
            list(sheet),
        )
        drawing = self._sketch.peek(key)
        if drawing is None:
            drawing = compose(composition, sheet, draw, tick)
            self._sketch.put(key, drawing)
        assert isinstance(drawing, Drawing)
        return Source(drawing, (0.0, 0.0, *sheet), image_key, rect)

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

    def _filled(self) -> Image.Image:
        assert self.transparent is not None
        image = self.transparent
        value = self._gray.fetch("filled", lambda: fill_transparent(image))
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
        layers: list[LayerSettings],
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
            return self._sketch_source(image, sketch or {}, sheet, tick, composition, sketch_code)
        tick("Pré-traitement de l'image", None)
        image_key, gray = self.gray(image)
        # pixels to mm: the image fills the sheet before placement
        h, w = gray.shape
        mm_per_px = min(sheet[0] / w, sheet[1] / h)
        image_frame = (0.0, 0.0, w * mm_per_px, h * mm_per_px)
        on_paper = mm_per_px * (placement(image_frame, cleanup, sheet).scale if cleanup else 1.0)
        colors = list(dict.fromkeys(la.color.lower() for la in layers if la.color))
        out = []
        for index, layer in enumerate(layers, start=1):
            lines: list[Line] = []
            for choice in layer.generators:
                lines += self._generate(image, gray, layer, colors, choice, tick, on_paper)
            out.append(Layer(index, layer.name, [ln * mm_per_px for ln in lines], layer.color))
        return Source(Drawing(out), image_frame, image_key)

    @staticmethod
    def _lines_key(
        image: ImageParams,
        layer: LayerSettings,
        colors: list[str],
        choice: GeneratorChoice,
        mm_per_px: float,
    ) -> tuple[str, dict[str, ParamValue]]:
        """The cache key of a technique's lines, and its values."""
        gen = GENERATORS[choice.id]
        values = gen.values(choice.params, round(mm_per_px, 9))
        zone = [layer.darker_than, layer.lighter_than]
        color = layer.color.lower() if layer.color else None
        extra = {"generator": choice.id, "zone": zone, "color": color, "colors": colors}
        return _key(image, values, extra), values

    def computed(
        self,
        image: ImageParams,
        layers: list[LayerSettings],
        sheet: tuple[float, float],
        cleanup: CleanupParams | None = None,
    ) -> bool:
        """Whether every technique of an image document already has its lines in the cache,
        so that computing it again costs nothing."""
        gray = self._gray.peek(_key(image))
        if not isinstance(gray, np.ndarray):
            return False
        h, w = gray.shape
        mm_per_px = min(sheet[0] / w, sheet[1] / h)
        image_frame = (0.0, 0.0, w * mm_per_px, h * mm_per_px)
        on_paper = mm_per_px * (placement(image_frame, cleanup, sheet).scale if cleanup else 1.0)
        colors = list(dict.fromkeys(la.color.lower() for la in layers if la.color))
        for layer in layers:
            for choice in layer.generators:
                if choice.id not in GENERATORS:
                    return False
                key, _ = self._lines_key(image, layer, colors, choice, on_paper)
                if self._lines.peek(key) is None:
                    return False
        return True

    def _generate(
        self,
        image: ImageParams,
        gray: np.ndarray,
        layer: LayerSettings,
        colors: list[str],
        choice: GeneratorChoice,
        tick: Tick,
        mm_per_px: float = 1.0,
    ) -> list[Line]:
        gen = GENERATORS.get(choice.id)
        if gen is None:
            raise KeyError(f"Générateur inconnu : {choice.id}")
        key, values = self._lines_key(image, layer, colors, choice, mm_per_px)
        zone = (layer.darker_than, layer.lighter_than)
        color = layer.color.lower() if layer.color else None
        cached = self._lines.peek(key)
        if cached is None:
            tick(f"{layer.name} : {gen.spec.name}", None)
            mask = (
                zone_mask(gray, *zone) if zone != (100.0, 0.0) else np.ones(gray.shape, dtype=bool)
            )
            if color is not None:
                mask &= self._color_labels(image, colors) == colors.index(color)
            inside = self.inside(image)
            if inside is not None:
                mask &= inside
            cached = gen.run(gray, mask, values)
            self._lines.put(key, cached)
        assert isinstance(cached, list)
        return cached
