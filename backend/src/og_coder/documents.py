"""Imported documents and the steps before cleanup, cached by step (ARC-2).

A vector document (SVG, G-code) is already a drawing. An image document goes
through preprocessing, then a generator; each step is cached on its own
settings, so a change of placement or cleanup reruns neither. A sketch document
runs a Python file, read again at each computation so an edited file applies
(GNR-2), with an optional image (GNR-4).
"""

from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

import numpy as np
from PIL import Image
from pydantic import BaseModel, Field

from .cleanup import Frame
from .colors import dominant_colors, nearest_color, to_lab
from .generators import ParamValue, zone_mask
from .image import ImageParams, frame, preprocess, to_jpeg, to_png
from .model import Drawing, Layer, Line
from .progress import Tick, no_tick
from .sketch import LoadedSketch, Sheet, code_version, load_sketch, run_sketch
from .techniques import GENERATORS

CACHE_SIZE = 16  # generator results: several layers and techniques at once


class GeneratorChoice(BaseModel):
    id: str = "centerline"
    params: dict[str, ParamValue] = Field(default_factory=dict)


class LayerSettings(BaseModel):
    """A layer of an image document: a zone of grey and its techniques (GEN-3, GEN-4)."""

    name: str = "Calque 1"
    darker_than: float = Field(100.0, ge=0, le=100, description="GEN-4: A, %")
    lighter_than: float = Field(0.0, ge=0, le=100, description="GEN-4: B, %")
    color: str | None = Field(
        None,
        pattern=r"^#[0-9a-fA-F]{6}$",
        description="GEN-12: the layer keeps the pixels nearer this colour than the other "
        "layers' colours and the paper",
    )
    generators: list[GeneratorChoice] = Field(default_factory=lambda: [GeneratorChoice()])


