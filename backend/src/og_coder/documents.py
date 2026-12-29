"""An open document and the steps before cleanup, cached by step (ARC-2).

A document is a sheet of couches (CMP-1): each one draws its image, a computed effect, a
sketch or the lines of a file, whatever the others draw. A Gris tracé couche of an image runs
its techniques on the pixels of that image, in its zone, each technique's lines cached on its
own settings; every couche's drawing is cached too, so a change of one couche, of the
placement or of the cleanup reruns nothing else. A sketch document is a sheet that also has a
Python file of its own, read again at each computation so an edited file applies (GNR-2).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal, NamedTuple

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .assets import Asset, AssetStore
from .cache import Lru
from .cleanup import (
    PLACEMENT_FIELDS,
    CleanupParams,
    CleanupResult,
    Frame,
    Transform,
    placed_by,
    run_cleanup,
)
from .compose import (
    CHANCE_ONLY,
    DRAWING,
    FIELD,
    IMAGE_KEY,
    SELF,
    SKETCH_PREFIX,
    Couche,
    Drawn,
    Parts,
    SheetImage,
    Step,
    compose,
    couche_rng,
    draws_image,
    image_couche,
)
from .effect_kit import Effect
from .effects import EFFECTS, FIELD_STEP, Keep, draw_field
from .generators import GeneratorChoice, ParamSpec, ParamValue, clamp_values
from .image import ImageParams
from .lineops import clip, grid_region
from .model import Drawing, Layer, LayerPen, Line
from .modifiers import FOLLOW
from .picture import Picture
from .picture import make_key as _key
from .progress import INTERRUPTIONS, Tick, interruptible, no_tick, time_limit
from .sketch import (
    LoadedSketch,
    Sheet,
    SketchError,
    code_version,
    load_sketch,
    run_sketch,
    seed_value,
    sketch_error,
    sketch_values,
)
from .techniques import GENERATORS
from .traces import Trace, Zone
from .zones import zone_pixels

CACHE_SIZE = 256  # lines of the techniques, full size and previews: the byte budget bounds them

__all__ = ["GeneratorChoice", "Pen"]  # also used by the projects and the scripts


class Pen(BaseModel):
    """STY-2: the pen of a layer, as the preview draws it: ink colour and tip width, and
    whether the preview shows it (APE-3); the pen of the box it is (STY-1), whose name the
    export gives the layer. Not used by the computation; unset, the preview picks a colour
    and the width of its view."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    box: str | None = Field(None, max_length=24, description="STY-1: the id of a pen of the box")
    name: str | None = Field(None, max_length=40)
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    width: float | None = Field(None, gt=0, le=20, description="tip width, mm")
    hidden: bool = Field(False, description="APE-3: left out of the preview, not the export")


# --- what a file starts as ---------------------------------------------------------------------

IMAGE_START = 90.0  # %, the size of a new image: some white around it on the sheet
EDGE = 10.0  # mm, the margin left around a file larger than the sheet


class Start(BaseModel):
    """CMP-7: the couches a document opens with, or those of a file added to it."""

    images: dict[str, SheetImage] = Field(default_factory=dict)
    composition: list[Couche] = Field(default_factory=list)


def drawing_couche(uid: str, name: str, asset_id: str | None) -> Couche:
    """A couche of the lines of a file (CMP-9), or an empty one to draw on by hand."""
    return Couche(uid=uid, name=name, effect=Step(id=DRAWING), asset=asset_id)


def _centre(f: Frame) -> complex:
    return complex((f[0] + f[2]) / 2, (f[1] + f[3]) / 2)


def start_with(asset: Asset, store: AssetStore, sheet: tuple[float, float]) -> Start:
    """The couche of a file: an image traced by one technique; the lines of an SVG or a
    G-code where the file puts them, brought back inside the sheet when they leave it."""
    name = Path(asset.name).stem[:60]
    if asset.kind == "image":
        couche = image_couche("image", name, 1).model_copy(update={"scale": IMAGE_START})
        return Start(
            images={IMAGE_KEY: SheetImage(asset=asset.id, name=asset.name)}, composition=[couche]
        )
    couche = drawing_couche("drawing", name, asset.id)
    drawing = store.drawing(asset.id)
    if len(drawing.layers) == 1:  # one layer: on the pen of its couche, like an image's
        couche.pen = 1
    b = drawing.bounds()
    if b is not None and (b[0] < 0 or b[1] < 0 or b[2] > sheet[0] or b[3] > sheet[1]):
        room = [max(s - 2 * EDGE, 1.0) for s in sheet]
        k = min(1.0, room[0] / max(b[2] - b[0], 1e-9), room[1] / max(b[3] - b[1], 1e-9))
        shift = complex(sheet[0] / 2, sheet[1] / 2) - _centre(b)
        couche.scale = max(round(k * 100, 2), 0.01)
        couche.dx, couche.dy = round(shift.real, 2), round(-shift.imag, 2)
        couche = Couche.model_validate(couche.model_dump())  # its bounds checked
    return Start(composition=[couche])


