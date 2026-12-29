"""HTTP API (ARC-1). Documents live in memory: one user, one local session."""

from __future__ import annotations

import base64
import contextlib
import gc
import hashlib
import io
import re
import threading
import urllib.parse
import uuid
import zipfile
from collections import OrderedDict
from collections.abc import Callable, Iterator
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, Literal

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .assets import Asset, AssetStore, UnknownFormat
from .cache import Lru, give_back
from .calibration import PressureTest, pressure_test_gcode
from .cleanup import CleanupResult, Step, Transform, placement_info, simplify_many
from .colors import lab_hex
from .compose import (
    MAX_PEN,
    SKETCH_PREFIX,
    Couche,
    Example,
    Part,
    Parts,
    random_example,
    reroll,
)
from .documents import (
    Document,
    Pen,
    Source,
    Start,
    draft_settings,
    drawing_couche,
    load_with_limit,
    start_with,
)
from .effect_kit import EffectSpec
from .effects import effect_specs
from .folders import SLUG_LIMIT
from .gcode import GcodeIssue, validate_gcode, write_gcode
from .generators import GeneratorSpec, ParamSpec
from .glyphs import fold
from .image import ImageParams, frame, to_jpeg
from .legacy import upgrade
from .lift_target import LiftTargetResult, suggest
from .model import Drawing, Layer, Line, line_lengths
from .modifiers import modifier_specs
from .notebook import Notebook, NotebookEntry
from .pens import BoxPen, PenBox
from .picture import Picture
from .profiles import MachineProfile, Paper, ProfileStore, on_paper
from .progress import STOPPED, Jobs, Progress, Tick, TooMuchMemory, no_tick
from .projects import VERSION, Files, Preset, PresetStore, ProjectInfo, ProjectStore, Settings
from .sketch import (
    SHADER_TEMPLATE,
    TEMPLATE,
    SketchError,
    SketchFile,
    SketchStore,
    code_version,
)
from .stats import SMALL_LINE_MM, LayerStats, Stats, compute_stats
from .svg_export import write_svg
from .techniques import GENERATORS
from .thumbs import SketchThumbs
from .traces import Zone
from .zones import zone_pixels

FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"
MAX_ISSUES = 50
# open documents kept in memory, the least recently used freed past it: the interface opens
# the project of a document the server no longer knows again (App.tsx, recover)
MAX_DOCUMENTS = 4


VARIANT_TOLERANCE = 0.2  # mm, thumbnail lines
GHOST_POINTS = 20_000  # about, per couche dragged in the preview


class ImportResult(BaseModel):
    doc_id: str
    name: str
    kind: Literal["sheet", "sketch"]
    start: Start = Field(default_factory=Start)  # the couches it opens with


class ProcessRequest(Settings):
    doc_id: str
    step: str | None = None  # APE-7: show this step instead of the result
    # a second computation of the same document at once (the snapshot of APE-5) runs as its
    # own job, so the two do not cancel each other
    job: str = ""
    # a quick preview: the images are traced at a smaller size (draft_settings)
    draft: bool = False
    # the lines the cleanup removed and joined, which only their overlay shows: the larger
    # part of the answer of a dense drawing
    show_removed: bool = True


class MergeRequest(ProcessRequest):
    uids: list[str] = Field(min_length=1)  # the couches to merge
    name: str = "Fusion"


class RerollRequest(BaseModel):
    seed: int = Field(0, ge=0, le=2**31 - 1)
    couches: list[Couche]
    settings_only: bool = False


class LayerGeometry(BaseModel):
    id: int
    name: str
    color: str | None = None  # GEN-12
    servo: int | None = None  # S of the pen down; None: the profile's
    feed: float | None = None  # drawing speed, mm/min; None: the profile's
    lines: list[list[float]]  # flat [x0, y0, x1, y1, ...] in mm, page space


class ImageView(BaseModel):
    couche: str  # the couche that reads it, by uid
    image: str  # its key in the images of the document
    url: str  # preprocessed grey image, PNG
    original_url: str  # the imported image with the same framing, JPEG (PRE-6)
    rect: tuple[float, float, float, float]  # x0, y0, x1, y1 on the page, mm, before turning
    angle: float = 0.0  # PLA-1: the image turns by this about the rect centre, radians, page


class StepSummary(BaseModel):
    id: str
    label: str
    traces: int
    small: int  # lines shorter than SMALL_LINE_MM
    draw_length: float
    removed: int  # lines or pieces this step deleted
    joined: int  # output lines this step made by joining others
    skipped: bool = False  # OPT-5: abandoned past its time budget


class Placement(BaseModel):
    """PLA-1: the placement as the free size would give it, and the frame size on paper."""

    scale: float  # %
    offset_x: float  # mm
    offset_y: float  # mm, upwards
    width: float  # mm, the drawing frame turned and scaled
    height: float


class CoucheGhost(BaseModel):
    """CMP-8: the lines of a couche, light, placed on the sheet, before the couches above it
    cover or mask them: what the preview moves while the couche is dragged. A point p of the
    couche's own space is at p * scale + shift on the sheet (complex numbers): the retouches
    (CMP-10) are kept in that space."""

    uid: str
    layers: list[LayerGeometry]
    scale: tuple[float, float]
    shift: tuple[float, float]


class ProcessResult(BaseModel):
    sheet: tuple[float, float]
    placement: Placement | None
    images: list[ImageView]  # the lowest first
    bounds: tuple[float, float, float, float] | None  # x min, y min, x max, y max, machine mm
    before: Stats
    after: Stats
    layers: list[LayerGeometry]
    removed: list[LayerGeometry]
    joined: list[LayerGeometry]  # lines the shown step made by joining others
    steps: list[StepSummary]
    step: str  # the step shown
    draft: bool = False  # computed on a smaller image, a quick preview
    couches: list[CoucheGhost] = Field(default_factory=list)
    # the placement's scale and turn, a complex k: a shift d on the sheet is d / k before it
    scale: tuple[float, float] = (1.0, 0.0)
    shift: tuple[float, float] = (0.0, 0.0)  # where it puts the origin, mm
    # OPT-5: the optimisation steps abandoned past their time budget, in plain words
    warnings: list[str] = Field(default_factory=list)


class VariantResult(BaseModel):
    """APE-8: a small preview of the document under other settings."""

    sheet: tuple[float, float]
    layers: list[LayerGeometry]  # simplified to VARIANT_TOLERANCE, enough for a thumbnail
    total: LayerStats


