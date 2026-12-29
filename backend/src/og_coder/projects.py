"""Projects (PRJ-1, PRJ-5) and presets (PRJ-2).

A project is a readable folder: `project.json` with every setting, `fichiers/` with a copy of
each file its couches draw (images, SVG, G-code, merged couches), the code of a sketch project
(`entree.py`) and a thumbnail of the preview. Presets are named settings, saved by the user
next to the profiles.

Older settings are converted when read: the layers of an image become Gris tracé couches
(`image_composition`), and the one image of a document becomes the image of the couches that
read it (`shared_image`). `legacy.py` then binds an older project to its files.
"""

from __future__ import annotations

import json
import re
import shutil
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .assets import Asset
from .cleanup import CleanupParams
from .compose import (
    IMAGE_KEY,
    IMAGE_SOURCE,
    SELF,
    SKETCH_PREFIX,
    Couche,
    SheetImage,
    image_couche,
)
from .documents import Pen
from .effects import EFFECTS
from .folders import projects_dir, slugify
from .generators import GeneratorChoice, ParamValue
from .image import IMAGE_SUFFIXES
from .profiles import Paper, config_dir
from .traces import Trace

PROJECT_FILE = "project.json"
THUMBNAIL = "apercu.png"
FILES = "fichiers"  # the folder of the files of the couches
INPUT_COPY = "entree"  # the copy of a sketch's code, with its suffix
VERSION = 2  # of project.json; 1: one input per project, an image, an SVG, a G-code, a sketch
OLD_PROJECT_FILE = "project.v1.json"  # an older project as it was before it was saved again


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


def reads_image(couche: dict[str, Any]) -> bool:
    """Whether a saved couche read the one image its document had: a grey that is the image, or
    a sketch, which may ask for it."""
    effect = couche.get("effect") or {}
    effect_id = str(effect.get("id", SELF))
    if effect_id == SELF or effect_id.startswith(SKETCH_PREFIX):
        return True
    known = EFFECTS.get(effect_id)
    source = next((p for p in known.params if p.name == "field"), None) if known else None
    if source is None:
        return False
    return bool((effect.get("params") or {}).get("field", source.default) == IMAGE_SOURCE)


def shared_image(data: Any) -> Any:
    """Settings saved when a document had one image, its treatment in `image`: the couches that
    read it share one image, without a file until its document is known."""
    if not isinstance(data, dict) or "image" not in data or "images" in data:
        return data
    data = dict(data)
    params = data.pop("image")
    couches = [
        c.model_dump() if isinstance(c, BaseModel) else dict(c)
        for c in data.get("composition") or []
    ]
    reading = [c for c in couches if reads_image(c)]
    for couche in reading:
        couche["image"] = IMAGE_KEY
    if couches:
        data["composition"] = couches
    alone = data.get("composition") is None  # its document's own couche will read it
    data["images"] = {IMAGE_KEY: {"params": params}} if reading or alone else {}
    return data


