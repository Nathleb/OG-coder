"""HTTP API (ARC-1). Documents live in memory: one user, one local session."""

from __future__ import annotations

import io
import re
import uuid
import zipfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from fastapi import FastAPI, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .cleanup import CleanupParams, place, run_cleanup
from .gcode import GcodeIssue, validate_gcode, write_gcode
from .importers import import_gcode, import_svg
from .lift_target import LiftTargetResult, suggest
from .model import Drawing, Layer
from .profiles import MachineProfile, ProfileStore
from .stats import Stats, compute_stats
from .svg_export import write_svg

FRONTEND_DIST = Path(__file__).resolve().parents[3] / "frontend" / "dist"
MAX_ISSUES = 50


@dataclass
class Session:
    name: str
    kind: str  # "svg" or "gcode"
    drawing: Drawing


class ImportResult(BaseModel):
    doc_id: str
    name: str
    kind: str
    layers: int
    bounds: tuple[float, float, float, float] | None


class ProcessRequest(BaseModel):
    doc_id: str
    profile_id: str | None = None
    cleanup: CleanupParams = Field(default_factory=CleanupParams)


class LayerGeometry(BaseModel):
    id: int
    name: str
    lines: list[list[float]]  # flat [x0, y0, x1, y1, ...] in mm, page space


class ProcessResult(BaseModel):
    sheet: tuple[float, float]
    bounds: tuple[float, float, float, float] | None  # x min, y min, x max, y max, machine mm
    before: Stats
    after: Stats
    layers: list[LayerGeometry]
    removed: list[LayerGeometry]


class LiftTargetRequest(ProcessRequest):
    target: int = Field(ge=0)


class ExportRequest(ProcessRequest):
    split_layers: bool = False


class ExportRefused(BaseModel):
    message: str
    issues: list[GcodeIssue]
    total: int


def _geometry(layers: list[Layer]) -> list[LayerGeometry]:
    return [
        LayerGeometry(
            id=la.id,
            name=la.name,
            lines=[
                np.round(np.column_stack([ln.real, ln.imag]).ravel(), 3).tolist()
                for ln in la.lines
                if len(ln) >= 2
            ],
        )
        for la in layers
    ]


def _machine_bounds(
    page: tuple[float, float, float, float], height: float
) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = page
    return (round(x0, 3), round(height - y1, 3), round(x1, 3), round(height - y0, 3))


def _safe_name(name: str) -> str:
    stem = Path(name).stem or "dessin"
    return re.sub(r"[^\w.-]+", "_", stem)


def create_app(store: ProfileStore | None = None) -> FastAPI:
    app = FastAPI(title="OG-coder")
    profiles = store or ProfileStore()
    sessions: dict[str, Session] = {}

    def session(doc_id: str) -> Session:
        if doc_id not in sessions:
            raise HTTPException(404, "Document inconnu : réimportez le fichier.")
        return sessions[doc_id]

    @app.get("/api/generators")
    def generators() -> list[dict[str, object]]:
        return []  # image generators arrive with lot 2 (GEN-1)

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
        text = (await file.read()).decode("utf-8", errors="replace")
        suffix = Path(name).suffix.lower()
        try:
            if suffix == ".svg":
                kind, drawing = "svg", import_svg(text)
            elif suffix in (".gcode", ".nc", ".ngc", ".gc", ".tap", ".txt"):
                kind = "gcode"
                drawing = import_gcode(text, sheet_height=profiles.get(profile_id).height)
            else:
                raise HTTPException(415, f"Format non pris en charge : {suffix or name}")
        except HTTPException:
            raise
        except Exception as exc:  # parser errors become a readable message
            raise HTTPException(422, f"Lecture impossible : {exc}") from exc
        doc_id = uuid.uuid4().hex
        sessions[doc_id] = Session(name, kind, drawing)
        return ImportResult(
            doc_id=doc_id,
            name=name,
            kind=kind,
            layers=len(drawing.layers),
            bounds=drawing.bounds(),
        )

    @app.post("/api/process")
    def process(req: ProcessRequest) -> ProcessResult:
        s = session(req.doc_id)
        profile = profiles.get(req.profile_id)
        sheet = (profile.width, profile.height)
        result = run_cleanup(s.drawing, req.cleanup, sheet)
        # "before" is the placed input, on the same scale as "after", so lengths compare
        placed = place(s.drawing, req.cleanup, sheet)
        bounds = result.drawing.bounds()
        return ProcessResult(
            sheet=sheet,
            bounds=None if bounds is None else _machine_bounds(bounds, profile.height),
            before=compute_stats(placed, profile),
            after=compute_stats(result.drawing, profile),
            layers=_geometry(result.drawing.layers),
            removed=_geometry(result.removed.layers),
        )

    @app.post("/api/lift-target")
    def lift_target(req: LiftTargetRequest) -> LiftTargetResult:
        s = session(req.doc_id)
        profile = profiles.get(req.profile_id)
        return suggest(s.drawing, req.cleanup, (profile.width, profile.height), req.target)

    @app.post("/api/export/gcode", responses={422: {"model": ExportRefused}})
    def export_gcode(req: ExportRequest) -> Response:
        s = session(req.doc_id)
        profile = profiles.get(req.profile_id)
        drawing = run_cleanup(s.drawing, req.cleanup, (profile.width, profile.height)).drawing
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
    def export_svg(req: ProcessRequest) -> Response:
        s = session(req.doc_id)
        profile = profiles.get(req.profile_id)
        sheet = (profile.width, profile.height)
        drawing = run_cleanup(s.drawing, req.cleanup, sheet).drawing
        return Response(
            write_svg(drawing, sheet),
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
