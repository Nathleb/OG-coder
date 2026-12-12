"""HTTP API (ARC-1). Documents live in memory: one user, one local session."""

from __future__ import annotations

import base64
import io
import re
import uuid
import zipfile
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Literal

import numpy as np
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .cleanup import CleanupResult, Step, place, run_cleanup
from .documents import Document, Source
from .gcode import GcodeIssue, validate_gcode, write_gcode
from .generators import GeneratorSpec
from .image import IMAGE_SUFFIXES, ImageParams, load_image
from .importers import import_gcode, import_svg
from .lift_target import LiftTargetResult, suggest
from .model import Drawing, Layer, Line, line_length
from .notebook import Notebook, NotebookEntry
from .profiles import MachineProfile, ProfileStore
from .progress import Cancelled, Jobs, Progress, Tick, no_tick
from .projects import Preset, PresetStore, ProjectInfo, ProjectStore, Settings
from .stats import SMALL_LINE_MM, Stats, compute_stats
from .svg_export import write_svg
from .techniques import GENERATORS

FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"
MAX_ISSUES = 50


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


class LayerGeometry(BaseModel):
    id: int
    name: str
    color: str | None = None  # GEN-12
    lines: list[list[float]]  # flat [x0, y0, x1, y1, ...] in mm, page space


class ImageView(BaseModel):
    url: str  # preprocessed grey image, PNG
    original_url: str  # the imported image with the same framing, JPEG (PRE-6)
    rect: tuple[float, float, float, float]  # x0, y0, x1, y1 on the page, mm


class StepSummary(BaseModel):
    id: str
    label: str
    traces: int
    small: int  # lines shorter than SMALL_LINE_MM
    draw_length: float
    removed: int  # lines or pieces this step deleted
    joined: int  # output lines this step made by joining others


class ProcessResult(BaseModel):
    sheet: tuple[float, float]
    image: ImageView | None
    bounds: tuple[float, float, float, float] | None  # x min, y min, x max, y max, machine mm
    before: Stats
    after: Stats
    layers: list[LayerGeometry]
    removed: list[LayerGeometry]
    joined: list[LayerGeometry]  # lines the shown step made by joining others
    steps: list[StepSummary]
    step: str  # the step shown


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


class SaveProjectRequest(BaseModel):
    doc_id: str
    name: str = Field(min_length=1)
    settings: Settings
    thumbnail: str | None = None  # data URL of the preview, PNG


class OpenedProject(BaseModel):
    document: ImportResult
    settings: Settings
    name: str


class ExportRefused(BaseModel):
    message: str
    issues: list[GcodeIssue]
    total: int


def _geometry(layers: list[Layer]) -> list[LayerGeometry]:
    return [
        LayerGeometry(
            id=la.id,
            name=la.name,
            color=la.color,
            lines=[
                np.round(np.column_stack([ln.real, ln.imag]).ravel(), 3).tolist()
                for ln in la.lines
                if len(ln) >= 2
            ],
        )
        for la in layers
    ]