# --- the settings of a computation ----------------------------------------------------------------


def _layer_key(layer: Layer) -> str:
    """The key of a layer: its settings and its lines, hashed at once."""
    digest = hashlib.sha1(
        repr((layer.id, layer.name, layer.color, layer.servo, layer.feed)).encode()
    )
    if layer.lines:
        digest.update(np.fromiter(map(len, layer.lines), np.int64, len(layer.lines)).tobytes())
        digest.update(np.concatenate(layer.lines).astype(np.complex128, copy=False).tobytes())
    return digest.hexdigest()


def _colors(couches: list[Couche], images: dict[str, SheetImage], asset: str) -> list[str]:
    """GEN-12: the colours the couches of an image file share out, each pixel going to the
    nearest. Every couche of the file counts, hidden or drawn with settings of its own (a
    copy, a quick preview), so each keeps the same pixels."""
    zones = [
        c.trace if c.effect.id == FIELD else c.zone
        for c in couches
        if c.image in images and images[c.image].asset == asset
    ]
    return list(dict.fromkeys(z.nearest for z in zones if z is not None and z.nearest))


class Shading(NamedTuple):
    """How a Gris tracé couche of an image reads it: inside a margin, mm, its grey's
    contrast and inversion (CMP-6)."""

    margin: float
    contrast: float
    invert: bool


def _shading(couche: Couche) -> Shading:
    p = clamp_values(EFFECTS[FIELD].params, couche.effect.params)
    return Shading(float(p["margin"]), float(p["field_contrast"]), bool(p["field_invert"]))


@dataclass
class PlacedImage:
    """An image as the preview shows it under the lines of a couche."""

    couche: str  # uid
    image: str  # its key in the document's images
    asset: str
    key: str  # of its processed grey
    rect: Frame  # where it lies, mm, before the couche's own place
    transform: Transform  # the couche's


@dataclass
class Source:
    """What the cleanup starts from, in mm before placement."""

    drawing: Drawing
    frame: Frame  # the sheet: what leaves it is cut (PLA-3)
    content: Frame | None = None  # what fitting puts inside the margins; None: the frame
    images: list[PlacedImage] = field(default_factory=list)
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


def _draft_image(
    image: ImageParams, traces: dict[str, Trace]
) -> tuple[ImageParams, dict[str, Trace]] | None:
    """An image at DRAFT_RESOLUTION and the traces of its couches, by uid, their settings in
    pixels scaled with it, so the drawing keeps its density in mm with less detail. The image
    stays larger when a setting would leave its bounds (a radius of one pixel); None when a
    draft is not worth it, or would not look like the full size."""
    k = DRAFT_RESOLUTION / image.resolution
    choices = [g for t in traces.values() for g in t.generators]
    if any(g is not None and not g.draft for g in (GENERATORS.get(c.id) for c in choices)):
        return None
    found = _px_settings(choices)
    for _, spec, value in found:
        power = _PX_SCALE[spec.unit]
        if power > 0 and spec.min and value > 0:
            k = max(k, (spec.min / value) ** (1 / power))
        if power < 0 and spec.max and value > 0:
            k = max(k, value / spec.max)
    if k >= 0.9:
        return None
    scaled: dict[int, dict[str, ParamValue]] = {}
    for choice, spec, value in found:
        v = value * k ** _PX_SCALE[spec.unit]
        params = scaled.setdefault(id(choice), dict(choice.params))
        params[spec.name] = max(1, round(v)) if spec.type == "int" else v
    drafted = {
        uid: t.model_copy(
            update={
                "generators": [
                    g.model_copy(update={"params": scaled.get(id(g), g.params)})
                    for g in t.generators
                ]
            }
        )
        for uid, t in traces.items()
    }
    update = {"resolution": max(200, round(image.resolution * k)), "blur": image.blur * k}
    return image.model_copy(update=update), drafted


