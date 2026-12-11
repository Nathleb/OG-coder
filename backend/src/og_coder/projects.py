"""Projects (PRJ-1, PRJ-5) and presets (PRJ-2).

A project is a readable folder: `project.json` with every setting, a copy of
the input file and a thumbnail of the preview. Presets are named settings,
some shipped with the app, the others saved by the user next to the profiles.
"""

from __future__ import annotations

import getpass
import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator

from .cleanup import CleanupParams
from .documents import GeneratorChoice, LayerSettings
from .image import ImageParams
from .profiles import config_dir

PROJECT_FILE = "project.json"
THUMBNAIL = "apercu.png"


def _layers_from_generator(data: Any) -> Any:
    """Settings saved before layers held a single `generator`: it becomes one layer."""
    if isinstance(data, dict) and "generator" in data and "layers" not in data:
        data = dict(data)
        data["layers"] = [{"generators": [data.pop("generator")]}]
    return data


class Settings(BaseModel):
    """Everything that recomputes a document."""

    profile_id: str | None = None
    cleanup: CleanupParams = Field(default_factory=CleanupParams)
    image: ImageParams = Field(default_factory=ImageParams)
    layers: list[LayerSettings] = Field(default_factory=lambda: [LayerSettings()])

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        return _layers_from_generator(data)


class ProjectFile(BaseModel):
    version: int = 1
    name: str
    input: str  # file name of the input copy, in the project folder
    settings: Settings
    created: str
    updated: str


class ProjectInfo(BaseModel):
    slug: str
    name: str
    input: str
    updated: str
    thumbnail: bool


def projects_dir() -> Path:
    """`OG_CODER_PROJECTS_DIR`, else Documents/OG-coder on Windows (seen from WSL), else home."""
    env = os.environ.get("OG_CODER_PROJECTS_DIR")
    if env:
        return Path(env)
    documents = Path("/mnt/c/Users") / getpass.getuser() / "Documents"
    if documents.is_dir():
        return documents / "OG-coder"
    return Path.home() / "OG-coder-projets"


def slugify(name: str) -> str:
    slug = re.sub(r"[^\w-]+", "-", name.strip().lower()).strip("-")
    return slug or "projet"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class ProjectStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or projects_dir()

    def _folder(self, slug: str) -> Path:
        folder = (self.root / slug).resolve()
        if not folder.is_relative_to(self.root.resolve()):
            raise KeyError(slug)
        return folder

    def save(
        self,
        name: str,
        input_name: str,
        data: bytes,
        settings: Settings,
        thumbnail: bytes | None,
    ) -> ProjectInfo:
        slug = slugify(name)
        folder = self._folder(slug)
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / PROJECT_FILE
        created = _now()
        if path.exists():
            old = ProjectFile.model_validate_json(path.read_text(encoding="utf-8"))
            created = old.created
            if old.input != Path(input_name).name:
                (folder / old.input).unlink(missing_ok=True)
        input_file = Path(input_name).name
        (folder / input_file).write_bytes(data)
        project = ProjectFile(
            name=name, input=input_file, settings=settings, created=created, updated=_now()
        )
        path.write_text(project.model_dump_json(indent=2), encoding="utf-8")
        if thumbnail:
            (folder / THUMBNAIL).write_bytes(thumbnail)
        return self._info(slug, project)

    def all(self) -> list[ProjectInfo]:
        if not self.root.is_dir():
            return []
        infos = []
        for path in self.root.glob(f"*/{PROJECT_FILE}"):
            try:
                project = ProjectFile.model_validate_json(path.read_text(encoding="utf-8"))
            except ValueError:
                continue  # not a project of ours, or damaged: leave it alone
            infos.append(self._info(path.parent.name, project))
        return sorted(infos, key=lambda p: p.updated, reverse=True)

    def load(self, slug: str) -> tuple[ProjectFile, bytes]:
        folder = self._folder(slug)
        project = ProjectFile.model_validate_json(
            (folder / PROJECT_FILE).read_text(encoding="utf-8")
        )
        return project, (folder / project.input).read_bytes()

    def thumbnail(self, slug: str) -> bytes | None:
        path = self._folder(slug) / THUMBNAIL
        return path.read_bytes() if path.is_file() else None

    def _info(self, slug: str, project: ProjectFile) -> ProjectInfo:
        return ProjectInfo(
            slug=slug,
            name=project.name,
            input=project.input,
            updated=project.updated,
            thumbnail=(self.root / slug / THUMBNAIL).is_file(),
        )


class Preset(BaseModel):
    name: str
    builtin: bool = False
    cleanup: CleanupParams
    image: ImageParams
    layers: list[LayerSettings]

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        return _layers_from_generator(data)


def _builtin(
    name: str,
    generators: list[GeneratorChoice],
    image: ImageParams,
    cleanup: CleanupParams,
) -> Preset:
    layers = [LayerSettings(generators=generators)]
    return Preset(name=name, builtin=True, cleanup=cleanup, image=image, layers=layers)


BUILTIN_PRESETS = [
    _builtin(
        "Ancienne chaîne (magick, autotrace, vpype)",
        [GeneratorChoice(id="centerline", params={"threshold": 55, "specks": 0, "spurs": 0})],
        ImageParams(resolution=1500),
        CleanupParams(fit=True, margin=15, min_length=0.5, merge_tolerance=0.2),
    ),
    _builtin(
        "Ligne centrale nettoyée",
        [GeneratorChoice(id="centerline", params={"threshold": 55, "specks": 20, "spurs": 20})],
        ImageParams(resolution=1500, blur=1),
        CleanupParams(
            fit=True, margin=15, group_tolerance=0.3, min_length=0.5, merge_tolerance=0.2
        ),
    ),
    _builtin(
        "Contours de silhouette",
        [GeneratorChoice(id="contours", params={"threshold": 50, "specks": 50})],
        ImageParams(resolution=1000, blur=2),
        CleanupParams(fit=True, margin=15, smooth=1, simplify=0.05, min_length=1),
    ),
]


class PresetStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_dir() / "presets.json"

    def user(self) -> list[Preset]:
        if not self.path.exists():
            return []
        return [Preset.model_validate(p) for p in json.loads(self.path.read_text("utf-8"))]

    def all(self) -> list[Preset]:
        return BUILTIN_PRESETS + self.user()

    def save(self, preset: Preset) -> list[Preset]:
        if any(p.name == preset.name for p in BUILTIN_PRESETS):
            raise ValueError("Ce nom est celui d'un préréglage fourni.")
        presets = [p for p in self.user() if p.name != preset.name]
        presets.append(preset.model_copy(update={"builtin": False}))
        self._write(presets)
        return self.all()

    def delete(self, name: str) -> list[Preset]:
        self._write([p for p in self.user() if p.name != name])
        return self.all()

    def _write(self, presets: list[Preset]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = [p.model_dump() for p in presets]
        self.path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), "utf-8")