class LiftTargetRequest(ProcessRequest):
    target: int = Field(ge=0)


class PaletteRequest(BaseModel):
    asset: str
    image: ImageParams
    count: int = Field(4, ge=1, le=12, description="GEN-12: colours besides the paper")


class ZoneRequest(BaseModel):
    """GEN-4, GEN-12: a zone of an image, to see it before drawing in it."""

    asset: str
    image: ImageParams
    contrast: float = Field(1.0, ge=0, le=10)  # the couche's own (CMP-6)
    invert: bool = False
    zone: Zone = Field(default_factory=Zone)
    colors: list[str] = Field(default_factory=list, max_length=24)  # shared out (GEN-12)


class ZoneView(BaseModel):
    histogram: list[float]  # share of the pixels in each of HISTOGRAM_BINS greys, black first
    share: float  # of the pixels in the zone
    mask: str  # data URL of a PNG: the zone clear, the rest darkened


class PickRequest(BaseModel):
    asset: str
    image: ImageParams
    contrast: float = Field(1.0, ge=0, le=10)
    invert: bool = False
    x: float = Field(ge=0, le=1)  # a point of the processed image, fraction of its width
    y: float = Field(ge=0, le=1)


class Picked(BaseModel):
    grey: float  # %, 0 black, as the couche sees it
    color: str  # #rrggbb of the imported image there


HISTOGRAM_BINS = 64


class ExportRequest(ProcessRequest):
    split_layers: bool = False
    thumbnail: str | None = None  # data URL of the preview, PNG, for the notebook (PRJ-4)


class NoteRequest(BaseModel):
    note: str


class NewSheetRequest(BaseModel):
    name: str = Field(min_length=1)
    composition: list[Couche] = Field(default_factory=list)


class NewSketchRequest(BaseModel):
    name: str = Field(min_length=1)
    profile_id: str | None = None
    shader: bool = False  # start from the shader template rather than a blank sheet


class EffectCatalogue(BaseModel):
    effects: list[EffectSpec]
    modifiers: list[EffectSpec]


class SketchCode(BaseModel):
    """The code of an open sketch, read and written by the editor of the workshop."""

    code: str
    version: str = ""


class SketchInfo(BaseModel):
    """GNR-2, GNR-3: what the interface needs to show a sketch and follow its file."""

    path: str | None  # where to edit it
    version: str  # changes when the file is saved
    params: list[ParamSpec]
    error: str | None


class SaveProjectRequest(BaseModel):
    doc_id: str
    name: str = ""  # a new project's name; it gets a number when already used
    slug: str | None = None  # the project to update; None creates one
    settings: Settings
    thumbnail: str | None = None  # data URL of the preview, PNG


class RenameProjectRequest(BaseModel):
    name: str = Field(min_length=1)


class OpenedProject(BaseModel):
    document: ImportResult
    settings: Settings
    name: str


class ExportRefused(BaseModel):
    message: str
    issues: list[GcodeIssue]
    total: int


class ExportCheck(BaseModel):
    """What the validator would say of the G-code export, without writing it (EXP-5)."""

    issues: list[GcodeIssue]
    total: int
    empty: bool = False  # nothing to draw: the export is refused


EMPTY = "Export refusé : le dessin est vide, il n'y a rien à tracer."


def _empty(drawing: Drawing) -> bool:
    """Nothing the pen would draw: the G-code would be its header alone."""
    return not any(len(ln) >= 2 for ln in drawing.all_lines())


@contextlib.contextmanager
def _no_gc() -> Iterator[None]:
    """The cyclic garbage collector held while hundreds of thousands of lists are made: it
    would walk the whole server's objects again and again, for lists that hold only floats."""
    was = gc.isenabled()
    gc.disable()
    try:
        yield
    finally:
        if was:
            gc.enable()


def _flat(lines: list[Line], digits: int = 3) -> list[list[float]]:
    """Each line as [x0, y0, x1, y1, ...], to 0.001 mm by default, all rounded at once and
    made Python floats in one call, then sliced: a dense drawing has a million numbers."""
    kept = [ln for ln in lines if len(ln) >= 2]
    if not kept:
        return []
    pts = np.concatenate(kept)
    with _no_gc():
        flat = np.round(np.column_stack([pts.real, pts.imag]), digits).ravel().tolist()
        ends = (2 * np.cumsum([len(ln) for ln in kept])).tolist()
        return [flat[a:b] for a, b in zip([0, *ends[:-1]], ends, strict=True)]


def _geometry(layers: list[Layer]) -> list[LayerGeometry]:
    # built without validation: the lines are hundreds of thousands of floats made here
    return [
        LayerGeometry.model_construct(
            id=la.id,
            name=la.name,
            color=la.color,
            servo=la.servo,
            feed=la.feed,
            lines=_flat(la.lines),
        )
        for la in layers
    ]


FOREVER = {"Cache-Control": "public, max-age=31536000, immutable"}


class ForeverFiles(StaticFiles):
    """Files named by their content, which never change under their name."""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers.update(FOREVER)
        return response


def _json(model: BaseModel) -> Response:
    """The model as JSON, serialised once, without FastAPI validating it again: a dense
    drawing's response holds a million numbers."""
    return Response(model.model_dump_json(), media_type="application/json")


def _pair(z: complex) -> tuple[float, float]:
    return (complex(z).real, complex(z).imag)


