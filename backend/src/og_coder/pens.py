"""STY-1: the pen box, the user's real pens, kept in the config dir and shared by every
project. A project keeps a copy of the pens its couches draw with (`Settings.pens`), so it
opens the same when the box changes; the interface brings that copy up to date."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from .profiles import config_dir

MAX_PENS = 64


class BoxPen(BaseModel):
    """One pen of the box: what the preview draws with and what the export names."""

    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    id: str = Field(pattern=r"^[a-z0-9-]{1,24}$")
    name: str = Field(min_length=1, max_length=40)
    color: str = Field(pattern=r"^#[0-9a-fA-F]{6}$")
    width: float = Field(gt=0, le=20, description="tip width, mm")


# a box to start with, until the user makes their own
DEFAULT_BOX = [
    BoxPen(id="noir", name="Noir 0,5", color="#1d1d1f", width=0.5),
    BoxPen(id="noir-fin", name="Noir fin 0,1", color="#1d1d1f", width=0.1),
    BoxPen(id="rouge", name="Rouge 0,5", color="#c8102e", width=0.5),
    BoxPen(id="bleu", name="Bleu 0,5", color="#0b3d91", width=0.5),
]

_BOX = TypeAdapter(list[BoxPen])


class PenBox:
    def __init__(self, path: Path | None = None) -> None:
        self.path = path or config_dir() / "stylos.json"

    def all(self) -> list[BoxPen]:
        if not self.path.exists():
            return list(DEFAULT_BOX)
        try:
            return _BOX.validate_json(self.path.read_bytes())
        except ValueError:  # damaged by hand: the box to start with, the file left as it is
            return list(DEFAULT_BOX)

    def save(self, pens: list[BoxPen]) -> list[BoxPen]:
        if len(pens) > MAX_PENS:
            raise ValueError(f"au plus {MAX_PENS} stylos")
        if len({p.id for p in pens}) != len(pens):
            raise ValueError("deux stylos ont le même identifiant")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = [p.model_dump() for p in pens]
        self.path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
        return pens
