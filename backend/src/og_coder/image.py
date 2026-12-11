"""Image import (ENT-1) and preprocessing (PRE-1, PRE-3, PRE-4)."""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from pydantic import BaseModel, Field

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


class ImageParams(BaseModel):
    resolution: int = Field(1500, ge=200, le=2000, description="PRE-4: long side, px")
    blur: float = Field(0.0, ge=0, le=20, description="PRE-3: blur radius before threshold, px")
    brightness: float = Field(0.0, ge=-100, le=100, description="PRE-1: %")
    contrast: float = Field(0.0, ge=-100, le=100, description="PRE-1: %")
    gamma: float = Field(1.0, ge=0.1, le=5, description="PRE-1: >1 lightens the mid-tones")
    invert: bool = Field(False, description="PRE-1")


def load_image(data: bytes) -> Image.Image:
    """Grey-level image; transparent areas count as white (ENT-1)."""
    img: Image.Image = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img) or img
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(white, rgba)
    return img.convert("L")


def preprocess(img: Image.Image, params: ImageParams) -> np.ndarray:
    """Float array in [0, 1], 0 is black, at the working resolution."""
    w, h = img.size
    k = params.resolution / max(w, h)
    if k != 1:
        img = img.resize((max(1, round(w * k)), max(1, round(h * k))), Image.Resampling.LANCZOS)
    if params.blur > 0:
        img = img.filter(ImageFilter.GaussianBlur(params.blur))
    g = np.asarray(img, dtype=np.float32) / 255.0
    if params.gamma != 1:
        g = g ** (1 / params.gamma)
    g = (g - 0.5) * (1 + params.contrast / 100) + 0.5 + params.brightness / 100
    g = np.clip(g, 0.0, 1.0)
    if params.invert:
        g = 1.0 - g
    return np.asarray(g, dtype=np.float32)


def to_png(gray: np.ndarray) -> bytes:
    out = io.BytesIO()
    Image.fromarray((gray * 255).round().astype(np.uint8), mode="L").save(out, "PNG")
    return out.getvalue()