def _ghost_lines(part: Part, transform: Transform) -> list[LayerGeometry]:
    """A couche's lines placed and thinned to about GHOST_POINTS: one line in so many when
    their ends alone are too many, then one point in so many along each, its ends kept. The
    drag shows an outline of the couche, made without one geometry per line."""
    out = []
    count = sum(len(ln) for v in part.layers.values() for ln in v)
    lines = sum(len(v) for v in part.layers.values())
    every = max(1, -(-2 * lines // GHOST_POINTS))
    stride = max(1, -(-count // (every * GHOST_POINTS)))
    for k, v in part.layers.items():
        kept = [ln for ln in v[::every] if len(ln) >= 2]
        if stride > 1 and kept:
            sizes = np.array([len(ln) for ln in kept])
            z = np.concatenate(kept)
            at = np.arange(len(z)) - np.repeat(np.cumsum(sizes) - sizes, sizes)
            keep = (at % stride == 0) | (at == np.repeat(sizes - 1, sizes))
            ends = np.cumsum(np.bincount(np.repeat(np.arange(len(kept)), sizes)[keep]))
            kept = np.split(z[keep], ends[:-1])
        placed = [ln * transform.k + transform.t for ln in kept]
        out.append(LayerGeometry.model_construct(id=k, name="", lines=_flat(placed, 2)))
    return out


def _ghosts(
    parts: Parts, transform: Transform, cache: Lru | None = None, tick: Tick = no_tick
) -> list[CoucheGhost]:
    """CMP-8: each couche's lines placed, for dragging it; a couche that did not change, on
    a placement that did not, keeps the ones it had."""
    out = []
    where = repr((complex(transform.k), complex(transform.t)))
    for uid, part in parts.items():
        key = f"ghost-{part.key}-{where}" if part.key and cache is not None else ""
        geometry = cache.peek(key) if key and cache is not None else None
        if not isinstance(geometry, list):
            tick("Statistiques", 0.8)
            geometry = _ghost_lines(part, transform)
            if key and cache is not None:
                cache.put(key, geometry)
        whole = part.transform.then(transform.k, transform.t)
        out.append(
            CoucheGhost.model_construct(
                uid=uid, layers=geometry, scale=_pair(whole.k), shift=_pair(whole.t)
            )
        )
    return out


def _step_summary(step: Step) -> StepSummary:
    lengths = line_lengths([ln for lines in step.lines for ln in lines if len(ln) >= 2])
    return StepSummary(
        id=step.id,
        label=step.label,
        traces=len(lengths),
        small=int((lengths < SMALL_LINE_MM).sum()),
        draw_length=float(lengths.sum()),
        removed=sum(len(r) for r in step.removed),
        joined=sum(len(j) for j in step.joined),
        skipped=step.skipped,
    )


def _step_layers(layers: list[Layer], per_layer: list[list[Line]]) -> list[Layer]:
    return [replace(la, lines=lines) for la, lines in zip(layers, per_layer, strict=True)]


def _machine_bounds(
    page: tuple[float, float, float, float], height: float
) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = page
    return (round(x0, 3), round(height - y1, 3), round(x1, 3), round(height - y0, 3))


def _png(data_url: str | None) -> bytes | None:
    if data_url and data_url.startswith("data:image/png;base64,"):
        return base64.b64decode(data_url.split(",", 1)[1])
    return None


def _safe_name(name: str) -> str:
    """A name for a file of the export, its stem short enough for any folder."""
    stem = Path(name).stem or "dessin"
    return re.sub(r"[^\w.-]+", "_", stem)[:SLUG_LIMIT]


def _attachment(stem: str, suffix: str) -> dict[str, str]:
    """The download's name, in UTF-8 (RFC 6266) and in ASCII for older readers: the header
    itself is latin-1, so « cœur » cannot go in it as it is."""
    plain = re.sub(r"[^\w.-]+", "_", fold(stem), flags=re.ASCII).strip("_.") or "dessin"
    utf8 = urllib.parse.quote(stem + suffix, safe="")
    return {
        "Content-Disposition": f"attachment; filename=\"{plain}{suffix}\"; filename*=UTF-8''{utf8}"
    }


def _pens_named(drawing: Drawing, pens: dict[int, Pen]) -> Drawing:
    """STY-2: each layer drawn with a pen of the box takes its name and ink in the files."""

    def named(la: Layer) -> Layer:
        pen = pens.get(la.id)
        if pen is None or not pen.name:
            return la
        return replace(la, name=pen.name, color=pen.color or la.color)

    return Drawing([named(la) for la in drawing.layers])


def zone_png(mask: np.ndarray) -> str:
    """A zone as a picture to lay over its image: clear inside, darkened outside."""
    from PIL import Image

    img = Image.fromarray(np.where(mask, 0, 1).astype(np.uint8), mode="P")
    img.putpalette([0, 0, 0, 16, 20, 28])
    img.info["transparency"] = bytes([0, 185])  # alpha of each of the two colours
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def _stopped(exc: BaseException) -> HTTPException:
    """The answer to a computation stopped: by the user or a newer one, or by the memory guard."""
    if isinstance(exc, TooMuchMemory):
        return HTTPException(507, str(exc))
    return HTTPException(409, "Calcul annulé.")


def _import_result(doc_id: str, doc: Document) -> ImportResult:
    return ImportResult(doc_id=doc_id, name=doc.name, kind=doc.kind, start=doc.start)


def create_app(
    store: ProfileStore | None = None,
    project_store: ProjectStore | None = None,
    preset_store: PresetStore | None = None,
    notebook: Notebook | None = None,
    sketch_store: SketchStore | None = None,
    sketch_thumbs: SketchThumbs | None = None,
    asset_store: AssetStore | None = None,
    pen_box: PenBox | None = None,
) -> FastAPI:
    app = FastAPI(title="OG-coder")

    @app.exception_handler(RequestValidationError)
    async def invalid(_: Request, exc: RequestValidationError) -> JSONResponse:
        """422 as FastAPI gives it, without the value received: a NaN or an Infinity in the
        request would make the answer itself fail to encode (a 500)."""
        errors = [{k: v for k, v in e.items() if k != "input"} for e in exc.errors()]
        return JSONResponse({"detail": jsonable_encoder(errors)}, status_code=422)

    profiles = store or ProfileStore()
    projects = project_store or ProjectStore()
    presets = preset_store or PresetStore()
    carnet = notebook or Notebook()
    sketches = sketch_store or SketchStore()
    thumbs = sketch_thumbs or SketchThumbs()
    assets = asset_store or AssetStore()
    sessions: OrderedDict[str, Document] = OrderedDict()  # the most recently used last
    # the same file or project opened again (a reload) finds its document and its caches:
    # nothing is recomputed. A sketch is found by its file, read at each computation.
    known: dict[str, str] = {}  # what a document was opened from -> its id
    sessions_lock = threading.Lock()
    jobs = Jobs()
    app.state.jobs = jobs  # for the memory guard

    def session(doc_id: str) -> Document:
        with sessions_lock:
            doc = sessions.get(doc_id)
            if doc is None:
                raise HTTPException(404, "Document inconnu : réimportez le fichier.")
            sessions.move_to_end(doc_id)
            return doc

    def machine(profile_id: str | None, paper: Paper | None) -> MachineProfile:
        try:
            return on_paper(profiles.get(profile_id), paper)
        except ValueError as exc:  # PAP-2
            raise HTTPException(422, str(exc)) from exc

    def paper_of(width: float | None, height: float | None) -> Paper | None:
        """The paper of an upload, whose body is the file."""
        return Paper(width=width, height=height) if width and height else None

    def sheet_of(req: ProcessRequest) -> tuple[float, float]:
        profile = machine(req.profile_id, req.paper)
        return (profile.width, profile.height)

    def sketch_code(name: str) -> bytes:
        return sketches.path(name).read_bytes()

    def drawn[T](job: Callable[[], T]) -> T:
        """What a couche cannot draw, as a readable answer."""
        try:
            return job()
        except KeyError as exc:
            raise HTTPException(422, str(exc)) from exc
        except SketchError as exc:
            raise HTTPException(422, f"Sketch : {exc}") from exc

    def source(
        req: ProcessRequest, profile: MachineProfile, tick: Tick = no_tick, draft: bool = False
    ) -> tuple[Source, bool]:
        """The drawing before cleanup, and whether it is a quick preview: never for an export
        or its estimates, which do not ask for one (ARC-7)."""
        doc, sheet = session(req.doc_id), (profile.width, profile.height)
        images, couches = doc.resolved(req.images, req.composition)

        def job() -> tuple[Source, bool]:
            use, stack = images, couches
            # the full result already known (a reload) costs less than a quick preview
            if draft and couches and not doc.computed(images, couches, sheet, req.cleanup):
                use, stack = draft_settings(images, couches)
            src = doc.source(
                sheet,
                tick,
                images=use,
                sketch=req.sketch,
                composition=stack,
                sketch_code=sketch_code,
                cleanup=req.cleanup,
            )
            return src, use is not images

        return drawn(job)

    def clean(
        req: ProcessRequest, profile: MachineProfile, tick: Tick = no_tick, draft: bool = False
    ) -> tuple[Source, CleanupResult, bool]:
        src, drafted = source(req, profile, tick, draft)
        sheet = (profile.width, profile.height)
        return src, session(req.doc_id).cleaned(src, req.cleanup, sheet, tick), drafted

    def record(
        req: ExportRequest,
        doc: Document,
        profile: MachineProfile,
        drawing: Drawing,
        fmt: Literal["gcode", "svg"],
    ) -> None:
        """PRJ-4: the export goes into the notebook with its settings."""
        total = compute_stats(drawing, profile).total
        entry = NotebookEntry(
            id="",
            date="",
            document=doc.name,
            format=fmt,
            profile=profile.name,
            settings=Settings.model_validate(req.model_dump()),
            traces=total.traces,
            draw_length=total.draw_length,
            duration=total.duration,
        )
        carnet.add(entry, _png(req.thumbnail))

    @app.get("/api/notebook")
    def list_notebook() -> list[NotebookEntry]:
        return carnet.all()

    def entry_call[T](fn: Callable[[], T]) -> T:
        try:
            return fn()
        except KeyError as exc:
            raise HTTPException(404, "Entrée du carnet introuvable.") from exc
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.put("/api/notebook/{entry_id}/note")
    def set_note(entry_id: str, req: NoteRequest) -> NotebookEntry:
        return entry_call(lambda: carnet.set_note(entry_id, req.note))

    @app.post("/api/notebook/{entry_id}/photo")
    async def set_photo(entry_id: str, file: UploadFile) -> NotebookEntry:
        data = await file.read()
        return entry_call(lambda: carnet.set_photo(entry_id, file.filename or "photo.jpg", data))

    @app.get("/api/notebook/{entry_id}/{kind}", include_in_schema=False)
    def notebook_file(entry_id: str, kind: Literal["photo", "thumbnail"]) -> FileResponse:
        path = entry_call(lambda: carnet.file(entry_id, kind))
        if path is None:
            raise HTTPException(404, "Pas de fichier.")
        return FileResponse(path, headers={"Cache-Control": "no-cache"})

    @app.delete("/api/notebook/{entry_id}")
    def delete_entry(entry_id: str) -> list[NotebookEntry]:
        entry_call(lambda: carnet.delete(entry_id))
        return carnet.all()

    @app.get("/api/progress/{doc_id}")
    def progress(doc_id: str) -> Progress | None:
        job = jobs.get(doc_id)
        return job.progress() if job else None

    @app.post("/api/cancel/{doc_id}")
    def cancel(doc_id: str) -> bool:
        return jobs.cancel(doc_id)

    @app.post("/api/variant/{doc_id}/cancel")
    def cancel_variant(doc_id: str, grid: str) -> bool:
        """The grid `grid` was closed or replaced: stop its cell, if it still runs."""
        return jobs.cancel("variants:" + doc_id, grid)

    @app.get("/api/generators")
    def generators() -> list[GeneratorSpec]:
        return [g.spec for g in GENERATORS.values()]

    def picture(asset_id: str) -> Picture:
        try:
            return assets.picture(asset_id)
        except KeyError as exc:
            raise HTTPException(404, "Image introuvable.") from exc

    @app.get("/api/original/{asset_id}/{key}.jpg", include_in_schema=False)
    def original(asset_id: str, key: str) -> Response:
        jpeg = picture(asset_id).original(key)
        if jpeg is None:
            raise HTTPException(404, "Image expirée : relancez le calcul.")
        return Response(jpeg, media_type="image/jpeg", headers=FOREVER)

    @app.get("/api/source/{asset_id}.jpg", include_in_schema=False)
    def source_image(
        asset_id: str,
        rotate: int = 0,
        mirror_x: bool = False,
        mirror_y: bool = False,
        size: int = Query(1600, ge=200, le=2000),
    ) -> Response:
        """ENT-5: the imported image turned and mirrored but not cropped, to crop it on, or
        small, to show it in the settings."""
        params = ImageParams(rotate=rotate, mirror_x=mirror_x, mirror_y=mirror_y, resolution=size)
        jpeg = to_jpeg(frame(picture(asset_id).image, params))
        return Response(jpeg, media_type="image/jpeg", headers=FOREVER)

    @app.get("/api/image/{asset_id}/{key}.png", include_in_schema=False)
    def image(asset_id: str, key: str) -> Response:
        png = picture(asset_id).png(key)
        if png is None:
            raise HTTPException(404, "Image expirée : relancez le calcul.")
        return Response(png, media_type="image/png", headers=FOREVER)

    @app.post("/api/palette")
    def palette(req: PaletteRequest) -> list[str]:
        return picture(req.asset).palette(req.image, req.count)

    @app.post("/api/zone")
    def zone_view(req: ZoneRequest) -> ZoneView:
        """GEN-4, GEN-12: where the greys of an image are, and the part a zone keeps."""
        pic = picture(req.asset)
        gray = pic.shaded(req.image, req.contrast, req.invert)
        colors = [c.lower() for c in req.colors]
        mask = zone_pixels(pic, req.image, gray, req.zone, colors)  # the couche's own grey
        inside = pic.inside(req.image)
        tones = gray if inside is None else gray[inside]
        counts, _ = np.histogram(tones, bins=HISTOGRAM_BINS, range=(0.0, 1.0))
        total = max(int(counts.sum()), 1)
        return ZoneView(
            histogram=[round(float(c) / total, 5) for c in counts],
            share=round(float(mask.mean()), 4),
            mask=zone_png(mask),
        )

    @app.post("/api/zone/pick")
    def zone_pick(req: PickRequest) -> Picked:
        """The grey and the colour of an image at a point, a few pixels around it."""
        pic = picture(req.asset)
        gray = pic.shaded(req.image, req.contrast, req.invert)
        lab = pic.lab(req.image)
        h, w = gray.shape
        row, col = min(int(req.y * h), h - 1), min(int(req.x * w), w - 1)
        near = (slice(max(row - 1, 0), row + 2), slice(max(col - 1, 0), col + 2))
        return Picked(
            grey=round(float(gray[near].mean()) * 100, 1),
            color=lab_hex(lab[near].reshape(-1, 3).mean(axis=0)),
        )

    box = pen_box or PenBox()

    @app.get("/api/pens")
    def pen_list() -> list[BoxPen]:
        """STY-1: the pen box."""
        return box.all()

    @app.put("/api/pens")
    def pen_save(pens: list[BoxPen]) -> list[BoxPen]:
        try:
            return box.save(pens)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.get("/api/profiles")
    def list_profiles() -> list[MachineProfile]:
        return profiles.all()

    @app.put("/api/profiles")
    def save_profile(profile: MachineProfile) -> list[MachineProfile]:
        return profiles.save(profile)

    @app.delete("/api/profiles/{profile_id}")
    def delete_profile(profile_id: str) -> list[MachineProfile]:
        return profiles.delete(profile_id)

    async def add_file(file: UploadFile, profile: MachineProfile) -> tuple[Asset, Start]:
        """A file of the user's in the store, and the couche it gives."""
        name = file.filename or "dessin"
        data = await file.read()
        sheet = (profile.width, profile.height)
        try:
            asset = assets.add(name, data, profile.height)
            return asset, start_with(asset, assets, sheet)
        except UnknownFormat as exc:
            suffix = Path(name).suffix.lower()
            raise HTTPException(415, f"Format non pris en charge : {suffix or name}") from exc
        except Exception as exc:  # parser errors become a readable message
            raise HTTPException(422, f"Lecture impossible : {exc}") from exc

    @app.post("/api/import")
    async def import_file(
        file: UploadFile,
        profile_id: str | None = None,
        width: float | None = None,
        height: float | None = None,
    ) -> ImportResult:
        """CMP-7: a new sheet with the couche of this file."""
        profile = machine(profile_id, paper_of(width, height))
        name = file.filename or "dessin"
        if Path(name).suffix.lower() == ".py":  # GNR-2: it joins the folder, where it is edited
            code = (await file.read()).decode("utf-8", "replace")
            return open_file_sketch(sketches.create(name, code))
        asset, start = await add_file(file, profile)
        doc = Document(name, "sheet", assets, start=start)
        return register(doc, f"file:{asset.id}:{name}")

    @app.post("/api/assets")
    async def add_asset(
        file: UploadFile,
        profile_id: str | None = None,
        width: float | None = None,
        height: float | None = None,
    ) -> Start:
        """CMP-7: the couche of a file, to add to the open sheet."""
        return (await add_file(file, machine(profile_id, paper_of(width, height))))[1]

    @app.post("/api/sheets")
    def new_sheet(req: NewSheetRequest) -> ImportResult:
        """ENT-4: an empty sheet, or one that starts with these couches."""
        doc = Document(req.name, "sheet", assets, start=Start(composition=req.composition))
        return register(doc, None)

    def register(doc: Document, key: str | None) -> ImportResult:
        """Keeps an open document; `key` says what it was opened from, to find it again."""
        freed: list[Document] = []
        with sessions_lock:
            found = known.get(key) if key else None
            if found is not None and found in sessions:
                sessions.move_to_end(found)
                sessions[found].start = doc.start
                return _import_result(found, sessions[found])
            doc_id = uuid.uuid4().hex
            sessions[doc_id] = doc
            if key:
                known[key] = doc_id
            while len(sessions) > MAX_DOCUMENTS:
                old_id, old = sessions.popitem(last=False)
                for k in [k for k, v in known.items() if v == old_id]:
                    del known[k]
                freed.append(old)
        for old in freed:  # a computation still running on it keeps what it holds
            old.release()
        if freed:
            give_back()
        return _import_result(doc_id, doc)

    def open_file_sketch(path: Path) -> ImportResult:
        doc = Document(path.name, "sketch", assets, data=path.read_bytes(), path=path)
        return register(doc, f"sketch:{path.resolve()}")

    @app.get("/api/sketches")
    def list_sketches() -> list[SketchFile]:
        return sketches.all()

    @app.get("/api/sketches/{name}/thumbnail", include_in_schema=False)
    def sketch_thumbnail(name: str) -> Response:
        """The sketch drawn at its default settings on the sheet of the machine, for the
        gallery cards; kept on disk until the file changes."""
        try:
            path = sketches.path(name)
        except KeyError as exc:
            raise HTTPException(404, "Sketch introuvable.") from exc
        profile = profiles.get(None)
        png = thumbs.get(path, (profile.width, profile.height))
        if png is None:
            raise HTTPException(404, "Pas d'aperçu : le sketch échoue ou ne trace rien.")
        return Response(png, media_type="image/png", headers={"Cache-Control": "no-cache"})

    @app.get("/api/compositions/random")
    def random_composition(seed: int = Query(0, ge=0, le=2**31 - 1)) -> Example:
        """CMP-5: a composition drawn at random; the same seed gives the same one."""
        return random_example(seed)

    @app.post("/api/compositions/reroll")
    def reroll_composition(req: RerollRequest) -> list[Couche]:
        """CMP-5: the couches drawn again at random, the locked ones kept; with
        `settings_only`, the others keep their effects and draw their settings again."""
        return reroll(req.couches, req.seed, req.settings_only)

    @app.get("/api/effects")
    def list_effects() -> EffectCatalogue:
        """CMP-2, CMP-3: what a couche can draw and how it can be modified; the sketches of
        the folder are effects too, with the parameters they declare."""
        own: list[EffectSpec] = []
        for f in sketches.all():
            try:
                loaded = load_with_limit(
                    sketches.path(f.name).read_text("utf-8", "replace"), f.name
                )
            except (SketchError, KeyError, OSError):
                continue  # a broken sketch is not offered; opening it shows its error
            own.append(
                EffectSpec(
                    id=SKETCH_PREFIX + f.name,
                    name=f.title,
                    category="Sketches",
                    description="Un sketch du dossier des sketches.",
                    params=loaded.params,
                )
            )
        return EffectCatalogue(effects=effect_specs() + own, modifiers=modifier_specs())

    @app.post("/api/sketches")
    def new_sketch(req: NewSketchRequest) -> ImportResult:
        """ENT-4: a new sketch on a blank sheet, opened at once."""
        template = SHADER_TEMPLATE if req.shader else TEMPLATE
        return open_file_sketch(sketches.create(req.name, template))

    @app.post("/api/sketches/{name}/open")
    def open_sketch(name: str) -> ImportResult:
        try:
            path = sketches.path(name)
        except KeyError as exc:
            raise HTTPException(404, "Sketch introuvable.") from exc
        return open_file_sketch(path)

    def sketch_info(doc: Document) -> SketchInfo:
        try:
            version, loaded = doc.sketch()
            params, error = loaded.params, None
        except SketchError as exc:
            version, params, error = code_version(doc.data), [], str(exc)
        return SketchInfo(
            path=str(doc.path) if doc.path else None,
            version=version,
            params=params,
            error=error,
        )

    def sketch_doc(doc_id: str) -> Document:
        doc = session(doc_id)
        if doc.kind != "sketch":
            raise HTTPException(422, "Ce document n'est pas un sketch.")
        return doc

    @app.get("/api/sketch/{doc_id}")
    def get_sketch(doc_id: str) -> SketchInfo:
        return sketch_info(sketch_doc(doc_id))

    @app.get("/api/sketch/{doc_id}/code")
    def get_sketch_code(doc_id: str) -> SketchCode:
        code = sketch_doc(doc_id).code()
        return SketchCode(code=code.decode("utf-8", "replace"), version=code_version(code))

    @app.put("/api/sketch/{doc_id}/code")
    def put_sketch_code(doc_id: str, req: SketchCode) -> SketchInfo:
        """The editor saves the sketch to its file, as an outside editor would (GNR-2)."""
        doc = sketch_doc(doc_id)
        data = req.code.encode("utf-8")
        if doc.path is not None:
            doc.path.write_bytes(data)
        doc.data = data
        return sketch_info(doc)

    @app.get("/api/projects")
    def list_projects() -> list[ProjectInfo]:
        return projects.all()

    @app.post("/api/projects")
    def save_project(req: SaveProjectRequest) -> ProjectInfo:
        """Creates a project (no slug) or saves an existing one; the interface saves the open
        document this way after each pause in the settings."""
        doc = session(req.doc_id)
        code = doc.code() if doc.kind == "sketch" else None
        followed = None  # the sketch of the sketches folder the document follows
        in_folder = doc.path is not None and doc.path.parent.resolve() == sketches.root.resolve()
        if doc.kind == "sketch" and doc.path is not None and in_folder:
            followed = doc.path.name
        thumbnail = _png(req.thumbnail)
        images, couches = doc.resolved(req.settings.images, req.settings.composition)
        settings = req.settings.model_copy(update={"images": images, "composition": couches})
        files = used_files(settings)
        try:
            if req.slug:
                return projects.update(
                    req.slug, doc.name, code, settings, thumbnail, followed, files
                )
            info = projects.create(req.name, doc.name, code, settings, thumbnail, followed, files)
        except (KeyError, OSError, ValueError) as exc:
            raise HTTPException(404, f"Enregistrement impossible : {exc}") from exc
        if doc.kind == "sheet":  # reopened (a reload), the project finds this document
            with sessions_lock:
                known[f"project:{info.slug}"] = req.doc_id
        return info

    def used_files(settings: Settings) -> Files:
        """The files of the couches; one the store lost is left out, its couche says so."""
        found = []
        for asset_id in sorted(settings.used_assets()):
            with contextlib.suppress(KeyError):
                found.append((assets.get(asset_id), partial(assets.read, asset_id)))
        return found

    @app.post("/api/projects/{slug}/rename")
    def rename_project(slug: str, req: RenameProjectRequest) -> ProjectInfo:
        try:
            _, old = projects.load_file(slug)
            info = projects.rename(slug, req.name)
        except (KeyError, OSError, ValueError) as exc:
            raise HTTPException(404, f"Projet introuvable : {exc}") from exc
        if info.slug != slug:  # documents reading a file of the moved folder follow it
            _, new = projects.load_file(info.slug)
            for doc in list(sessions.values()):
                if doc.path is not None and doc.path.is_relative_to(old):
                    doc.path = new / doc.path.relative_to(old)
            with sessions_lock:
                if f"project:{slug}" in known:
                    known[f"project:{info.slug}"] = known.pop(f"project:{slug}")
        return info

    @app.delete("/api/projects/{slug}")
    def delete_project(slug: str) -> list[ProjectInfo]:
        try:
            projects.delete(slug)
        except (KeyError, OSError) as exc:
            raise HTTPException(404, f"Suppression impossible : {exc}") from exc
        return projects.all()

    @app.get("/api/projects/{slug}/apercu.png", include_in_schema=False)
    def project_thumbnail(slug: str) -> Response:
        try:
            png = projects.thumbnail(slug)
        except KeyError as exc:
            raise HTTPException(404, "Projet introuvable.") from exc
        if png is None:
            raise HTTPException(404, "Pas d'aperçu.")
        return Response(png, media_type="image/png", headers={"Cache-Control": "no-cache"})

    @app.post("/api/projects/{slug}/open")
    def open_project(slug: str) -> OpenedProject:
        try:
            project, folder = projects.load_file(slug)
            for asset, data in projects.files(slug):
                assets.put(asset, data)
            settings = project.settings
            if project.version < VERSION:
                profile = profiles.get(settings.profile_id)
                sheet = (profile.width, profile.height)
                settings = upgrade(
                    project, lambda name: (folder / name).read_bytes(), assets, sheet
                )
            code = (folder / project.stored).read_bytes() if project.is_sketch else b""
        except (KeyError, OSError, ValueError) as exc:
            raise HTTPException(404, f"Projet illisible : {exc}") from exc
        if not project.is_sketch:
            start = Start(images=settings.images, composition=settings.composition or [])
            doc = Document(project.input, "sheet", assets, start=start)
            result = register(doc, f"project:{slug}")
        else:  # GNR-2: the file followed is the sketch of the folder, or the project's copy
            doc = Document(project.input, "sketch", assets, data=code, path=folder / project.stored)
            if project.sketch:
                with contextlib.suppress(KeyError, OSError):
                    doc.path = sketches.path(project.sketch)
                    doc.name = doc.path.name
                    doc.data = doc.path.read_bytes()
            assert doc.path is not None
            result = register(doc, f"sketch:{doc.path.resolve()}")
        return OpenedProject(document=result, settings=settings, name=project.name)

    @app.get("/api/presets")
    def list_presets() -> list[Preset]:
        return presets.all()

    @app.put("/api/presets")
    def save_preset(preset: Preset) -> list[Preset]:
        try:
            return presets.save(preset)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.delete("/api/presets/{name}")
    def delete_preset(name: str) -> list[Preset]:
        return presets.delete(name)

    @app.post("/api/process", response_model=ProcessResult)
    def process(req: ProcessRequest) -> Response:
        session(req.doc_id)
        key = f"{req.job}:{req.doc_id}" if req.job else req.doc_id
        job = jobs.start(key)  # cancels the previous computation of this document
        try:
            return Response(_answer(req, job.tick), media_type="application/json")
        except STOPPED as exc:
            raise _stopped(exc) from exc
        finally:
            jobs.finish(key, job)

    @app.post("/api/merge")
    def merge(req: MergeRequest) -> Couche:
        """CMP-9: the couches `uids` as one couche of plain lines, where they are drawn, at
        full size. It takes the place of the others in the composition."""
        profile = machine(req.profile_id, req.paper)
        doc = session(req.doc_id)
        job = jobs.start(req.doc_id)
        try:
            drawing = drawn(
                lambda: doc.merged(
                    set(req.uids),
                    (profile.width, profile.height),
                    job.tick,
                    images=req.images,
                    sketch=req.sketch,
                    composition=req.composition,
                    sketch_code=sketch_code,
                    cleanup=req.cleanup,
                )
            )
        except STOPPED as exc:
            raise _stopped(exc) from exc
        finally:
            jobs.finish(req.doc_id, job)
        if _empty(drawing):
            raise HTTPException(422, "Ces couches ne tracent rien : il n'y a rien à fusionner.")
        asset = assets.add_drawing(req.name, drawing)
        couche = drawing_couche("fusion-" + uuid.uuid4().hex[:8], req.name, asset.id)
        layer = drawing.layers[0]
        alone = len(drawing.layers) == 1 and layer.servo is None and layer.feed is None
        if alone and layer.id <= MAX_PEN:
            couche.pen = layer.id  # its pen is then set like any couche's
        return couche

    def _answer(req: ProcessRequest, tick: Tick) -> bytes:
        """The answer to a process request as JSON. The same result, on the same view, is
        sent again as it was made: a reload, a step looked at again, an undo."""
        profile = machine(req.profile_id, req.paper)
        src, result, draft = clean(req, profile, tick, req.draft)
        parts = [part.key for part in src.couches.values()]
        if not all(parts):  # a couche not kept: what it gives cannot be named
            return _process(req, profile, src, result, draft, tick).model_dump_json().encode()
        images = [
            (im.couche, im.image, im.asset, im.key, im.rect, im.transform.k, im.transform.t)
            for im in src.images
        ]
        view = (
            result.token,
            req.step,
            draft,
            req.show_removed,
            profile.model_dump_json(),
            images,
            parts,
        )
        key = "answer-" + hashlib.sha1(repr(view).encode()).hexdigest()
        cache = session(req.doc_id).views
        hit = cache.peek(key)
        if isinstance(hit, bytes):
            return hit
        made = _process(req, profile, src, result, draft, tick).model_dump_json().encode()
        cache.put(key, made)
        return made

    def _process(
        req: ProcessRequest,
        profile: MachineProfile,
        src: Source,
        result: CleanupResult,
        draft: bool,
        tick: Tick,
    ) -> ProcessResult:
        sheet = (profile.width, profile.height)
        tick("Statistiques", None)
        # "before" is the input placed, on the same scale as "after",
        # so lengths compare; what it has past the sheet is what the sheet's edge cuts (PLA-3)
        placed = result.placed
        bounds = placed.bounds()  # the drawing, before the cut at the sheet's edge
        views = []
        for img in src.images:
            whole = img.transform.then(result.transform.k, result.transform.t)
            views.append(
                ImageView(
                    couche=img.couche,
                    image=img.image,
                    url=f"/api/image/{img.asset}/{img.key}.png",
                    original_url=f"/api/original/{img.asset}/{img.key}.jpg",
                    rect=whole.frame(img.rect),
                    angle=whole.angle,
                )
            )
        info = placement_info(src.frame, result.transform)
        shown = next((st for st in result.steps if st.id == req.step), result.steps[-1])
        out_layers = result.drawing.layers
        if shown.id == "result":
            layers, removed, joined = out_layers, result.removed.layers, []
        else:
            layers = _step_layers(out_layers, shown.lines)
            removed = _step_layers(out_layers, shown.removed)
            joined = _step_layers(out_layers, shown.joined)
        # ARC-3: a dense drawing spends a second or two here, a tick between the parts
        before, after = compute_stats(placed, profile), compute_stats(result.drawing, profile)
        tick("Statistiques", 0.2)
        geometry = _geometry(layers)
        tick("Statistiques", 0.4)
        removed_geometry = _geometry(removed) if req.show_removed else []
        tick("Statistiques", 0.6)
        joined_geometry = _geometry(joined) if req.show_removed else []
        steps = [_step_summary(st) for st in result.steps]
        tick("Statistiques", 0.8)
        ghosts = _ghosts(src.couches, result.transform, session(req.doc_id).views, tick)
        tick("Statistiques", 1.0)
        return ProcessResult(
            sheet=sheet,
            placement=Placement(**vars(info)),
            images=views,
            bounds=None if bounds is None else _machine_bounds(bounds, profile.height),
            before=before,
            after=after,
            layers=geometry,
            removed=removed_geometry,
            joined=joined_geometry,
            steps=steps,
            step=shown.id,
            draft=draft,
            couches=ghosts,
            scale=_pair(result.transform.k),
            shift=_pair(result.transform.t),
            warnings=result.warnings,
        )

    @app.post("/api/variant", response_model=VariantResult)
    def variant(req: ProcessRequest, grid: str = "") -> Response:
        """APE-8: one cell of the variants grid. The grid asks for its cells one by one;
        a new grid cancels the cell of an older one still running. `grid` names the grid,
        so that closing it cancels its own cell and never a newer grid's."""
        session(req.doc_id)
        key = "variants:" + req.doc_id
        job = jobs.start(key, grid)
        try:
            profile = machine(req.profile_id, req.paper)
            # a thumbnail: a quick preview is enough
            result = clean(req, profile, job.tick, draft=True)[1]
            cache = session(req.doc_id).views
            name = repr((result.token, profile.model_dump_json()))
            memo = "variant-" + hashlib.sha1(name.encode()).hexdigest()
            hit = cache.peek(memo)
            if not isinstance(hit, bytes):  # a grid opened again finds its cells
                drawing = result.drawing
                thin = [
                    replace(la, lines=simplify_many(la.lines, VARIANT_TOLERANCE))
                    for la in drawing.layers
                ]
                hit = (
                    VariantResult(
                        sheet=(profile.width, profile.height),
                        layers=_geometry(thin),
                        total=compute_stats(drawing, profile).total,
                    )
                    .model_dump_json()
                    .encode()
                )
                cache.put(memo, hit)
            return Response(hit, media_type="application/json")
        except STOPPED as exc:
            raise _stopped(exc) from exc
        finally:
            jobs.finish(key, job)

    @app.post("/api/lift-target")
    def lift_target(req: LiftTargetRequest) -> LiftTargetResult:
        profile = machine(req.profile_id, req.paper)
        src, _ = source(req, profile)
        sheet = (profile.width, profile.height)
        return suggest(src.drawing, req.cleanup, sheet, req.target, src.frame, src.content)

    def gcode_files(
        req: ExportRequest, profile: MachineProfile
    ) -> tuple[Drawing, list[str], list[GcodeIssue]]:
        """The G-code of a drawing and what the validator says of it, kept under the cleanup
        it comes from: the checklist, then the export, write and check it once."""
        result = clean(req, profile)[1]
        named = {k: (p.name, p.color) for k, p in req.pens.items() if p.name}
        view = (result.token, profile.model_dump_json(), req.split_layers, sorted(named.items()))
        key = "gcode-" + hashlib.sha1(repr(view).encode()).hexdigest()
        cache = session(req.doc_id).views
        hit = cache.peek(key)
        if isinstance(hit, tuple):
            return hit
        drawing = _pens_named(result.drawing, req.pens)
        groups = [[la] for la in drawing.layers] if req.split_layers else [drawing.layers]
        files = [write_gcode(group, profile) for group in groups]
        issues = [issue for text in files for issue in validate_gcode(text, profile)]
        cache.put(key, (drawing, files, issues))
        return drawing, files, issues

    @app.post("/api/export/check")
    def export_check(req: ExportRequest) -> ExportCheck:
        """The export checklist asks the validator before the user exports; the export
        itself validates again and stays the gate (EXP-5)."""
        session(req.doc_id)
        drawing, _, issues = gcode_files(req, machine(req.profile_id, req.paper))
        return ExportCheck(issues=issues[:MAX_ISSUES], total=len(issues), empty=_empty(drawing))

    @app.post("/api/export/gcode", responses={422: {"model": ExportRefused}})
    def export_gcode(req: ExportRequest) -> Response:
        s = session(req.doc_id)
        profile = machine(req.profile_id, req.paper)
        drawing, files, issues = gcode_files(req, profile)
        if _empty(drawing):  # a header alone, and a notebook entry for nothing
            raise HTTPException(422, EMPTY)
        if issues:  # EXP-5: nothing is written when the validator refuses
            refused = ExportRefused(
                message="Export refusé : le G-code ne passe pas le validateur.",
                issues=issues[:MAX_ISSUES],
                total=len(issues),
            )
            return Response(refused.model_dump_json(), 422, media_type="application/json")
        stem = _safe_name(s.name)
        if len(files) == 1:
            response = Response(
                files[0], media_type="text/plain", headers=_attachment(stem, ".gcode")
            )
        else:
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
                for layer, text in zip(drawing.layers, files, strict=True):
                    zf.writestr(f"{stem}_{layer.id}_{_safe_name(layer.name)}.gcode", text)
            response = Response(
                buf.getvalue(),
                media_type="application/zip",
                headers=_attachment(stem, "_calques.zip"),
            )
        record(req, s, profile, drawing, "gcode")  # once the file is made, never before
        return response

    @app.post("/api/calibration/pressure", responses={422: {"model": ExportRefused}})
    def pressure_test(req: PressureTest) -> Response:
        """A test file for the machine: can the pressure change within a stroke? It goes
        through the validator like every export (EXP-5) and is not recorded."""
        profile = profiles.get(req.profile_id)
        text = pressure_test_gcode(req, profile)
        issues = validate_gcode(text, profile)
        if issues:
            refused = ExportRefused(
                message="Export refusé : le G-code ne passe pas le validateur.",
                issues=issues[:MAX_ISSUES],
                total=len(issues),
            )
            return Response(refused.model_dump_json(), 422, media_type="application/json")
        return Response(
            text,
            media_type="text/plain",
            headers=_attachment("essai_pression", ".gcode"),
        )

    @app.post("/api/export/svg")
    def export_svg(req: ExportRequest) -> Response:
        s = session(req.doc_id)
        profile = machine(req.profile_id, req.paper)
        drawing = _pens_named(clean(req, profile)[1].drawing, req.pens)
        if _empty(drawing):
            raise HTTPException(422, EMPTY)
        response = Response(
            write_svg(drawing, (profile.width, profile.height)),
            media_type="image/svg+xml",
            headers=_attachment(_safe_name(s.name), "_og.svg"),
        )
        record(req, s, profile, drawing, "svg")  # once the file is made, never before
        return response

    if FRONTEND_DIST.is_dir():
        # the scripts and styles are named by their content: kept for good; the thumbnails a
        # day; the page itself asked again each time, so a new build is seen at once
        app.mount("/assets", ForeverFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def frontend(path: str) -> FileResponse:
            file = (FRONTEND_DIST / path).resolve()
            if path and file.is_file() and file.is_relative_to(FRONTEND_DIST):
                return FileResponse(file, headers={"Cache-Control": "max-age=86400"})
            return FileResponse(FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})

    return app
