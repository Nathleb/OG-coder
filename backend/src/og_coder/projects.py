"""Projects (PRJ-1, PRJ-5) and presets (PRJ-2).

A project is a readable folder: `project.json` with every setting, a copy of
the input file and a thumbnail of the preview. Presets are named settings,
some shipped with the app, the others saved by the user next to the profiles.
"""

from __future__ import annotations

import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, model_validator

from .cleanup import CleanupParams
from .compose import Couche
from .documents import GeneratorChoice, LayerSettings, Pen
from .folders import projects_dir, slugify
from .generators import ParamValue
from .image import ImageParams
from .profiles import config_dir

PROJECT_FILE = "project.json"
THUMBNAIL = "apercu.png"
ATTACHED_IMAGE = "image_jointe"  # the image attached to a sketch, with its own suffix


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
    sketch: dict[str, ParamValue] = Field(
        default_factory=dict, description="GNR-3: sketch parameter values and the seed"
    )
    composition: list[Couche] | None = Field(
        None, description="CMP-1: the couches of a sketch; None draws the sketch alone"
    )
    pens: dict[int, Pen] = Field(
        default_factory=dict,
        description="STY-2: the pen of each layer of a sketch, SVG or G-code, by layer id; "
        "an image document keeps its pens in its layers",
    )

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
    # a sketch project follows this file of the sketches folder when it still exists; the
    # input copy is then a backup (older sketch projects follow their own copy)
    sketch: str | None = None
    # the image attached to a sketch (GNR-4), a file of the project folder
    sketch_image: str | None = None


class ProjectInfo(BaseModel):
    slug: str
    name: str
    input: str
    updated: str
    thumbnail: bool
    sketch: str | None = None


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
        while name.lower() in names or slugify(name).lower() in taken:
            n += 1
            name = f"{base} {n}"
        slug = slugify(name)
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
        if old.input != Path(input_name).name:
            (folder / old.input).unlink(missing_ok=True)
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
        input_file = Path(input_name).name
        (folder / input_file).write_bytes(data)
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
            input=input_file,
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
        return project, (folder / project.input).read_bytes()

    def input_path(self, slug: str) -> Path:
        """The input copy on disk: a sketch is read from there (GNR-2)."""
        project, _ = self.load(slug)
        return self._folder(slug) / project.input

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
    layers: list[LayerSettings],
    image: ImageParams,
    cleanup: CleanupParams,
) -> Preset:
    return Preset(name=name, builtin=True, cleanup=cleanup, image=image, layers=layers)


def _layer(name: str, *generators: GeneratorChoice, darker: float = 100) -> LayerSettings:
    return LayerSettings(name=name, darker_than=darker, generators=list(generators))


def _gen(generator_id: str, **params: ParamValue) -> GeneratorChoice:
    return GeneratorChoice(id=generator_id, params=params)


_PLACED = CleanupParams(fit=True, margin=15, min_length=0.5, merge_tolerance=0.2)

BUILTIN_PRESETS = [
    # the settings of the former chain (magick, autotrace, vpype)
    _builtin(
        "Ligne centrale brute",
        [_layer("Calque 1", _gen("centerline", threshold=55, specks=0, spurs=0))],
        ImageParams(resolution=1500),
        _PLACED,
    ),
    _builtin(
        "Ligne centrale nettoyée",
        [_layer("Calque 1", _gen("centerline", threshold=55, specks=20, spurs=20))],
        ImageParams(resolution=1500, blur=1),
        _PLACED.model_copy(update={"group_tolerance": 0.3}),
    ),
    _builtin(
        "Gravure hachurée",
        [_layer("Hachures", _gen("hatching", angle=45, spacing=4, follow=True, crossed=True))],
        # a strong blur keeps the hatches from breaking on every grain of the scan
        ImageParams(resolution=800, blur=4),
        _PLACED.model_copy(update={"group_tolerance": 0.5, "min_length": 1}),
    ),
    _builtin(
        "Contours sur 3 niveaux",
        [
            _layer("Sombre", _gen("contours", threshold=25, specks=30)),
            _layer("Moyen", _gen("contours", threshold=50, specks=30)),
            _layer("Clair", _gen("contours", threshold=75, specks=30)),
        ],
        ImageParams(resolution=1000, blur=2),
        _PLACED.model_copy(update={"smooth": 1, "simplify": 0.05, "min_length": 1}),
    ),
    _builtin(
        "Silhouette pleine",
        [
            _layer(
                "Silhouette",
                _gen("contours", threshold=50, specks=50),
                _gen("hatching", angle=45, spacing=4, follow=False, crossed=False),
                darker=50,
            )
        ],
        ImageParams(resolution=1000, blur=2),
        _PLACED.model_copy(update={"smooth": 1, "simplify": 0.05, "min_length": 1}),
    ),
    _builtin(
        "Courbes de niveau",
        [_layer("Niveaux", _gen("levels", levels=12, low=10, high=90))],
        ImageParams(resolution=800, blur=3),
        _PLACED.model_copy(update={"smooth": 1, "simplify": 0.05, "min_length": 1}),
    ),
    _builtin(
        "Gravure tonale",
        [_layer("Hachures", _gen("tonal", angle=45, spacing=4, passes=4, lightest=85))],
        ImageParams(resolution=900, blur=2),
        _PLACED.model_copy(update={"group_tolerance": 0.3, "min_length": 1}),
    ),
    _builtin(
        "Ligne unique",
        [_layer("Trait", _gen("tsp", points=8000, gamma=1.8, jump=40))],
        # the blur turns line work and dithered bitmaps into tones the points can follow
        ImageParams(resolution=800, blur=2),
        _PLACED,
    ),
    _builtin(
        "Pointillisme",
        [_layer("Points", _gen("stipple", points=12000, radius=0.8, gamma=1.6))],
        ImageParams(resolution=800, blur=2),
        _PLACED.model_copy(update={"min_length": 0, "merge_tolerance": 0}),
    ),
    _builtin(
        "Spirale",
        [_layer("Spirale", _gen("spiral", spacing=5, amplitude=2.2, frequency=25))],
        ImageParams(resolution=800, blur=1),
        _PLACED,
    ),
    _builtin(
        "Trame de cercles",
        [_layer("Trame", _gen("halftone", cell=12, rings=4, angle=45, spiral=True))],
        ImageParams(resolution=800, blur=1),
        _PLACED,
    ),
    _builtin(
        "Gribouillis",
        [_layer("Gribouillis", _gen("scribble", points=3000, loop=6, period=5, gamma=1.8))],
        ImageParams(resolution=800, blur=2),
        _PLACED,
    ),
    _builtin(
        "Maillage",
        [_layer("Maillage", _gen("mesh", points=2500, longest=40, gamma=1.6))],
        ImageParams(resolution=800, blur=2),
        _PLACED,
    ),
    _builtin(
        "Relief",
        [_layer("Relief", _gen("relief", spacing=6, amplitude=25, smooth=2))],
        ImageParams(resolution=800, blur=1),
        _PLACED,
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