def _step_summary(step: Step) -> StepSummary:
    lengths = [line_length(ln) for lines in step.lines for ln in lines if len(ln) >= 2]
    return StepSummary(
        id=step.id,
        label=step.label,
        traces=len(lengths),
        small=sum(v < SMALL_LINE_MM for v in lengths),
        draw_length=sum(lengths),
        removed=sum(len(r) for r in step.removed),
        joined=sum(len(j) for j in step.joined),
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
    stem = Path(name).stem or "dessin"
    return re.sub(r"[^\w.-]+", "_", stem)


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
            return Document(name, "image", data, image=load_image(data))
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
) -> FastAPI:
    app = FastAPI(title="OG-coder")
    profiles = store or ProfileStore()
    projects = project_store or ProjectStore()
    presets = preset_store or PresetStore()
    carnet = notebook or Notebook()
    sessions: dict[str, Document] = {}
    jobs = Jobs()

    def session(doc_id: str) -> Document:
        if doc_id not in sessions:
            raise HTTPException(404, "Document inconnu : réimportez le fichier.")
        return sessions[doc_id]

    def source(req: ProcessRequest, profile: MachineProfile, tick: Tick = no_tick) -> Source:
        try:
            return session(req.doc_id).source(
                req.image, req.layers, (profile.width, profile.height), tick
            )
        except KeyError as exc:
            raise HTTPException(422, str(exc)) from exc

    def clean(
        req: ProcessRequest, profile: MachineProfile, tick: Tick = no_tick
    ) -> tuple[Source, CleanupResult]:
        src = source(req, profile, tick)
        sheet = (profile.width, profile.height)
        return src, run_cleanup(src.drawing, req.cleanup, sheet, src.frame, tick)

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

    @app.get("/api/generators")
    def generators() -> list[GeneratorSpec]:
        return [g.spec for g in GENERATORS.values()]

    @app.get("/api/original/{doc_id}/{key}.jpg", include_in_schema=False)
    def original(doc_id: str, key: str) -> Response:
        jpeg = session(doc_id).original(key)
        if jpeg is None:
            raise HTTPException(404, "Image expirée : relancez le calcul.")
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
        doc = make_document(name, await file.read(), profiles.get(profile_id).height)
        doc_id = uuid.uuid4().hex
        sessions[doc_id] = doc
        return _import_result(doc_id, doc)

    @app.get("/api/projects")
    def list_projects() -> list[ProjectInfo]:
        return projects.all()

    @app.post("/api/projects")
    def save_project(req: SaveProjectRequest) -> ProjectInfo:
        doc = session(req.doc_id)
        return projects.save(req.name, doc.name, doc.data, req.settings, _png(req.thumbnail))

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
        doc_id = uuid.uuid4().hex
        sessions[doc_id] = doc
        return OpenedProject(
            document=_import_result(doc_id, doc), settings=project.settings, name=project.name
        )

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

    @app.post("/api/process")
    def process(req: ProcessRequest) -> ProcessResult:
        session(req.doc_id)
        job = jobs.start(req.doc_id)  # cancels the previous computation of this document
        try:
            return _process(req, job.tick)
        except Cancelled as exc:
            raise HTTPException(409, "Calcul annulé.") from exc
        finally:
            jobs.finish(req.doc_id, job)

    def _process(req: ProcessRequest, tick: Tick) -> ProcessResult:
        profile = profiles.get(req.profile_id)
        sheet = (profile.width, profile.height)
        src, result = clean(req, profile, tick)
        tick("Statistiques", None)
        # "before" is the placed input, on the same scale as "after", so lengths compare
        placed, _ = place(src.drawing, req.cleanup, sheet, src.frame)
        bounds = result.drawing.bounds()
        view = None
        if src.image_key and src.frame:
            view = ImageView(
                url=f"/api/image/{req.doc_id}/{src.image_key}.png",
                original_url=f"/api/original/{req.doc_id}/{src.image_key}.jpg",
                rect=result.transform.frame(src.frame),
            )
        shown = next((st for st in result.steps if st.id == req.step), result.steps[-1])
        out_layers = result.drawing.layers
        if shown.id == "result":
            layers, removed, joined = out_layers, result.removed.layers, []
        else:
            layers = _step_layers(out_layers, shown.lines)
            removed = _step_layers(out_layers, shown.removed)
            joined = _step_layers(out_layers, shown.joined)
        return ProcessResult(
            sheet=sheet,
            image=view,
            bounds=None if bounds is None else _machine_bounds(bounds, profile.height),
            before=compute_stats(placed, profile),
            after=compute_stats(result.drawing, profile),
            layers=_geometry(layers),
            removed=_geometry(removed),
            joined=_geometry(joined),
            steps=[_step_summary(st) for st in result.steps],
            step=shown.id,
        )

    @app.post("/api/lift-target")
    def lift_target(req: LiftTargetRequest) -> LiftTargetResult:
        profile = profiles.get(req.profile_id)
        src = source(req, profile)
        return suggest(
            src.drawing, req.cleanup, (profile.width, profile.height), req.target, src.frame
        )

    @app.post("/api/export/gcode", responses={422: {"model": ExportRefused}})
    def export_gcode(req: ExportRequest) -> Response:
        s = session(req.doc_id)
        profile = profiles.get(req.profile_id)
        drawing = clean(req, profile)[1].drawing
        groups = [[la] for la in drawing.layers] if req.split_layers else [drawing.layers]
        files = [write_gcode(group, profile) for group in groups]
        issues = [issue for text in files for issue in validate_gcode(text, profile)]
        if issues:  # EXP-5: nothing is written when the validator refuses
            refused = ExportRefused(
                message="Export refusé : le G-code ne passe pas le validateur.",
                issues=issues[:MAX_ISSUES],
                total=len(issues),
            )
            return Response(refused.model_dump_json(), 422, media_type="application/json")
        record(req, s, profile, drawing, "gcode")
        stem = _safe_name(s.name)
        if len(files) == 1:
            return Response(
                files[0],
                media_type="text/plain",
                headers={"Content-Disposition": f'attachment; filename="{stem}.gcode"'},
            )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for layer, text in zip(drawing.layers, files, strict=True):
                zf.writestr(f"{stem}_{layer.id}_{_safe_name(layer.name)}.gcode", text)
        return Response(
            buf.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{stem}_calques.zip"'},
        )

    @app.post("/api/export/svg")
    def export_svg(req: ExportRequest) -> Response:
        s = session(req.doc_id)
        profile = profiles.get(req.profile_id)
        drawing = clean(req, profile)[1].drawing
        record(req, s, profile, drawing, "svg")
        return Response(
            write_svg(drawing, (profile.width, profile.height)),
            media_type="image/svg+xml",
            headers={"Content-Disposition": f'attachment; filename="{_safe_name(s.name)}_og.svg"'},
        )

    if FRONTEND_DIST.is_dir():
        app.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

        @app.get("/{path:path}", include_in_schema=False)
        def frontend(path: str) -> FileResponse:
            file = (FRONTEND_DIST / path).resolve()
            if path and file.is_file() and file.is_relative_to(FRONTEND_DIST):
                return FileResponse(file)
            return FileResponse(FRONTEND_DIST / "index.html")

    return app
