"""Notebook (PRJ-4): each export keeps its settings, a thumbnail, a note and a photo.

Entries are readable folders in `Carnet/` next to the projects: `entry.json`,
the preview thumbnail and the photo of the plot, if any. Pens and paper join
the entry once they exist (STY, PAP).
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, model_validator

from .folders import projects_dir, slugify
from .image import IMAGE_SUFFIXES
from .projects import Settings, image_composition

NOTEBOOK_DIR = "Carnet"
ENTRY_FILE = "entry.json"
THUMBNAIL = "apercu.png"
PHOTO_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".heic"}


class NotebookEntry(BaseModel):
    id: str
    date: str
    document: str  # name of the imported file
    format: Literal["gcode", "svg"]
    profile: str  # machine profile name
    settings: Settings
    traces: int
    draw_length: float  # mm
    duration: float  # s, estimated
    note: str = ""
    photo: str | None = None  # file name of the photo, in the entry folder
    thumbnail: bool = False

    @model_validator(mode="before")
    @classmethod
    def _image_layers(cls, data: Any) -> Any:
        """CMP-7: the export of an image recorded with layers gets its couches."""
        if isinstance(data, dict) and Path(str(data.get("document", ""))).suffix.lower() in (
            IMAGE_SUFFIXES
        ):
            data = {**data, "settings": image_composition(data.get("settings") or {})}
        return data


class Notebook:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or projects_dir() / NOTEBOOK_DIR

    def _folder(self, entry_id: str) -> Path:
        folder = (self.root / entry_id).resolve()
        if folder.parent != self.root.resolve():
            raise KeyError(entry_id)
        return folder

    def add(self, entry: NotebookEntry, thumbnail: bytes | None) -> NotebookEntry:
        now = datetime.now(UTC)
        entry_id = f"{now:%Y%m%d-%H%M%S}-{slugify(Path(entry.document).stem)}"
        folder = self._folder(entry_id)
        n = 1
        while folder.exists():  # two exports in the same second
            n += 1
            folder = self._folder(f"{entry_id}-{n}")
        folder.mkdir(parents=True)
        if thumbnail:
            (folder / THUMBNAIL).write_bytes(thumbnail)
        saved = entry.model_copy(
            update={
                "id": folder.name,
                "date": now.isoformat(timespec="seconds"),
                "thumbnail": bool(thumbnail),
            }
        )
        self._write(saved)
        return saved

    def all(self) -> list[NotebookEntry]:
        if not self.root.is_dir():
            return []
        entries = []
        for path in self.root.glob(f"*/{ENTRY_FILE}"):
            try:
                entries.append(NotebookEntry.model_validate_json(path.read_text("utf-8")))
            except ValueError:
                continue  # damaged or not ours: leave it alone
        return sorted(entries, key=lambda e: e.date, reverse=True)

    def get(self, entry_id: str) -> NotebookEntry:
        path = self._folder(entry_id) / ENTRY_FILE
        if not path.is_file():
            raise KeyError(entry_id)
        return NotebookEntry.model_validate_json(path.read_text("utf-8"))

    def set_note(self, entry_id: str, note: str) -> NotebookEntry:
        entry = self.get(entry_id).model_copy(update={"note": note})
        self._write(entry)
        return entry

    def set_photo(self, entry_id: str, filename: str, data: bytes) -> NotebookEntry:
        suffix = Path(filename).suffix.lower()
        if suffix not in PHOTO_SUFFIXES:
            raise ValueError("Photo attendue : JPEG, PNG, WebP ou HEIC.")
        entry = self.get(entry_id)
        folder = self._folder(entry_id)
        if entry.photo:
            (folder / entry.photo).unlink(missing_ok=True)
        name = "photo" + suffix
        (folder / name).write_bytes(data)
        entry = entry.model_copy(update={"photo": name})
        self._write(entry)
        return entry

    def file(self, entry_id: str, kind: Literal["photo", "thumbnail"]) -> Path | None:
        entry = self.get(entry_id)
        name = entry.photo if kind == "photo" else (THUMBNAIL if entry.thumbnail else None)
        path = self._folder(entry_id) / name if name else None
        return path if path and path.is_file() else None

    def delete(self, entry_id: str) -> None:
        folder = self._folder(entry_id)
        self.get(entry_id)  # only our own entries
        for child in folder.iterdir():
            child.unlink()
        folder.rmdir()

    def _write(self, entry: NotebookEntry) -> None:
        path = self._folder(entry.id) / ENTRY_FILE
        path.write_text(entry.model_dump_json(indent=2), encoding="utf-8")
