"""Image import (ENT-1), framing (ENT-5) and preprocessing (PRE-1 to PRE-4)."""

from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from pydantic import BaseModel, Field
from scipy import ndimage
from skimage import exposure

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


class ImageParams(BaseModel):
    crop_left: float = Field(0.0, ge=0, le=95, description="ENT-5: %")
    crop_top: float = Field(0.0, ge=0, le=95, description="ENT-5: %")
    crop_right: float = Field(0.0, ge=0, le=95, description="ENT-5: %")
    crop_bottom: float = Field(0.0, ge=0, le=95, description="ENT-5: %")
    rotate: int = Field(0, description="ENT-5: quarter turns clockwise, 0 to 3")
    mirror_x: bool = Field(False, description="ENT-5: left-right")
    mirror_y: bool = Field(False, description="ENT-5: top-bottom")
    resolution: int = Field(1500, ge=200, le=2000, description="PRE-4: long side, px")
    blur: float = Field(0.0, ge=0, le=20, description="PRE-3: blur radius before threshold, px")
    brightness: float = Field(0.0, ge=-100, le=100, description="PRE-1: %")
    contrast: float = Field(0.0, ge=-100, le=100, description="PRE-1: %")
    gamma: float = Field(1.0, ge=0.1, le=5, description="PRE-1: >1 lightens the mid-tones")
    invert: bool = Field(False, description="PRE-1")
    clahe: float = Field(0.0, ge=0, le=100, description="PRE-2: local contrast, 0 is off")


OPAQUE = 128  # alpha from which a pixel belongs to the drawing (ENT-1)
FILL_BLUR = 3.0  # px, the grey given to the transparent pixels


def load_transparent(data: bytes) -> Image.Image | None:
    """The image with its alpha channel, if it has transparency; None otherwise (ENT-1)."""
    img: Image.Image = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img) or img
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        if np.asarray(rgba.getchannel("A")).min() < 255:
            return rgba
    return None


def opaque(img: Image.Image, params: ImageParams) -> np.ndarray:
    """ENT-1: the pixels of the framed image that belong to the drawing."""
    return np.asarray(frame(img.getchannel("A"), params)) >= OPAQUE


def load_image(data: bytes) -> Image.Image:
    """RGB image; transparent areas count as white (the colours of GEN-12, sketches)."""
    img: Image.Image = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img) or img
    if img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        img = Image.alpha_composite(white, rgba)
    return img.convert("RGB")


def frame(img: Image.Image, params: ImageParams) -> Image.Image:
    """Crop, quarter turns and mirrors (ENT-5), then the working resolution (PRE-4)."""
    w, h = img.size
    left, right = w * params.crop_left / 100, w * (1 - params.crop_right / 100)
    top, bottom = h * params.crop_top / 100, h * (1 - params.crop_bottom / 100)
    if right - left >= 2 and bottom - top >= 2 and (left, top, right, bottom) != (0, 0, w, h):
        img = img.crop((round(left), round(top), round(right), round(bottom)))
    turns = params.rotate % 4
    if turns:
        img = img.transpose(
            [Image.Transpose.ROTATE_270, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_90][
                turns - 1
            ]
        )
    if params.mirror_x:
        img = ImageOps.mirror(img)
    if params.mirror_y:
        img = ImageOps.flip(img)
    w, h = img.size
    k = params.resolution / max(w, h)
    if k != 1:
        img = img.resize((max(1, round(w * k)), max(1, round(h * k))), Image.Resampling.LANCZOS)
    return img


def fill_transparent(img: Image.Image) -> Image.Image:
    """ENT-1: the grey of an RGBA image, out of the drawing where transparent: there it takes
    the grey of the nearest opaque pixel, smoothed, so the edge of the transparency makes no
    step of grey for the techniques to draw. Done at the image's own size, before any resize
    mixes in the colours hidden under the transparency."""
    grey = img.convert("RGB").convert("L")
    inside = np.asarray(img.getchannel("A")) >= OPAQUE
    if not inside.any() or inside.all():
        return grey
    nearest = ndimage.distance_transform_edt(~inside, return_distances=False, return_indices=True)
    values = np.asarray(grey)
    smooth = ndimage.gaussian_filter(values[tuple(nearest)].astype(np.float32), FILL_BLUR)
    filled = np.where(inside, values, smooth)
    return Image.fromarray(np.clip(filled, 0, 255).round().astype(np.uint8), mode="L")


def preprocess(img: Image.Image, params: ImageParams) -> np.ndarray:
    """Float array in [0, 1], 0 is black, at the working resolution."""
    img = frame(img, params).convert("L")
    if params.clahe > 0:
        local = exposure.equalize_adapthist(np.asarray(img), clip_limit=params.clahe / 1000)
        img = Image.fromarray((np.asarray(local) * 255).round().astype(np.uint8), mode="L")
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


def to_jpeg(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, "JPEG", quality=85)
    return out.getvalue()


def to_png(gray: np.ndarray, inside: np.ndarray | None = None) -> bytes:
    """The processed image; what is out of the drawing (ENT-1) is transparent."""
    out = io.BytesIO()
    img = Image.fromarray((gray * 255).round().astype(np.uint8), mode="L")
    if inside is not None:
        img.putalpha(Image.fromarray(inside.astype(np.uint8) * 255, mode="L"))
    img.save(out, "PNG")
    return out.getvalue()


_BLUR_POOL = ThreadPoolExecutor(4, thread_name_prefix="blur")


def blur_many(arrays: list[np.ndarray], sigma: float) -> list[np.ndarray]:
    """Gaussian blur of several arrays at once: scipy lets go of the interpreter while it
    filters, so the arrays blur on as many cores."""
    return list(_BLUR_POOL.map(lambda a: ndimage.gaussian_filter(a, sigma), arrays))
