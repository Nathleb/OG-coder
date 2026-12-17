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
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import FastAPI, HTTPException, Query, Request, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .cache import give_back
from .calibration import PressureTest, pressure_test_gcode
from .cleanup import CleanupResult, Step, Transform, placement_info, simplify_many
from .compose import EXAMPLES, SKETCH_PREFIX, Couche, Example, Parts, random_example, reroll
from .documents import Document, Source, draft_settings, image_couches, load_with_limit
from .effects import EffectSpec, effect_specs
from .folders import SLUG_LIMIT
from .gcode import GcodeIssue, validate_gcode, write_gcode
from .generators import GeneratorSpec, ParamSpec
from .glyphs import fold
from .image import IMAGE_SUFFIXES, ImageParams, frame, load, load_image, to_jpeg
from .importers import import_gcode, import_svg
from .lift_target import LiftTargetResult, suggest
from .model import Drawing, Layer, Line, line_lengths
from .modifiers import modifier_specs
from .notebook import Notebook, NotebookEntry
from .profiles import MachineProfile, ProfileStore
from .progress import STOPPED, Jobs, Progress, Tick, no_tick
from .projects import Preset, PresetStore, ProjectInfo, ProjectStore, Settings
from .sketch import (
    COMPOSITION_TEMPLATE,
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

FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"
MAX_ISSUES = 50
# open documents kept in memory, the least recently used freed past it: the interface opens
# the project of a document the server no longer knows again (App.tsx, recover)
MAX_DOCUMENTS = 4


VARIANT_TOLERANCE = 0.2  # mm, thumbnail lines
GHOST_TOLERANCE = 0.3  # mm on the sheet, the lines of a couche dragged in the preview
GHOST_POINTS = 20_000  # at most, per couche: past it, one line in so many is kept


class ImportResult(BaseModel):
    doc_id: str
    name: str
    kind: str
    layers: int
    bounds: tuple[float, float, float, float] | None
    size: tuple[int, int] | None = None  # image width and height, px


class ProcessRequest(Settings):
    doc_id: str
    step: str | None = None  # APE-7: show this step instead of the result
    # a second computation of the same document at once (the snapshot of APE-5) runs as its
    # own job, so the two do not cancel each other
    job: str = ""
    # a quick preview: an image document is computed on a smaller image (draft_settings)
    draft: bool = False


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
    cover or mask them: what the preview moves while the couche is dragged."""

    uid: str
    layers: list[LayerGeometry]


class ProcessResult(BaseModel):
    sheet: tuple[float, float]
    placement: Placement | None
    image: ImageView | None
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
    doc_id: str
    image: ImageParams
    count: int = Field(4, ge=1, le=12, description="GEN-12: colours besides the paper")


class ExportRequest(ProcessRequest):
    split_layers: bool = False
    thumbnail: str | None = None  # data URL of the preview, PNG, for the notebook (PRJ-4)


class NoteRequest(BaseModel):
    note: str


class NewSketchRequest(BaseModel):
    name: str = Field(min_length=1)
    profile_id: str | None = None
    shader: bool = False  # start from the shader template rather than a blank sheet
    composition: bool = False  # CMP-1: a sketch that draws nothing, for couches only


class EffectCatalogue(BaseModel):
    effects: list[EffectSpec]
    modifiers: list[EffectSpec]
    examples: list[Example]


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
    has_image: bool
    image_size: tuple[int, int] | None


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


def _json(model: BaseModel) -> Response:
    """The model as JSON, serialised once, without FastAPI validating it again: a dense
    drawing's response holds a million numbers."""
    return Response(model.model_dump_json(), media_type="application/json")


def _ghosts(parts: Parts, transform: Transform, tick: Tick = no_tick) -> list[CoucheGhost]:
    """CMP-8: each couche's lines placed, simplified, and thinned past GHOST_POINTS."""
    out = []
    ticks: Tick = lambda _stage, _fraction: tick("Statistiques", 0.8)  # noqa: E731
    for uid, layers in parts.items():
        placed = {
            k: simplify_many([ln * transform.k + transform.t for ln in v], GHOST_TOLERANCE, ticks)
            for k, v in layers.items()
        }
        count = sum(len(ln) for v in placed.values() for ln in v)
        every = max(1, -(-count // GHOST_POINTS))
        geometry = [
            LayerGeometry.model_construct(id=k, name="", lines=_flat(v[::every], 2))
            for k, v in placed.items()
        ]
        out.append(CoucheGhost.model_construct(uid=uid, layers=geometry))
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


def make_document(name: str, data: bytes, sheet_height: float) -> Document:
    """Read an imported file; raises HTTPException with a readable message."""
    suffix = Path(name).suffix.lower()
    try:
        if suffix == ".svg":
            return Document(name, "svg", data, drawing=import_svg(data.decode("utf-8", "replace")))
        if suffix in (".gcode", ".nc", ".ngc", ".gc", ".tap", ".txt"):
            drawing = import_gcode(data.decode("utf-8", "replace"), sheet_height=sheet_height)
            return Document(name, "gcode", data, drawing=drawing)
        if suffix in IMAGE_SUFFIXES:
            image, transparent = load(data)
            return Document(name, "image", data, image=image, transparent=transparent)
        if suffix == ".py":
            return Document(name, "sketch", data)
    except Exception as exc:  # parser errors become a readable message
        raise HTTPException(422, f"Lecture impossible : {exc}") from exc
    raise HTTPException(415, f"Format non pris en charge : {suffix or name}")


def _import_result(doc_id: str, doc: Document) -> ImportResult:
    return ImportResult(
        doc_id=doc_id,
        name=doc.name,
        kind=doc.kind,
        layers=len(doc.drawing.layers) if doc.drawing else 1,
        bounds=doc.drawing.bounds() if doc.drawing else None,
        size=doc.image.size if doc.image else None,
    )


def create_app(
    store: ProfileStore | None = None,
    project_store: ProjectStore | None = None,
    preset_store: PresetStore | None = None,
    notebook: Notebook | None = None,
    sketch_store: SketchStore | None = None,
    sketch_thumbs: SketchThumbs | None = None,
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
    sessions: OrderedDict[str, Document] = OrderedDict()  # the most recently used last
    # the same file opened again (a reload, a project reopened) finds its document and its
    # caches: nothing is recomputed. A sketch is found by its file, read at each computation.
    by_content: dict[tuple[str, str, str], str] = {}
    sessions_lock = threading.Lock()
    jobs = Jobs()

    def session(doc_id: str) -> Document:
        with sessions_lock:
            doc = sessions.get(doc_id)
            if doc is None:
                raise HTTPException(404, "Document inconnu : réimportez le fichier.")
            sessions.move_to_end(doc_id)
            return doc

    def source(req: ProcessRequest, profile: MachineProfile, tick: Tick = no_tick) -> Source:
        doc = session(req.doc_id)
        image, couches = drafted(req)
        try:
            return doc.source(
                image,
                (profile.width, profile.height),
                tick,
                req.sketch,
                couches,
                lambda name: sketches.path(name).read_bytes(),
                req.cleanup,
            )
        except KeyError as exc:
            raise HTTPException(422, str(exc)) from exc
        except SketchError as exc:
            raise HTTPException(422, f"Sketch : {exc}") from exc

    def sheet_of(req: ProcessRequest) -> tuple[float, float]:
        profile = profiles.get(req.profile_id)
        return (profile.width, profile.height)

    def drafted(req: ProcessRequest) -> tuple[ImageParams, list[Couche] | None]:
        """The image settings and couches to compute: smaller for a quick preview, never for
        an export or its estimates (ARC-7)."""
        final = isinstance(req, ExportRequest | LiftTargetRequest)
        doc = session(req.doc_id)
        if req.draft and not final and doc.kind == "image":
            # the full result already known (a reload) costs less than a quick preview
            if doc.computed(req.image, req.composition, sheet_of(req), req.cleanup):
                return req.image, req.composition
            return draft_settings(req.image, image_couches(req.composition))
        return req.image, req.composition

    def clean(
        req: ProcessRequest, profile: MachineProfile, tick: Tick = no_tick
    ) -> tuple[Source, CleanupResult]:
        src = source(req, profile, tick)
        sheet = (profile.width, profile.height)
        return src, session(req.doc_id).cleaned(src, req.cleanup, sheet, tick)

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

    @app.get("/api/original/{doc_id}/{key}.jpg", include_in_schema=False)
    def original(doc_id: str, key: str) -> Response:
        jpeg = session(doc_id).original(key)
        if jpeg is None:
            raise HTTPException(404, "Image expirée : relancez le calcul.")
        return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})

    @app.get("/api/source/{doc_id}.jpg", include_in_schema=False)
    def source_image(
        doc_id: str, rotate: int = 0, mirror_x: bool = False, mirror_y: bool = False
    ) -> Response:
        """ENT-5: the imported image turned and mirrored but not cropped, to crop it on."""
        img = session(doc_id).image
        if img is None:
            raise HTTPException(404, "Pas d'image.")
        params = ImageParams(rotate=rotate, mirror_x=mirror_x, mirror_y=mirror_y, resolution=1600)
        jpeg = to_jpeg(frame(img, params))
        return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})

    @app.get("/api/image/{doc_id}/{key}.png", include_in_schema=False)
    def image(doc_id: str, key: str) -> Response:
        png = session(doc_id).png(key)
        if png is None:
            raise HTTPException(404, "Image expirée : relancez le calcul.")
        return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=3600"})

    @app.post("/api/palette")
    def palette(req: PaletteRequest) -> list[str]:
        doc = session(req.doc_id)
        if doc.image is None:
            raise HTTPException(422, "La séparation des couleurs demande une image.")
        return doc.palette(req.image, req.count)

    @app.get("/api/profiles")
    def list_profiles() -> list[MachineProfile]:
        return profiles.all()

    @app.put("/api/profiles")
    def save_profile(profile: MachineProfile) -> list[MachineProfile]:
        return profiles.save(profile)

    @app.delete("/api/profiles/{profile_id}")
    def delete_profile(profile_id: str) -> list[MachineProfile]:
        return profiles.delete(profile_id)

    @app.post("/api/import")
    async def import_file(file: UploadFile, profile_id: str | None = None) -> ImportResult:
        name = file.filename or "dessin"
        data = await file.read()
        doc = make_document(name, data, profiles.get(profile_id).height)
        if doc.kind == "sketch":  # GNR-2: it joins the sketches folder, where it is edited
            doc.path = sketches.create(name, data.decode("utf-8", "replace"))
            doc.name = doc.path.name
        return register(doc)

    def same_sketch(doc: Document) -> str | None:
        """The open document of the same sketch file with the same attached image: its code
        is read again at each computation, so it serves the reopened one, caches included."""
        if doc.path is None:
            return None
        path = doc.path.resolve()
        for doc_id, other in sessions.items():
            if (
                other.kind == "sketch"
                and other.path is not None
                and other.path.resolve() == path
                and other.name == doc.name
                and other.image_file == doc.image_file
            ):
                return doc_id
        return None

    def register(doc: Document) -> ImportResult:
        key = (doc.kind, doc.name, hashlib.sha1(doc.data).hexdigest())
        freed: list[Document] = []
        with sessions_lock:
            found = same_sketch(doc) if doc.kind == "sketch" else by_content.get(key)
            if found is not None and found in sessions:
                sessions.move_to_end(found)
                return _import_result(found, sessions[found])
            doc_id = uuid.uuid4().hex
            sessions[doc_id] = doc
            if doc.kind != "sketch":
                by_content[key] = doc_id
            while len(sessions) > MAX_DOCUMENTS:
                old_id, old = sessions.popitem(last=False)
                for k in [k for k, v in by_content.items() if v == old_id]:
                    del by_content[k]
                freed.append(old)
        for old in freed:  # a computation still running on it keeps what it holds
            old.release()
        if freed or doc.kind == "image":  # its decoding buffers are free now
            give_back()
        return _import_result(doc_id, doc)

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
        return EffectCatalogue(
            effects=effect_specs() + own, modifiers=modifier_specs(), examples=EXAMPLES
        )

    @app.post("/api/sketches")
    def new_sketch(req: NewSketchRequest) -> ImportResult:
        """ENT-4: a new sketch on a blank sheet, opened at once."""
        template = (
            COMPOSITION_TEMPLATE if req.composition else SHADER_TEMPLATE if req.shader else TEMPLATE
        )
        path = sketches.create(req.name, template)
        return register(Document(path.name, "sketch", path.read_bytes(), path=path))

    @app.post("/api/sketches/{name}/open")
    def open_sketch(name: str) -> ImportResult:
        try:
            path = sketches.path(name)
        except KeyError as exc:
            raise HTTPException(404, "Sketch introuvable.") from exc
        return register(Document(path.name, "sketch", path.read_bytes(), path=path))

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
            has_image=doc.image is not None,
            image_size=doc.image.size if doc.image else None,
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

    @app.post("/api/sketch/{doc_id}/image")
    async def set_sketch_image(doc_id: str, file: UploadFile) -> SketchInfo:
        """GNR-4: the image the sketch reads with sheet.gray."""
        doc = sketch_doc(doc_id)
        data = await file.read()
        try:
            image = load_image(data)
        except Exception as exc:
            raise HTTPException(422, f"Image illisible : {exc}") from exc
        doc.set_image(image, (file.filename or "image.png", data))
        return sketch_info(doc)

    @app.delete("/api/sketch/{doc_id}/image")
    def drop_sketch_image(doc_id: str) -> SketchInfo:
        doc = sketch_doc(doc_id)
        doc.set_image(None, None)
        return sketch_info(doc)

    @app.get("/api/projects")
    def list_projects() -> list[ProjectInfo]:
        return projects.all()

    @app.post("/api/projects")
    def save_project(req: SaveProjectRequest) -> ProjectInfo:
        """Creates a project (no slug) or saves an existing one; the interface saves the open
        document this way after each pause in the settings."""
        doc = session(req.doc_id)
        data = doc.code() if doc.kind == "sketch" else doc.data
        followed = None  # the sketch of the sketches folder the document follows
        in_folder = doc.path is not None and doc.path.parent.resolve() == sketches.root.resolve()
        if doc.kind == "sketch" and doc.path is not None and in_folder:
            followed = doc.path.name
        thumbnail = _png(req.thumbnail)
        attached = doc.image_file if doc.kind == "sketch" else None
        try:
            if req.slug:
                return projects.update(
                    req.slug, doc.name, data, req.settings, thumbnail, followed, attached
                )
            return projects.create(
                req.name, doc.name, data, req.settings, thumbnail, followed, attached
            )
        except (KeyError, OSError, ValueError) as exc:
            raise HTTPException(404, f"Enregistrement impossible : {exc}") from exc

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
            project, data = projects.load(slug)
        except (KeyError, OSError, ValueError) as exc:
            raise HTTPException(404, f"Projet illisible : {exc}") from exc
        height = profiles.get(project.settings.profile_id).height
        doc = make_document(project.input, data, height)
        if doc.kind == "sketch":  # GNR-2: the file followed is the sketch of the folder,
            doc.path = projects.input_path(slug)  # or else the project's copy
            if project.sketch:
                try:
                    doc.path = sketches.path(project.sketch)
                    doc.name = doc.path.name
                    doc.data = doc.path.read_bytes()
                except (KeyError, OSError):
                    pass
            attached = projects.attached_image(slug)
            if attached is not None:  # GNR-4: the image the sketch was given comes back
                with contextlib.suppress(Exception):  # a damaged copy: the sketch opens without
                    doc.set_image(load_image(attached[1]), attached)
        return OpenedProject(document=register(doc), settings=project.settings, name=project.name)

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
            return _json(_process(req, job.tick))
        except STOPPED as exc:
            raise HTTPException(409, "Calcul annulé.") from exc
        finally:
            jobs.finish(key, job)

    def _process(req: ProcessRequest, tick: Tick) -> ProcessResult:
        profile = profiles.get(req.profile_id)
        sheet = (profile.width, profile.height)
        draft = drafted(req)[0] is not req.image  # decided before the computation fills the cache
        src, result = clean(req, profile, tick)
        tick("Statistiques", None)
        # "before" is the input cut at its frame and placed, on the same scale as "after",
        # so lengths compare; what it has past the sheet is what the sheet's edge cuts (PLA-3)
        placed = result.placed
        bounds = placed.bounds()  # the drawing, before the cut at the sheet's edge
        view = None
        image_rect = src.image_rect or src.frame
        if src.image_key and image_rect:
            view = ImageView(
                url=f"/api/image/{req.doc_id}/{src.image_key}.png",
                original_url=f"/api/original/{req.doc_id}/{src.image_key}.jpg",
                rect=result.transform.frame(image_rect),
                angle=result.transform.angle,
            )
        frame_used = src.frame or src.drawing.bounds()
        info = placement_info(frame_used, result.transform) if frame_used else None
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
        removed_geometry = _geometry(removed)
        tick("Statistiques", 0.6)
        joined_geometry = _geometry(joined)
        steps = [_step_summary(st) for st in result.steps]
        tick("Statistiques", 0.8)
        ghosts = _ghosts(src.couches, result.transform, tick)
        tick("Statistiques", 1.0)
        return ProcessResult(
            sheet=sheet,
            placement=None if info is None else Placement(**vars(info)),
            image=view,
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
            scale=(result.transform.k.real, result.transform.k.imag),
            warnings=result.warnings,
        )

    @app.post("/api/variant", response_model=VariantResult)
    def variant(req: ProcessRequest, grid: str = "") -> Response:
        """APE-8: one cell of the variants grid. The grid asks for its cells one by one;
        a new grid cancels the cell of an older one still running. `grid` names the grid,
        so that closing it cancels its own cell and never a newer grid's."""
        session(req.doc_id)
        req = req.model_copy(update={"draft": True})  # a thumbnail: a quick preview is enough
        key = "variants:" + req.doc_id
        job = jobs.start(key, grid)
        try:
            profile = profiles.get(req.profile_id)
            drawing = clean(req, profile, job.tick)[1].drawing
            thin = [
                replace(la, lines=simplify_many(la.lines, VARIANT_TOLERANCE))
                for la in drawing.layers
            ]
            return _json(
                VariantResult(
                    sheet=(profile.width, profile.height),
                    layers=_geometry(thin),
                    total=compute_stats(drawing, profile).total,
                )
            )
        except STOPPED as exc:
            raise HTTPException(409, "Calcul annulé.") from exc
        finally:
            jobs.finish(key, job)

    @app.post("/api/lift-target")
    def lift_target(req: LiftTargetRequest) -> LiftTargetResult:
        profile = profiles.get(req.profile_id)
        src = source(req, profile)
        return suggest(
            src.drawing, req.cleanup, (profile.width, profile.height), req.target, src.frame
        )

    def gcode_files(
        req: ExportRequest, profile: MachineProfile
    ) -> tuple[Drawing, list[str], list[GcodeIssue]]:
        drawing = clean(req, profile)[1].drawing
        groups = [[la] for la in drawing.layers] if req.split_layers else [drawing.layers]
        files = [write_gcode(group, profile) for group in groups]
        issues = [issue for text in files for issue in validate_gcode(text, profile)]
        return drawing, files, issues

    @app.post("/api/export/check")
    def export_check(req: ExportRequest) -> ExportCheck:
        """The export checklist asks the validator before the user exports; the export
        itself validates again and stays the gate (EXP-5)."""
        session(req.doc_id)
        drawing, _, issues = gcode_files(req, profiles.get(req.profile_id))
        return ExportCheck(issues=issues[:MAX_ISSUES], total=len(issues), empty=_empty(drawing))

    @app.post("/api/export/gcode", responses={422: {"model": ExportRefused}})
    def export_gcode(req: ExportRequest) -> Response:
        s = session(req.doc_id)
        profile = profiles.get(req.profile_id)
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
        profile = profiles.get(req.profile_id)
        drawing = clean(req, profile)[1].drawing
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
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def frontend(path: str) -> FileResponse:
            file = (FRONTEND_DIST / path).resolve()
            if path and file.is_file() and file.is_relative_to(FRONTEND_DIST):
                return FileResponse(file)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app