DRAFT_KEY = "~aperçu"  # ends the key of an image at the size of a quick preview


def draft_settings(
    images: dict[str, SheetImage], couches: list[Couche]
) -> tuple[dict[str, SheetImage], list[Couche]]:
    """The settings of a quick preview (ARC-7): the couches that trace an image do it on a
    smaller one; the others read the images as they are. The same objects when nothing is
    worth drafting."""
    out = {c.uid: c for c in couches}
    all_images = dict(images)
    for key, image in images.items():
        traces = {
            c.uid: c.trace
            for c in couches
            if c.visible and c.image == key and draws_image(c) and c.trace is not None
        }
        done = _draft_image(image.params, traces) if traces else None
        if done is None:
            continue
        params, drafted = done
        all_images[key + DRAFT_KEY] = image.model_copy(update={"params": params})
        for uid, trace in drafted.items():
            update = {"trace": trace, "image": key + DRAFT_KEY}
            out[uid] = out[uid].model_copy(update=update)
    if len(all_images) == len(images):
        return images, couches
    return all_images, [out[c.uid] for c in couches]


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
class _Shown:
    """An image on the sheet: as large as the sheet lets it be, at its centre."""

    picture: Picture
    params: ImageParams
    gray: np.ndarray
    gray_key: str
    rect: Frame
    mm_per_px: float
    colors: list[str]  # GEN-12: the colours of its couches

    @property
    def key(self) -> list[object]:
        """What the drawing of a couche that reads it depends on."""
        return [self.picture.id, self.gray_key, self.colors]


def _image_rect(gray: np.ndarray, sheet: tuple[float, float]) -> tuple[Frame, float]:
    h, w = gray.shape
    k = min(sheet[0] / w, sheet[1] / h)
    x0, y0 = (sheet[0] - w * k) / 2, (sheet[1] - h * k) / 2
    return (x0, y0, x0 + w * k, y0 + h * k), k


@dataclass
class _Ctx:
    """What the couches of one computation share: the sheet they draw on, in mm, and the
    images on it."""

    sheet: tuple[float, float]
    images: dict[str, _Shown]
    seed: int
    sketch_code: SketchCode
    paper: float  # the size on paper of one mm of the sheet, placement included
    sketch: tuple[str, LoadedSketch] | None = None  # the open sketch and its version
    values: dict[str, ParamValue] = field(default_factory=dict)  # its settings

    def image(self, couche: Couche) -> _Shown | None:
        return self.images.get(couche.image) if couche.image else None

    def on_paper(self, couche: Couche) -> float:
        """The size on paper of one mm of the couche, for the settings in mm (a pen width)."""
        return self.paper * couche.scale / 100

    def new_sheet(self, shown: _Shown | None) -> Sheet:
        if shown is None:
            return Sheet(*self.sheet)
        return Sheet(*self.sheet, shown.gray, shown.rect)


