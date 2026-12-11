"""Imported documents and the steps before cleanup, cached by step (ARC-2).

A vector document (SVG, G-code) is already a drawing. An image document goes
through preprocessing, then a generator; each step is cached on its own
settings, so a change of placement or cleanup reruns neither.
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from .cleanup import Frame
from .generators import GENERATORS, ParamValue
from .image import ImageParams, preprocess, to_png
from .model import Drawing, Layer
from .progress import Tick, no_tick

CACHE_SIZE = 4


class GeneratorChoice(BaseModel):
    id: str = "contours"
    params: dict[str, ParamValue] = Field(default_factory=dict)


@dataclass
class Source:
    """What the cleanup starts from, in mm before placement."""

    drawing: Drawing
    frame: Frame | None  # the area that placement fits and scales: the image, if any
    image_key: str | None = None


def _key(*parts: object) -> str:
    raw = json.dumps(
        [p.model_dump() if isinstance(p, BaseModel) else p for p in parts], sort_keys=True
    )
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


class _Lru(OrderedDict[str, object]):
    def put(self, key: str, value: object) -> None:
        self[key] = value
        self.move_to_end(key)
        while len(self) > CACHE_SIZE:
            self.popitem(last=False)


@dataclass
class Document:
    name: str
    kind: Literal["svg", "gcode", "image"]
    data: bytes  # the imported file, copied into a project when saved
    drawing: Drawing | None = None  # vector documents
    image: Image.Image | None = None  # image documents, grey levels
    _gray: _Lru = field(default_factory=_Lru)
    _png: _Lru = field(default_factory=_Lru)
    _lines: _Lru = field(default_factory=_Lru)

    def gray(self, params: ImageParams) -> tuple[str, np.ndarray]:
        assert self.image is not None
        key = _key(params)
        if key not in self._gray:
            self._gray.put(key, preprocess(self.image, params))
        else:
            self._gray.move_to_end(key)
        value = self._gray[key]
        assert isinstance(value, np.ndarray)
        return key, value

    def png(self, key: str) -> bytes | None:
        if key not in self._png:
            gray = self._gray.get(key)
            if not isinstance(gray, np.ndarray):
                return None
            self._png.put(key, to_png(gray))
        value = self._png[key]
        return value if isinstance(value, bytes) else None

    def source(
        self,
        image: ImageParams,
        generator: GeneratorChoice,
        sheet: tuple[float, float],
        tick: Tick = no_tick,
    ) -> Source:
        if self.drawing is not None:
            return Source(self.drawing, None)
        gen = GENERATORS.get(generator.id)
        if gen is None:
            raise KeyError(f"Générateur inconnu : {generator.id}")
        tick("Pré-traitement de l'image", None)
        image_key, gray = self.gray(image)
        values = gen.values(generator.params)
        lines_key = _key(image, values, {"generator": generator.id})
        cached = self._lines.get(lines_key)
        if cached is None:
            tick(gen.spec.name, None)
            cached = gen.run(gray, values)
            self._lines.put(lines_key, cached)
        else:
            self._lines.move_to_end(lines_key)
        assert isinstance(cached, list)
        # pixels to mm: the image fills the sheet before placement
        h, w = gray.shape
        mm_per_px = min(sheet[0] / w, sheet[1] / h)
        layer = Layer(1, gen.spec.name, [ln * mm_per_px for ln in cached])
        return Source(Drawing([layer]), (0.0, 0.0, w * mm_per_px, h * mm_per_px), image_key)