@dataclass
class Source:
    """What the cleanup starts from, in mm before placement."""

    drawing: Drawing
    frame: Frame | None  # the area that placement fits and scales: the image, if any
    image_key: str | None = None
    image_rect: Frame | None = None  # where the image lies, if not on the frame (sketches)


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
    kind: Literal["svg", "gcode", "image", "sketch"]
    data: bytes  # the imported file, copied into a project when saved
    drawing: Drawing | None = None  # vector documents
    image: Image.Image | None = None  # image documents, RGB; the image given to a sketch
    path: Path | None = None  # sketch documents: the file read at each computation (GNR-2)
    _gray: _Lru = field(default_factory=_Lru)
    _png: _Lru = field(default_factory=_Lru)
    _params: _Lru = field(default_factory=_Lru)  # image settings by key, for the original view
    _lines: _Lru = field(default_factory=_Lru)
    _lab: _Lru = field(default_factory=_Lru)  # framed colour image and colour labels
    _sketch: _Lru = field(default_factory=_Lru)  # loaded sketches and their drawings

    def gray(self, params: ImageParams) -> tuple[str, np.ndarray]:
        assert self.image is not None
        key = _key(params)
        self._params.put(key, params)
        if key not in self._gray:
            self._gray.put(key, preprocess(self.image, params))
        else:
            self._gray.move_to_end(key)
        value = self._gray[key]
        assert isinstance(value, np.ndarray)
        return key, value

    def original(self, key: str) -> bytes | None:
        """The image as imported, framed like the processed image `key` (PRE-6)."""
        params = self._params.get(key)
        if self.image is None or not isinstance(params, ImageParams):
            return None
        cache_key = "original-" + key
        if cache_key not in self._png:
            self._png.put(cache_key, to_jpeg(frame(self.image, params)))
        value = self._png[cache_key]
        return value if isinstance(value, bytes) else None

    def code(self) -> bytes:
        """A sketch's code as it is on disk now; the last read if the file is gone."""
        if self.path is not None and self.path.is_file():
            self.data = self.path.read_bytes()
        return self.data

    def sketch(self) -> tuple[str, LoadedSketch]:
        """The sketch loaded from its current code, and its version; raises SketchError."""
        code = self.code()
        version = code_version(code)
        key = "sketch-" + version
        if key not in self._sketch:
            self._sketch.put(key, load_sketch(code.decode("utf-8", "replace"), self.name))
        loaded = self._sketch[key]
        assert isinstance(loaded, LoadedSketch)
        return version, loaded

    def _sketch_source(
        self,
        image: ImageParams,
        values: dict[str, ParamValue],
        sheet: tuple[float, float],
        tick: Tick,
    ) -> Source:
        version, loaded = self.sketch()
        image_key, gray, rect = None, None, None
        if self.image is not None:
            tick("Pré-traitement de l'image", None)
            image_key, gray = self.gray(image)
            h, w = gray.shape
            k = min(sheet[0] / w, sheet[1] / h)  # the image fills the sheet, centred
            x0, y0 = (sheet[0] - w * k) / 2, (sheet[1] - h * k) / 2
            rect = (x0, y0, x0 + w * k, y0 + h * k)
        key = _key(version, values, list(sheet), image_key)
        drawing = self._sketch.get(key)
        if drawing is None:
            tick(f"Sketch : {self.name}", None)
            drawing = run_sketch(loaded, values, Sheet(sheet[0], sheet[1], gray, rect), self.name)
            self._sketch.put(key, drawing)
        assert isinstance(drawing, Drawing)
        return Source(drawing, (0.0, 0.0, *sheet), image_key, rect)

    def lab(self, params: ImageParams) -> np.ndarray:
        """The framed image in CIELAB, at the working resolution (GEN-12)."""
        assert self.image is not None
        key = "lab-" + _key(params)
        if key not in self._lab:
            self._lab.put(key, to_lab(np.asarray(frame(self.image, params))))
        value = self._lab[key]
        assert isinstance(value, np.ndarray)
        return value

    def palette(self, params: ImageParams, count: int) -> list[str]:
        """GEN-12: the dominant colours of the framed image, paper excluded."""
        return dominant_colors(self.lab(params), count)

    def _color_labels(self, params: ImageParams, colors: list[str]) -> np.ndarray:
        key = "labels-" + _key(params, colors)
        if key not in self._lab:
            self._lab.put(key, nearest_color(self.lab(params), colors))
        value = self._lab[key]
        assert isinstance(value, np.ndarray)
        return value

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
        layers: list[LayerSettings],
        sheet: tuple[float, float],
        tick: Tick = no_tick,
        sketch: dict[str, ParamValue] | None = None,
    ) -> Source:
        if self.drawing is not None:
            return Source(self.drawing, None)
        if self.kind == "sketch":
            return self._sketch_source(image, sketch or {}, sheet, tick)
        tick("Pré-traitement de l'image", None)
        image_key, gray = self.gray(image)
        # pixels to mm: the image fills the sheet before placement
        h, w = gray.shape
        mm_per_px = min(sheet[0] / w, sheet[1] / h)
        colors = list(dict.fromkeys(la.color.lower() for la in layers if la.color))
        out = []
        for index, layer in enumerate(layers, start=1):
            lines: list[Line] = []
            for choice in layer.generators:
                lines += self._generate(image, gray, layer, colors, choice, tick)
            out.append(Layer(index, layer.name, [ln * mm_per_px for ln in lines], layer.color))
        return Source(Drawing(out), (0.0, 0.0, w * mm_per_px, h * mm_per_px), image_key)

    def _generate(
        self,
        image: ImageParams,
        gray: np.ndarray,
        layer: LayerSettings,
        colors: list[str],
        choice: GeneratorChoice,
        tick: Tick,
    ) -> list[Line]:
        gen = GENERATORS.get(choice.id)
        if gen is None:
            raise KeyError(f"Générateur inconnu : {choice.id}")
        values = gen.values(choice.params)
        zone = (layer.darker_than, layer.lighter_than)
        color = layer.color.lower() if layer.color else None
        key = _key(
            image,
            values,
            {"generator": choice.id, "zone": list(zone), "color": color, "colors": colors},
        )
        cached = self._lines.get(key)
        if cached is None:
            tick(f"{layer.name} : {gen.spec.name}", None)
            mask = (
                zone_mask(gray, *zone) if zone != (100.0, 0.0) else np.ones(gray.shape, dtype=bool)
            )
            if color is not None:
                mask &= self._color_labels(image, colors) == colors.index(color)
            cached = gen.run(gray, mask, values)
            self._lines.put(key, cached)
        else:
            self._lines.move_to_end(key)
        assert isinstance(cached, list)
        return cached