@dataclass
class Document:
    name: str
    kind: Literal["sheet", "sketch"]
    assets: AssetStore
    start: Start = field(default_factory=Start)  # its couches until a request gives its own
    data: bytes = b""  # a sketch's code as last read
    path: Path | None = None  # sketch documents: the file read at each computation (GNR-2)
    # every cache below also shares the memory budget of all documents (cache.py)
    _lines: Lru = field(default_factory=lambda: Lru(CACHE_SIZE))
    # loaded sketches and their drawings, and the drawing of each couche (CMP-1)
    _sketch: Lru = field(default_factory=lambda: Lru(CACHE_SIZE))
    # the last cleanups: another view of the same settings (APE-7) reruns none of them
    _cleaned: Lru = field(default_factory=lambda: Lru(4))
    # the couches composed (modifiers, masks), with each couche's own lines (CMP-8): a change
    # of placement or cleanup recomposes nothing
    _composed: Lru = field(default_factory=lambda: Lru(4))
    # each couche shaped (modifiers, retouches, place, mask) and the state of the couches
    # below each one: a change of one couche shapes it alone and lays only the ones above
    _layered: Lru = field(default_factory=lambda: Lru(CACHE_SIZE))
    views: Lru = field(default_factory=lambda: Lru(CACHE_SIZE))  # what the interface is sent
    _stages: Lru = field(default_factory=lambda: Lru(CACHE_SIZE))  # of each layer's cleanup

    def release(self) -> None:
        """Empty every cache, their bytes given back to the budget: the document is closed."""
        caches = (self._lines, self._sketch, self._cleaned, self._composed, self._layered)
        for cache in (*caches, self.views, self._stages):
            cache.release()

    def cleaned(
        self, src: Source, params: CleanupParams, sheet: tuple[float, float], tick: Tick = no_tick
    ) -> CleanupResult:
        """The cleanup of a source, kept by the source's lines and the settings, so it holds
        whatever the source was computed from (an edited sketch file included)."""
        layers = [_layer_key(layer) for layer in src.drawing.layers]
        # keyed by the placement it gives, not the settings that make it: a setting that
        # leaves the drawing where it is (the margin out of the fit mode) reruns nothing
        tr = placed_by(src.frame, params, sheet, src.content)
        where = [complex(tr.k).real, complex(tr.k).imag, tr.t.real, tr.t.imag]
        rest = params.model_dump(exclude=PLACEMENT_FIELDS)
        key = _key(layers, rest, where, list(sheet), src.frame)
        result = self._cleaned.peek(key)
        if result is None:
            result = run_cleanup(
                src.drawing,
                params,
                sheet,
                src.frame,
                tick,
                content=src.content,
                memo=self._stages,
                keys=layers,
            )
            if not result.skipped:  # OPT-5: a step given up for lack of time is tried again
                self._cleaned.put(key, result)
        assert isinstance(result, CleanupResult)
        return result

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

    # --- the drawing before cleanup ------------------------------------------------------------

    def resolved(
        self, images: dict[str, SheetImage] | None, couches: list[Couche] | None
    ) -> tuple[dict[str, SheetImage], list[Couche] | None]:
        """The images and couches of a request: those the document opened with when it gives
        none; an image without a file is the document's own, if it has one."""
        own = next((i.asset for i in self.start.images.values()), "")
        given = self.start.images if couches is None and not images else (images or {})
        bound = {k: i if i.asset else i.model_copy(update={"asset": own}) for k, i in given.items()}
        if couches is None and self.kind == "sheet":
            couches = self.start.composition
        return {k: i for k, i in bound.items() if i.asset}, couches

    def source(
        self,
        sheet: tuple[float, float],
        tick: Tick = no_tick,
        *,
        images: dict[str, SheetImage] | None = None,
        sketch: dict[str, ParamValue] | None = None,
        composition: list[Couche] | None = None,
        sketch_code: SketchCode = _no_sketches,
        cleanup: CleanupParams | None = None,
    ) -> Source:
        """The drawing before cleanup. `cleanup` gives the placement, which the techniques
        with settings in mm (a pen width) need to know the size of a pixel on paper."""
        images, couches = self.resolved(images, composition)
        page = (0.0, 0.0, *sheet)
        if couches is None:
            return Source(self._sketch_alone(sheet, sketch or {}, tick), page)
        ctx, content = self._context(sheet, images, couches, sketch, sketch_code, cleanup, tick)
        drawing, parts = self._compose(couches, ctx, tick)
        return Source(drawing, page, content, self._placed_images(couches, ctx), parts)

    def merged(
        self,
        uids: set[str],
        sheet: tuple[float, float],
        tick: Tick = no_tick,
        *,
        images: dict[str, SheetImage] | None = None,
        sketch: dict[str, ParamValue] | None = None,
        composition: list[Couche] | None = None,
        sketch_code: SketchCode = _no_sketches,
        cleanup: CleanupParams | None = None,
    ) -> Drawing:
        """CMP-9: the lines these couches draw together, where they are on the sheet, before
        the placement and the cleanup, which still apply to the couche made of them."""
        images, couches = self.resolved(images, composition)
        couches = couches or []
        ctx, _ = self._context(sheet, images, couches, sketch, sketch_code, cleanup, tick)
        chosen = [(i, c) for i, c in enumerate(couches) if c.uid in uids and c.visible]
        plans = [self._plan(c, i, ctx, tick)[1] for i, c in chosen]
        return compose([c for _, c in chosen], sheet, lambda _c, i: plans[i](), tick)

    def _sketch_alone(
        self, sheet: tuple[float, float], values: dict[str, ParamValue], tick: Tick
    ) -> Drawing:
        version, loaded = self.sketch()
        key = _key(version, values, list(sheet))
        drawing = self._sketch.peek(key)
        if drawing is None:
            tick(f"Sketch : {self.name}", None)
            drawing = _limited(lambda: run_sketch(loaded, values, Sheet(*sheet), self.name))
            self._sketch.put(key, drawing)
        assert isinstance(drawing, Drawing)
        return drawing

    def _context(
        self,
        sheet: tuple[float, float],
        images: dict[str, SheetImage],
        couches: list[Couche],
        values: dict[str, ParamValue] | None,
        sketch_code: SketchCode,
        cleanup: CleanupParams | None,
        tick: Tick,
        everyone: list[Couche] | None = None,
    ) -> tuple[_Ctx, Frame | None]:
        """What the couches share, and what they draw on (`Source.content`). `everyone`: the
        whole composition, when `couches` are some of it, for the colours they share."""
        shown: dict[str, _Shown] = {}
        for i, couche in enumerate(couches):
            name = couche.image
            if not couche.visible or name is None or name in shown or name not in images:
                continue
            tick("Pré-traitement de l'image", None)
            image = images[name]
            try:
                picture = self.assets.picture(image.asset)
            except KeyError as exc:
                raise SketchError(
                    f"couche {i + 1} : image introuvable, {image.name or image.asset}"
                ) from exc
            gray_key, gray = picture.gray(image.params, tick)
            rect, mm_per_px = _image_rect(gray, sheet)
            shown[name] = _Shown(
                picture,
                image.params,
                gray,
                gray_key,
                rect,
                mm_per_px,
                _colors(everyone or couches, images, image.asset),
            )
        ctx = _Ctx(
            sheet=sheet,
            images=shown,
            seed=seed_value(values),
            sketch_code=sketch_code,
            paper=1.0,
            sketch=self.sketch() if self.kind == "sketch" else None,
            values=values or {},
        )
        content = None
        if cleanup is not None:
            content = self._content(couches, ctx) if cleanup.fit else None
            ctx.paper = placed_by((0.0, 0.0, *sheet), cleanup, sheet, content).scale
        return ctx, content

    def _content(self, couches: list[Couche], ctx: _Ctx) -> Frame | None:
        """What the couches draw on: the rectangles of the images and of the files when there
        is nothing else, or the whole sheet (None) as soon as a couche can draw anywhere."""
        page = (0.0, 0.0, *ctx.sheet)
        corners: list[complex] = []
        for couche in couches:
            if not couche.visible:
                continue
            shown = ctx.image(couche) if draws_image(couche) else None
            rect: Frame | None = shown.rect if shown else None
            if couche.effect.id == DRAWING and couche.asset:
                rect = self._file(couche).bounds()
            if rect is None or couche.modifiers:
                return None
            pivot = _centre(rect) if couche.effect.id == DRAWING else _centre(page)
            tr = couche.transform(pivot)
            corners += [tr.apply(complex(x, y)) for x in rect[::2] for y in rect[1::2]]
        if not corners:
            return None
        xs, ys = [c.real for c in corners], [c.imag for c in corners]
        inside = (
            max(min(xs), 0.0),
            max(min(ys), 0.0),
            min(max(xs), page[2]),
            min(max(ys), page[3]),
        )
        return inside if inside[2] > inside[0] and inside[3] > inside[1] else None

    @staticmethod
    def _placed_images(couches: list[Couche], ctx: _Ctx) -> list[PlacedImage]:
        out: list[PlacedImage] = []
        for couche in reversed(couches):  # the lowest first, as they are drawn
            shown = ctx.image(couche)
            if not couche.visible or shown is None or couche.image is None:
                continue
            tr = couche.transform(complex(ctx.sheet[0] / 2, ctx.sheet[1] / 2))
            out.append(
                PlacedImage(
                    couche.uid,
                    couche.image.removesuffix(DRAFT_KEY),
                    shown.picture.id,
                    shown.gray_key,
                    shown.rect,
                    tr,
                )
            )
        return out

    def _compose(self, couches: list[Couche], ctx: _Ctx, tick: Tick) -> tuple[Drawing, Parts]:
        """The couches composed, cached on what each one's drawing comes from (its plan's
        key), the couches' settings and the sheet."""
        plans = {i: self._plan(c, i, ctx, tick) for i, c in enumerate(couches) if c.visible}
        key = _key(
            "composed",
            [plans[i][0] for i in sorted(plans)],
            [c.model_dump(exclude=CHANCE_ONLY) for c in couches],
            list(ctx.sheet),
        )
        hit = self._composed.peek(key)
        if hit is None:
            parts: Parts = {}
            keys = [plans[i][0] if i in plans else "" for i in range(len(couches))]
            drawing = compose(
                couches, ctx.sheet, lambda c, i: plans[i][1](), tick, parts, keys, self._layered
            )
            hit = (drawing, parts)
            self._composed.put(key, hit)
        assert isinstance(hit, tuple)
        return hit

    def _file(self, couche: Couche) -> Drawing:
        """The lines of a drawing couche (CMP-9), none for a couche drawn by hand."""
        return self.assets.drawing(couche.asset) if couche.asset else Drawing([])

    def _file_drawn(self, couche: Couche, index: int) -> Drawn:
        try:
            drawing = self._file(couche)
        except KeyError as exc:
            raise SketchError(f"couche {index + 1} : dessin introuvable") from exc
        bounds = drawing.bounds()
        return Drawn(
            layers={la.id: la.lines for la in drawing.layers},
            names={la.id: la.name for la in drawing.layers},
            region=None,
            pens={la.id: LayerPen(la.servo, la.feed) for la in drawing.layers},
            colors={la.id: la.color for la in drawing.layers if la.color},
            pivot=None if bounds is None else _centre(bounds),
        )

    def _plan(
        self, couche: Couche, index: int, ctx: _Ctx, tick: Tick
    ) -> tuple[str, Callable[[], Drawn]]:
        """The plan of a couche's own drawing, with the grey of its image when one of its
        modifiers follows it."""
        key, draw = self._own_plan(couche, index, ctx, tick)
        shown = ctx.image(couche)
        if shown is None or not any(m.id == FOLLOW for m in couche.modifiers):
            return key, draw
        x0, y0, x1, y1 = shown.rect
        read = ctx.new_sheet(shown).gray

        def gray(x: np.ndarray, y: np.ndarray) -> np.ndarray:
            inside = (x >= x0) & (x < x1) & (y >= y0) & (y < y1)
            return np.where(inside, read(x, y), np.nan)

        return _key("followed", key, shown.key), lambda: replace(draw(), gray=gray)

    def _own_plan(
        self, couche: Couche, index: int, ctx: _Ctx, tick: Tick
    ) -> tuple[str, Callable[[], Drawn]]:
        """The key of everything one couche's drawing comes from, and how to draw it
        (cached on that key; an image's techniques cache their own lines)."""
        eff = couche.effect
        shown = ctx.image(couche)
        if eff.id == DRAWING:
            return f"file-{couche.asset}", lambda: self._file_drawn(couche, index)
        if shown is not None and draws_image(couche):
            return self._image_trace_key(couche, ctx, shown), lambda: self._image_trace(
                couche, index, ctx, shown, tick
            )
        extra: object = None
        params: dict[str, ParamValue]
        run: Callable[[], Drawn]
        if eff.id == SELF and ctx.sketch is not None:
            # the open sketch keeps its own settings and the seed of the sketch
            code_key, loaded = ctx.sketch
            params = sketch_values(loaded, ctx.values)
            own = np.random.default_rng(ctx.seed)
            run = lambda: self._draw_sketch(loaded, params, own, ctx.new_sheet(shown), self.name)  # noqa: E731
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
            run = lambda: self._draw_sketch(other, params, rng, ctx.new_sheet(shown), name)  # noqa: E731
        else:
            effect = EFFECTS.get(eff.id)
            if effect is None:
                raise SketchError(f"couche {index + 1} : effet inconnu, {eff.id}")
            code_key = "builtin"
            params = clamp_values(effect.params, eff.params)
            rng = couche_rng(ctx.seed, couche)
            if eff.id == FIELD:
                trace = couche.trace or Trace()
                paper = ctx.on_paper(couche)
                extra = self._trace_key(trace, FIELD_STEP * paper)
                run = lambda: self._draw_trace(effect, params, rng, ctx, trace, shown, paper)  # noqa: E731
            else:
                run = lambda: self._draw_effect(effect, params, rng, ctx.new_sheet(shown))  # noqa: E731
        # CMP-11; a Gris tracé has its zone in its trace
        zoned = shown is not None and eff.id != FIELD and couche.zone and not couche.zone.whole
        zone = couche.zone if zoned else None
        key = _key(
            "couche",
            zone.key() if zone else None,
            eff.id,
            code_key,
            params,
            ctx.seed,
            couche.seed,
            couche.uid,
            list(ctx.sheet),
            shown.key if shown else None,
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
                if zone is not None and shown is not None:
                    tick(f"Couche {index + 1} : zone", None)
                    cached = self._zoned(cached, zone, shown)
                self._sketch.put(key, cached)
            assert isinstance(cached, Drawn)
            return cached

        return key, draw

    @staticmethod
    def _zoned(drawn: Drawn, zone: Zone, shown: _Shown) -> Drawn:
        """CMP-11: the lines of a couche kept to a zone of its image, its surface too."""
        mask = zone_pixels(shown.picture, shown.params, shown.gray, zone, shown.colors)
        inside = grid_region(mask, shown.mm_per_px, (shown.rect[0], shown.rect[1]))
        own = drawn.region
        region = inside if own is None else (lambda z: own(z) & inside(z))
        layers = {k: clip(v, inside) for k, v in drawn.layers.items()}
        return replace(drawn, layers=layers, region=region)

    @staticmethod
    def _trace_key(trace: Trace, mm_per_px: float) -> object:
        """What the lines of a Gris tracé couche depend on, beyond its effect's settings."""
        techniques = [
            [c.id, GENERATORS[c.id].values(c.params, round(mm_per_px, 9))]
            if c.id in GENERATORS
            else c.id
            for c in trace.generators
        ]
        return [trace.key(), techniques]

    def _draw_trace(
        self,
        effect: Effect,
        values: dict[str, ParamValue],
        rng: np.random.Generator,
        ctx: _Ctx,
        trace: Trace,
        shown: _Shown | None,
        paper: float,
    ) -> Drawn:
        """CMP-6: a Gris tracé couche of a computed grey, on a grid of the sheet."""
        sheet = ctx.new_sheet(shown)
        keep = self._keep(shown, trace) if shown else None
        try:
            draw_field(sheet, values, rng, trace, keep, paper)
        except Exception as exc:
            raise SketchError(f"{effect.name} : {type(exc).__name__}: {exc}") from exc
        colors = dict.fromkeys(sheet._layers, trace.color) if trace.color else {}
        return replace(_drawn(sheet), colors=colors)

    @staticmethod
    def _keep(shown: _Shown, trace: Trace) -> Keep | None:
        """The points of the sheet a Gris tracé couche keeps by its image: those of its colour
        (GEN-12) and opaque (ENT-1). Off the image, a colour keeps nothing."""
        color = trace.color
        mask = shown.picture.inside(shown.params)
        if color:
            only = Zone(color=color, tolerance=trace.tolerance)
            mask = zone_pixels(shown.picture, shown.params, shown.gray, only, shown.colors)
        if mask is None:
            return None
        kept, off = mask, not color
        x0, y0, x1, y1 = shown.rect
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
        except (SketchError, *INTERRUPTIONS):
            raise
        except BaseException as exc:  # SystemExit, KeyboardInterrupt too: the sketch's own
            raise sketch_error(exc, name) from exc
        return _drawn(sheet)

    @staticmethod
    def _draw_effect(
        effect: Effect, values: dict[str, ParamValue], rng: np.random.Generator, sheet: Sheet
    ) -> Drawn:
        try:
            effect.draw(sheet, values, rng)
        except Exception as exc:
            raise SketchError(f"{effect.name} : {type(exc).__name__}: {exc}") from exc
        return _drawn(sheet)

    # --- the couches of an image -----------------------------------------------------------------

    def _image_trace_key(self, couche: Couche, ctx: _Ctx, shown: _Shown) -> str:
        """What a Gris tracé couche of an image is drawn from: the keys of its techniques'
        lines (image settings, zone, colours, pixel on paper), and the pixel on the sheet."""
        trace = couche.trace or Trace()
        shading = _shading(couche)
        on_paper = shown.mm_per_px * ctx.on_paper(couche)
        lines = [
            self._lines_key(shown, trace, c, on_paper, shading)[0]
            for c in trace.generators
            if c.id in GENERATORS  # an unknown one fails when drawn
        ]
        return _key("image-trace", shown.key, shown.mm_per_px, list(shown.rect), lines)

    def _image_trace(
        self, couche: Couche, index: int, ctx: _Ctx, shown: _Shown, tick: Tick
    ) -> Drawn:
        """CMP-7: a Gris tracé couche of an image, drawn on its pixels; each technique's lines
        are cached on their own, so placement and cleanup rerun none."""
        trace = couche.trace or Trace()
        shading = _shading(couche)
        gray = shown.picture.shaded(shown.params, shading.contrast, shading.invert)
        on_paper = shown.mm_per_px * ctx.on_paper(couche)
        label = couche.name or f"Couche {index + 1}"
        lines: list[Line] = []
        for choice in trace.generators:
            lines += self._generate(shown, gray, trace, choice, shading, on_paper, label, tick)
        k, x0, y0 = shown.mm_per_px, shown.rect[0], shown.rect[1]
        origin = complex(x0, y0)
        mask: list[np.ndarray] = []

        def region(z: np.ndarray) -> np.ndarray:  # the zone, worked out when a mode asks
            if not mask:
                mask.append(self._mask(shown, gray, trace, shading.margin))
            return grid_region(mask[0], k, (x0, y0))(z)

        names = {1: couche.name} if couche.name else {}
        colors = {1: trace.color} if trace.color else {}
        placed = [ln * k + origin for ln in lines] if origin else [ln * k for ln in lines]
        return Drawn({1: placed}, names, region, colors=colors)

    @staticmethod
    def _mask(shown: _Shown, gray: np.ndarray, trace: Trace, margin: float) -> np.ndarray:
        """The pixels of the image a couche draws: its zone of grey (GEN-4), its colour
        (GEN-12), opaque (ENT-1), inside its margin."""
        mask = zone_pixels(shown.picture, shown.params, gray, trace, shown.colors)
        if margin > 0:
            h, w = mask.shape
            k = shown.mm_per_px
            xs, ys = (np.arange(w) + 0.5) * k, (np.arange(h) + 0.5) * k
            cols = (xs >= margin) & (xs <= w * k - margin)
            rows = (ys >= margin) & (ys <= h * k - margin)
            mask &= rows[:, None] & cols[None, :]
        return mask

    @staticmethod
    def _lines_key(
        shown: _Shown, trace: Trace, choice: GeneratorChoice, mm_per_px: float, shading: Shading
    ) -> tuple[str, dict[str, ParamValue]]:
        """The cache key of a technique's lines, and its values."""
        gen = GENERATORS[choice.id]
        values = gen.values(choice.params, round(mm_per_px, 9))
        extra = {
            "generator": choice.id,
            "zone": trace.key(),
            "margin": shading.margin,
            "shade": [shading.contrast, shading.invert],
        }
        return _key(shown.key, values, extra), values

    def computed(
        self,
        images: dict[str, SheetImage],
        couches: list[Couche],
        sheet: tuple[float, float],
        cleanup: CleanupParams | None = None,
    ) -> bool:
        """Whether every technique of the couches that trace an image already has its lines in
        the cache at full size, so that computing them again costs nothing."""
        tracing = [c for c in couches if c.visible and draws_image(c) and c.image in images]
        for image in {c.image for c in tracing if c.image}:
            try:
                picture = self.assets.picture(images[image].asset)
            except KeyError:
                return False
            if picture.known(images[image].params) is None:
                return False
        ctx, _ = self._context(
            sheet, images, tracing, None, _no_sketches, None, no_tick, everyone=couches
        )
        if cleanup is not None:
            # the fit depends on every couche, not on the ones that trace an image only
            content = self._content(couches, ctx) if cleanup.fit else None
            ctx.paper = placed_by((0.0, 0.0, *sheet), cleanup, sheet, content).scale
        for couche in tracing:
            shown = ctx.image(couche)
            trace = couche.trace or Trace()
            if shown is None:
                return False
            on_paper = shown.mm_per_px * ctx.on_paper(couche)
            for choice in trace.generators:
                if choice.id not in GENERATORS:
                    return False
                key, _ = self._lines_key(shown, trace, choice, on_paper, _shading(couche))
                if self._lines.peek(key) is None:
                    return False
        return True

    def _generate(
        self,
        shown: _Shown,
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
        key, values = self._lines_key(shown, trace, choice, on_paper, shading)
        cached = self._lines.peek(key)
        if cached is None:
            tick(f"{label} : {gen.spec.name}", None)
            mask = self._mask(shown, gray, trace, shading.margin)
            with interruptible():  # a technique has few ticks: a cancel stops it anyway
                cached = gen.run(gray, mask, values)
            self._lines.put(key, cached)
        assert isinstance(cached, list)
        return cached


def _drawn(sheet: Sheet) -> Drawn:
    return Drawn(
        dict(sheet._layers), dict(sheet._names), sheet.region, sheet.solid, dict(sheet._pens)
    )
