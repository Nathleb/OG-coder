"""Projects (PRJ-1, PRJ-5) and presets (PRJ-2).

A project is a readable folder: `project.json` with every setting, a copy of
the input file (`entree.<ext>`, so no input name can clash with the thumbnail or
the attached image) and a thumbnail of the preview. Presets are named settings of an
image, saved by the user next to the profiles.

An image saved with layers (before CMP-7) is converted when read: each layer becomes a
Gris tracé couche of the image, in mode draw, in the same order, on its own output layer
with the same id and name, its pen kept.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .cleanup import CleanupParams
from .compose import Couche, image_couche
from .documents import Pen
from .folders import projects_dir, slugify
from .generators import GeneratorChoice, ParamValue
from .image import IMAGE_SUFFIXES, ImageParams
from .profiles import config_dir
from .traces import Trace

PROJECT_FILE = "project.json"
THUMBNAIL = "apercu.png"
ATTACHED_IMAGE = "image_jointe"  # the image attached to a sketch, with its own suffix
INPUT_COPY = "entree"  # the copy of the input, with the input's suffix


class LegacyLayer(BaseModel):
    """A layer of an image saved before CMP-7: a zone of grey, a colour and techniques."""

    name: str = "Calque 1"
    darker_than: float = Field(100.0, ge=0, le=100)
    lighter_than: float = Field(0.0, ge=0, le=100)
    color: str | None = Field(None, pattern=r"^#[0-9a-fA-F]{6}$")
    generators: list[GeneratorChoice] = Field(default_factory=lambda: [GeneratorChoice()])
    pen: Pen | None = None
    hidden: bool = False


def _legacy_layers(data: dict[str, Any]) -> list[Any]:
    """The layers of saved settings; before layers, a single `generator` was one layer."""
    if "layers" in data:
        return list(data["layers"] or [])
    if "generator" in data:
        return [{"generators": [data["generator"]]}]
    return [{}]


def image_composition(data: Any) -> Any:
    """CMP-7: settings of an image saved with layers get a couche per layer, in mode draw,
    in the same order, each on its own output layer (the layer's position from 1, its name)
    with its pen (STY-2) and visibility (APE-3) under that id."""
    if not isinstance(data, dict) or data.get("composition") is not None:
        return data
    data = dict(data)
    layers = [LegacyLayer.model_validate(la) for la in _legacy_layers(data)]
    data.pop("layers", None)
    data.pop("generator", None)
    couches, pens = [], {}
    for i, layer in enumerate(layers, start=1):
        trace = Trace(
            darker_than=layer.darker_than,
            lighter_than=layer.lighter_than,
            color=layer.color,
            generators=layer.generators,
        )
        couches.append(image_couche(f"calque-{i}", layer.name, i, trace).model_dump())
        pen = (layer.pen or Pen()).model_copy(update={"hidden": layer.hidden})
        if pen != Pen():
            pens[i] = pen.model_dump()
    data["composition"] = couches
    data["pens"] = {**pens, **(data.get("pens") or {})}
    return data


class Settings(BaseModel):
    """Everything that recomputes a document."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    profile_id: str | None = None
    cleanup: CleanupParams = Field(default_factory=CleanupParams)
    image: ImageParams = Field(default_factory=ImageParams)
    sketch: dict[str, ParamValue] = Field(
        default_factory=dict, description="GNR-3: sketch parameter values and the seed"
    )
    composition: list[Couche] | None = Field(
        None,
        description="CMP-1, CMP-7: the couches of a sketch or an image; None draws the sketch "
        "alone, or the image's one Gris tracé couche",
    )
    pens: dict[int, Pen] = Field(
        default_factory=dict, description="STY-2, APE-3: the pen of each output layer, by id"
    )


class ProjectFile(BaseModel):
    version: int = 1
    name: str
    input: str  # the input's own file name: the document's name when reopened
    # the input copy in the project folder; None in older projects, whose copy is `input`
    input_file: str | None = None
    settings: Settings
    created: str
    updated: str
    # a sketch project follows this file of the sketches folder when it still exists; the
    # input copy is then a backup (older sketch projects follow their own copy)
    sketch: str | None = None
    # the image attached to a sketch (GNR-4), a file of the project folder
    sketch_image: str | None = None

    @property
    def stored(self) -> str:
        """The file name of the input copy, in the project folder."""
        return self.input_file or self.input

    @model_validator(mode="before")
    @classmethod
    def _image_layers(cls, data: Any) -> Any:
        """CMP-7: an image project saved with layers gets its couches."""
        if isinstance(data, dict) and Path(str(data.get("input", ""))).suffix.lower() in (
            IMAGE_SUFFIXES
        ):
            data = {**data, "settings": image_composition(data.get("settings") or {})}
        return data


class ProjectInfo(BaseModel):
    slug: str
    name: str
    input: str
    updated: str
    thumbnail: bool
    sketch: str | None = None


def _copy_name(input_name: str) -> str:
    return INPUT_COPY + Path(input_name).suffix.lower()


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

    def _taken(self) -> set[str]:
        """Folder names in use, compared without case (the Windows folder ignores it)."""
        if not self.root.is_dir():
            return set()
        return {p.name.lower() for p in self.root.iterdir()}

    def create(
        self,
        name: str,
        input_name: str,
        data: bytes,
        settings: Settings,
        thumbnail: bytes | None,
        sketch: str | None = None,
        image: tuple[str, bytes] | None = None,
    ) -> ProjectInfo:
        """A new project; its name and folder get a number when already used."""
        taken = self._taken()
        names = {p.name.lower() for p in self.all()}
        base = name.strip() or "Projet"
        name, n = base, 1
        while name.lower() in names or slugify(base, n).lower() in taken:
            n += 1
            name = f"{base} {n}"
        slug = slugify(base, n)
        self._folder(slug).mkdir(parents=True)
        return self._write(slug, name, input_name, data, settings, thumbnail, sketch, _now(), image)

    def update(
        self,
        slug: str,
        input_name: str,
        data: bytes,
        settings: Settings,
        thumbnail: bytes | None,
        sketch: str | None = None,
        image: tuple[str, bytes] | None = None,
    ) -> ProjectInfo:
        """Saves the settings and the input of an existing project, keeping its name."""
        old, _ = self.load_file(slug)
        folder = self._folder(slug)
        if old.stored != _copy_name(input_name):
            (folder / old.stored).unlink(missing_ok=True)
        if old.sketch_image and image is None:
            (folder / old.sketch_image).unlink(missing_ok=True)
        return self._write(
            slug, old.name, input_name, data, settings, thumbnail, sketch, old.created, image
        )

    def rename(self, slug: str, name: str) -> ProjectInfo:
        """A new name; the folder follows it when the new folder name is free."""
        project, _ = self.load_file(slug)
        project.name = name.strip() or project.name
        new_slug = slugify(project.name)
        if new_slug.lower() != slug.lower() and new_slug.lower() not in self._taken():
            try:
                self._folder(slug).rename(self._folder(new_slug))
                slug = new_slug
            except OSError:
                pass  # a file in use: the name changes, the folder stays
        project.updated = _now()
        (self._folder(slug) / PROJECT_FILE).write_text(
            project.model_dump_json(indent=2), encoding="utf-8"
        )
        return self._info(slug, project)

    def delete(self, slug: str) -> None:
        folder = self._folder(slug)
        if not (folder / PROJECT_FILE).is_file():
            raise KeyError(slug)  # only a folder of ours is removed
        shutil.rmtree(folder)

    def _write(
        self,
        slug: str,
        name: str,
        input_name: str,
        data: bytes,
        settings: Settings,
        thumbnail: bytes | None,
        sketch: str | None,
        created: str,
        image: tuple[str, bytes] | None = None,
    ) -> ProjectInfo:
        folder = self._folder(slug)
        copy = _copy_name(input_name)
        (folder / copy).write_bytes(data)
        image_file = None
        if image is not None:
            image_file = ATTACHED_IMAGE + (Path(image[0]).suffix.lower() or ".png")
            for old in folder.glob(ATTACHED_IMAGE + ".*"):
                if old.name != image_file:
                    old.unlink(missing_ok=True)
            target = folder / image_file
            if not target.is_file() or target.read_bytes() != image[1]:  # saved at each pause
                target.write_bytes(image[1])
        project = ProjectFile(
            name=name,
            input=Path(input_name).name,
            input_file=copy,
            settings=settings,
            created=created,
            updated=_now(),
            sketch=sketch,
            sketch_image=image_file,
        )
        (folder / PROJECT_FILE).write_text(project.model_dump_json(indent=2), encoding="utf-8")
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

    def load_file(self, slug: str) -> tuple[ProjectFile, Path]:
        folder = self._folder(slug)
        project = ProjectFile.model_validate_json(
            (folder / PROJECT_FILE).read_text(encoding="utf-8")
        )
        return project, folder

    def load(self, slug: str) -> tuple[ProjectFile, bytes]:
        project, folder = self.load_file(slug)
        return project, (folder / project.stored).read_bytes()

    def input_path(self, slug: str) -> Path:
        """The input copy on disk: a sketch is read from there (GNR-2)."""
        project, _ = self.load(slug)
        return self._folder(slug) / project.stored

    def attached_image(self, slug: str) -> tuple[str, bytes] | None:
        """The image attached to a sketch project, if any (GNR-4)."""
        project, folder = self.load_file(slug)
        if not project.sketch_image or not (folder / project.sketch_image).is_file():
            return None
        return project.sketch_image, (folder / project.sketch_image).read_bytes()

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
            sketch=project.sketch,
        )


class Preset(BaseModel):
    """PRJ-2: the user's own named settings of an image; none is shipped."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    name: str
    cleanup: CleanupParams
    image: ImageParams
    composition: list[Couche]  # CMP-7: the couches of the image
    pens: dict[int, Pen] = Field(default_factory=dict)  # STY-2: their pens, by layer id

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        """A preset saved with layers gets their couches (CMP-7)."""
        return image_composition(data)


class PresetStore:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_dir() / "presets.json"

    def user(self) -> list[Preset]:
        if not self.path.exists():
            return []
        return [Preset.model_validate(p) for p in json.loads(self.path.read_text("utf-8"))]

    def all(self) -> list[Preset]:
        return self.user()

    def save(self, preset: Preset) -> list[Preset]:
        presets = [p for p in self.user() if p.name != preset.name]
        presets.append(preset)
        self._write(presets)
        return self.all()

    def delete(self, name: str) -> list[Preset]:
        self._write([p for p in self.user() if p.name != name])
        return self.all()

    def _write(self, presets: list[Preset]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = [p.model_dump() for p in presets]
        self.path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), "utf-8")