class Settings(BaseModel):
    """Everything that recomputes a document."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    profile_id: str | None = None
    paper: Paper | None = Field(None, description="PAP-1; None: the whole work area")
    cleanup: CleanupParams = Field(default_factory=CleanupParams)
    images: dict[str, SheetImage] = Field(
        default_factory=dict, description="the images of the couches and their treatment, by key"
    )
    sketch: dict[str, ParamValue] = Field(
        default_factory=dict, description="GNR-3: sketch parameter values and the seed"
    )
    composition: list[Couche] | None = Field(
        None,
        description="CMP-1: the couches of the sheet; None draws what the document opened with",
    )
    pens: dict[int, Pen] = Field(
        default_factory=dict, description="STY-2, APE-3: the pen of each output layer, by id"
    )

    @model_validator(mode="before")
    @classmethod
    def _one_image(cls, data: Any) -> Any:
        return shared_image(data)

    def used_assets(self) -> set[str]:
        """The files its couches draw."""
        images = {i.asset for i in self.images.values() if i.asset}
        return images | {c.asset for c in self.composition or [] if c.asset}


class ProjectFile(BaseModel):
    version: int = 1
    name: str
    input: str  # the document's name when reopened: the file it was made from, or a sketch's
    # the copy of a sketch's code in the project folder, or an older project's input; None
    # in the oldest projects, whose copy is `input`
    input_file: str | None = None
    assets: list[Asset] = Field(default_factory=list)  # the files of its couches, in FILES
    settings: Settings
    created: str
    updated: str
    # a sketch project follows this file of the sketches folder when it still exists; the
    # input copy is then a backup (older sketch projects follow their own copy)
    sketch: str | None = None
    # version 1: the image attached to a sketch (GNR-4), a file of the project folder
    sketch_image: str | None = None

    @property
    def is_sketch(self) -> bool:
        return Path(self.input).suffix.lower() == ".py"

    @property
    def stored(self) -> str:
        """The file name of the input copy, in the project folder."""
        return self.input_file or self.input

    @model_validator(mode="before")
    @classmethod
    def _image_layers(cls, data: Any) -> Any:
        """CMP-7: an image project saved with layers gets its couches."""
        if (
            isinstance(data, dict)
            and data.get("version", 1) < 2
            and Path(str(data.get("input", ""))).suffix.lower() in IMAGE_SUFFIXES
        ):
            data = {**data, "settings": image_composition(data.get("settings") or {})}
        return data


# the files of the couches, each read only if the project folder does not have it yet
Files = Sequence[tuple[Asset, Callable[[], bytes]]]
_ASSET_FILE = re.compile(r"[0-9a-f]{16}\.[a-z0-9]{1,8}")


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
        code: bytes | None,
        settings: Settings,
        thumbnail: bytes | None,
        sketch: str | None = None,
        files: Files = (),
    ) -> ProjectInfo:
        """A new project; its name and folder get a number when already used. `code` is a
        sketch's; `files` are those of its couches."""
        taken = self._taken()
        names = {p.name.lower() for p in self.all()}
        base = name.strip() or "Projet"
        name, n = base, 1
        while name.lower() in names or slugify(base, n).lower() in taken:
            n += 1
            name = f"{base} {n}"
        slug = slugify(base, n)
        self._folder(slug).mkdir(parents=True)
        return self._write(slug, name, input_name, code, settings, thumbnail, sketch, _now(), files)

    def update(
        self,
        slug: str,
        input_name: str,
        code: bytes | None,
        settings: Settings,
        thumbnail: bytes | None,
        sketch: str | None = None,
        files: Files = (),
    ) -> ProjectInfo:
        """Saves the settings and the files of an existing project, keeping its name. A
        project of an older version keeps its own project.json and input beside the new one."""
        old, folder = self.load_file(slug)
        if old.version < VERSION and not (folder / OLD_PROJECT_FILE).exists():
            shutil.copyfile(folder / PROJECT_FILE, folder / OLD_PROJECT_FILE)
        return self._write(
            slug, old.name, input_name, code, settings, thumbnail, sketch, old.created, files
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
        code: bytes | None,
        settings: Settings,
        thumbnail: bytes | None,
        sketch: str | None,
        created: str,
        files: Files,
    ) -> ProjectInfo:
        folder = self._folder(slug)
        copy = None
        if code is not None:
            copy = _copy_name(input_name)
            (folder / copy).write_bytes(code)
        self._write_files(folder / FILES, files)
        project = ProjectFile(
            version=VERSION,
            name=name,
            input=Path(input_name).name,
            input_file=copy,
            assets=[asset for asset, _ in files],
            settings=settings,
            created=created,
            updated=_now(),
            sketch=sketch,
        )
        (folder / PROJECT_FILE).write_text(project.model_dump_json(indent=2), encoding="utf-8")
        if thumbnail:
            (folder / THUMBNAIL).write_bytes(thumbnail)
        return self._info(slug, project)

    @staticmethod
    def _write_files(folder: Path, files: Files) -> None:
        """The files the couches draw, and no other: a file is named by its content, so one
        already there is right (a project is saved at each pause). One no couche draws any
        more stays in the app's own store, for Ctrl+Z."""
        names = {asset.file for asset, _ in files}
        if files:
            folder.mkdir(exist_ok=True)
        for asset, read in files:
            if not (folder / asset.file).is_file():
                (folder / asset.file).write_bytes(read())
        for old in folder.glob("*") if folder.is_dir() else ():
            if old.name not in names and _ASSET_FILE.fullmatch(old.name):
                old.unlink(missing_ok=True)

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

    def files(self, slug: str) -> list[tuple[Asset, bytes]]:
        """The files of the project's couches that are in its folder."""
        project, folder = self.load_file(slug)
        paths = [(asset, folder / FILES / asset.file) for asset in project.assets]
        return [(asset, path.read_bytes()) for asset, path in paths if path.is_file()]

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
    """PRJ-2: the user's own named settings; none is shipped. An image without a file is the
    image of the document it is applied to."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    name: str
    cleanup: CleanupParams
    images: dict[str, SheetImage] = Field(default_factory=dict)
    composition: list[Couche]
    pens: dict[int, Pen] = Field(default_factory=dict)  # STY-2: their pens, by layer id

    @model_validator(mode="before")
    @classmethod
    def _legacy(cls, data: Any) -> Any:
        """A preset saved with layers gets their couches (CMP-7), and one saved with the
        treatment of one image the image of its couches."""
        return shared_image(image_composition(data))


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
