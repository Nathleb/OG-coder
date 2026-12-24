"""An image of the user's and what is worked out from it: the grey the techniques draw, its
colours, its views. Its caches are keyed by the image settings and share the memory budget of
the whole server (cache.py)."""

from __future__ import annotations

import hashlib
import json

import numpy as np
from PIL import Image
from pydantic import BaseModel

from .cache import Lru
from .colors import color_distance, dominant_colors, nearest_color, to_lab
from .image import ImageParams, fill_transparent, frame, load, opaque, preprocess, to_jpeg, to_png
from .progress import Tick, no_tick

CACHE_SIZE = 32  # greys, shades, zones and colours of several settings and quick previews


def make_key(*parts: object) -> str:
    raw = json.dumps(
        [p.model_dump() if isinstance(p, BaseModel) else p for p in parts], sort_keys=True
    )
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


class Picture:
    def __init__(self, picture_id: str, data: bytes) -> None:
        self.id = picture_id
        # RGB, its transparent areas white (the colours); and RGBA if it has transparency,
        # whose transparent pixels are out of the drawing (ENT-1)
        self.image, self.transparent = load(data)
        self.nbytes = len(self.image.getbands()) * self.image.width * self.image.height
        if self.transparent is not None:
            self.nbytes += 4 * self.transparent.width * self.transparent.height
        self._gray = Lru(CACHE_SIZE)
        self._png = Lru(CACHE_SIZE)
        self._params = Lru(CACHE_SIZE)  # image settings by key, for the views
        self._lab = Lru(CACHE_SIZE)  # framed colours and labels

    def release(self) -> None:
        """Empty every cache, their bytes given back to the budget."""
        for cache in (self._gray, self._png, self._params, self._lab):
            cache.release()

    def gray(self, params: ImageParams, tick: Tick = no_tick) -> tuple[str, np.ndarray]:
        image = self.image if self.transparent is None else self._filled(tick)
        key = make_key(params)
        self._params.put(key, params)
        value = self._gray.fetch(key, lambda: preprocess(image, params))
        assert isinstance(value, np.ndarray)
        return key, value

    def known(self, params: ImageParams) -> np.ndarray | None:
        """The grey for these settings if it is still in the cache."""
        value = self._gray.peek(make_key(params))
        return value if isinstance(value, np.ndarray) else None

    def shaded(self, params: ImageParams, contrast: float, invert: bool) -> np.ndarray:
        """The grey with a couche's own contrast and inversion; as it is without them."""
        key, gray = self.gray(params)
        if contrast == 1.0 and not invert:
            return gray

        def make() -> np.ndarray:
            g = np.clip(0.5 + (gray - 0.5) * contrast, 0.0, 1.0)
            return np.asarray(1.0 - g if invert else g, dtype=np.float32)

        value = self._gray.fetch(f"shaded-{key}-{contrast}-{invert}", make)
        assert isinstance(value, np.ndarray)
        return value

    def original(self, key: str) -> bytes | None:
        """The image as imported, framed like the processed image `key` (PRE-6)."""
        params = self._params.peek(key)
        if not isinstance(params, ImageParams):
            return None
        value = self._png.fetch("original-" + key, lambda: to_jpeg(frame(self.image, params)))
        return value if isinstance(value, bytes) else None

    def png(self, key: str) -> bytes | None:
        """The processed image `key`."""
        cached = self._png.peek(key)
        if isinstance(cached, bytes):
            return cached
        gray = self._gray.peek(key)
        if not isinstance(gray, np.ndarray):
            return None
        params = self._params.peek(key)
        inside = self.inside(params) if isinstance(params, ImageParams) else None
        value = self._png.fetch(key, lambda: to_png(gray, inside))
        return value if isinstance(value, bytes) else None

    def lab(self, params: ImageParams) -> np.ndarray:
        """The framed image in CIELAB, at the working resolution (GEN-12)."""
        value = self._lab.fetch(
            "lab-" + make_key(params), lambda: to_lab(np.asarray(frame(self.image, params)))
        )
        assert isinstance(value, np.ndarray)
        return value

    def palette(self, params: ImageParams, count: int) -> list[str]:
        """GEN-12: the dominant colours of the framed image, paper excluded."""
        return dominant_colors(self.lab(params), count)

    def color_labels(self, params: ImageParams, colors: list[str]) -> np.ndarray:
        """GEN-12: for each pixel, the index of the nearest of these colours."""
        value = self._lab.fetch(
            "labels-" + make_key(params, colors), lambda: nearest_color(self.lab(params), colors)
        )
        assert isinstance(value, np.ndarray)
        return value

    def near(self, params: ImageParams, color: str, tolerance: float) -> np.ndarray:
        """GEN-12: the pixels within `tolerance` of a colour, CIELAB ΔE."""
        lab = self.lab(params)
        value = self._lab.fetch(
            "distance-" + make_key(params, color.lower()), lambda: color_distance(lab, color)
        )
        assert isinstance(value, np.ndarray)
        return np.asarray(value <= tolerance)

    def inside(self, params: ImageParams) -> np.ndarray | None:
        """ENT-1: the pixels in the drawing, or None when the image is opaque."""
        image = self.transparent
        if image is None:
            return None
        value = self._gray.fetch("inside-" + make_key(params), lambda: opaque(image, params))
        assert isinstance(value, np.ndarray)
        return value

    def _filled(self, tick: Tick = no_tick) -> Image.Image:
        assert self.transparent is not None
        image = self.transparent
        value = self._gray.fetch("filled", lambda: fill_transparent(image, tick))
        assert isinstance(value, Image.Image)
        return value
