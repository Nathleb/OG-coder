"""The files the couches draw from: images, SVG and G-code files, and drawings the app made
by merging couches (CMP-9).

Each file has an id made of its content, so a project, a preset or an entry of the notebook
names it wherever it is opened. The store keeps every file under the config dir; a project
folder has its own copy of the ones it uses (projects.py), so it stays complete by itself.
"""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field, ValidationError

from .cache import Lru, give_back
from .image import IMAGE_SUFFIXES
from .importers import import_gcode, import_svg
from .model import Drawing, Layer
from .picture import Picture
from .profiles import config_dir

GCODE_SUFFIXES = {".gcode", ".nc", ".ngc", ".gc", ".tap", ".txt"}
DRAWING_SUFFIX = ".json"
# decoded images kept in memory, the least recently used freed past either bound: a sheet of
# many images keeps them all through a computation
MAX_PICTURES = 24
PICTURE_BYTES = 768 * 1024**2

_ID = re.compile(r"[0-9a-f]{16}")


class Asset(BaseModel):
    """A file of the store."""

    id: str = Field(pattern=r"^[0-9a-f]{16}$")
    name: str  # as the user gave it
    kind: Literal["image", "svg", "gcode", "drawing"]
    suffix: str = Field(pattern=r"^\.[a-z0-9]{1,8}$")
    # the height a G-code file was read with: its Y goes up from the bottom of the sheet
    sheet_height: float | None = None

    @property
    def file(self) -> str:
        return self.id + self.suffix


class UnknownFormat(ValueError):
    """A file the app does not read."""


def _kind(suffix: str) -> Literal["image", "svg", "gcode"]:
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix == ".svg":
        return "svg"
    if suffix in GCODE_SUFFIXES:
        return "gcode"
    raise UnknownFormat(suffix)


def _digest(data: bytes, extra: object = None) -> str:
    return hashlib.sha1(data + repr(extra).encode()).hexdigest()[:16]


def _drawing_bytes(drawing: Drawing) -> bytes:
    """A drawing as readable JSON, to 0.0001 mm."""
    layers = []
    for la in drawing.layers:
        lines = [
            np.round(np.column_stack([ln.real, ln.imag]), 4).ravel().tolist()
            for ln in la.lines
            if len(ln) >= 2
        ]
        head = {"id": la.id, "name": la.name, "color": la.color, "servo": la.servo, "feed": la.feed}
        layers.append({**head, "lines": lines})
    return json.dumps({"layers": layers}, ensure_ascii=False).encode()


def _read_drawing(data: bytes) -> Drawing:
    layers = []
    for la in json.loads(data)["layers"]:
        flat = [np.asarray(ln, dtype=np.float64) for ln in la.pop("lines")]
        layers.append(Layer(**la, lines=[a[0::2] + 1j * a[1::2] for a in flat]))
    return Drawing(layers)


class AssetStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or config_dir() / "fichiers"
        self._pictures: OrderedDict[str, Picture] = OrderedDict()  # the most recent last
        self._drawings = Lru(8)
        self._lock = threading.Lock()

    def _meta(self, asset_id: str) -> Path:
        if not _ID.fullmatch(asset_id):
            raise KeyError(asset_id)
        return self.root / f"{asset_id}.meta"

    def add(self, name: str, data: bytes, sheet_height: float) -> Asset:
        """A file of the user's; raises UnknownFormat, or the reader's error if it is damaged."""
        suffix = Path(name).suffix.lower()
        kind = _kind(suffix)
        height = sheet_height if kind == "gcode" else None
        asset = Asset(
            id=_digest(data, height),
            name=Path(name).name,
            kind=kind,
            suffix=suffix,
            sheet_height=height,
        )
        self.put(asset, data)
        try:  # read at once: a damaged file is refused now, not when it is drawn
            _ = self.picture(asset.id) if kind == "image" else self.drawing(asset.id)
        except Exception:
            self._path(asset).unlink(missing_ok=True)
            self._meta(asset.id).unlink(missing_ok=True)
            raise
        return asset

    def add_drawing(self, name: str, drawing: Drawing) -> Asset:
        """CMP-9: the lines of merged couches."""
        data = _drawing_bytes(drawing)
        asset = Asset(id=_digest(data), name=name, kind="drawing", suffix=DRAWING_SUFFIX)
        self.put(asset, data)
        return asset

    def put(self, asset: Asset, data: bytes) -> None:
        """Keep a file under its id; one already there is left as it is."""
        self.root.mkdir(parents=True, exist_ok=True)
        if not self._path(asset).is_file():
            self._path(asset).write_bytes(data)
        meta = self._meta(asset.id)
        if not meta.is_file():
            meta.write_text(asset.model_dump_json(indent=2), encoding="utf-8")

    def _path(self, asset: Asset) -> Path:
        return self.root / asset.file

    def get(self, asset_id: str) -> Asset:
        """Raises KeyError for a file the store does not have."""
        try:
            return Asset.model_validate_json(self._meta(asset_id).read_text("utf-8"))
        except (OSError, ValidationError) as exc:
            raise KeyError(asset_id) from exc

    def read(self, asset_id: str) -> bytes:
        try:
            return self._path(self.get(asset_id)).read_bytes()
        except OSError as exc:
            raise KeyError(asset_id) from exc

    def picture(self, asset_id: str) -> Picture:
        """An image decoded, with its caches."""
        with self._lock:
            found = self._pictures.get(asset_id)
            if found is not None:
                self._pictures.move_to_end(asset_id)
                return found
        if self.get(asset_id).kind != "image":
            raise KeyError(asset_id)
        picture = Picture(asset_id, self.read(asset_id))
        freed = []
        with self._lock:
            picture = self._pictures.setdefault(asset_id, picture)
            while len(self._pictures) > 1 and (
                len(self._pictures) > MAX_PICTURES
                or sum(p.nbytes for p in self._pictures.values()) > PICTURE_BYTES
            ):
                freed.append(self._pictures.popitem(last=False)[1])
        for old in freed:
            old.release()
        give_back()  # the decoding buffers are free now
        return picture

    def drawing(self, asset_id: str) -> Drawing:
        """The lines of an SVG, a G-code file or merged couches."""

        def make() -> Drawing:
            asset, data = self.get(asset_id), self.read(asset_id)
            if asset.kind == "svg":
                return import_svg(data.decode("utf-8", "replace"))
            if asset.kind == "gcode":
                height = asset.sheet_height or 0.0
                return import_gcode(data.decode("utf-8", "replace"), sheet_height=height)
            if asset.kind == "drawing":
                return _read_drawing(data)
            raise KeyError(asset_id)

        value = self._drawings.fetch(asset_id, make)
        assert isinstance(value, Drawing)
        return value
