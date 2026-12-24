"""Image import (ENT-1), framing (ENT-5) and preprocessing (PRE-1 to PRE-4)."""

from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import cast

import numpy as np
from PIL import Image, ImageFilter, ImageOps
from pydantic import BaseModel, ConfigDict, Field
from scipy import ndimage
from skimage import exposure

from .progress import Tick, in_worker, no_tick

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


class ImageParams(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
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
FILL_STAGE = "Pré-traitement de l'image"


# px, the long side an image is kept at once imported: the working image is at most 2000 px
# (PRE-4), so a crop to half the image still has all its pixels; the project keeps the file
MAX_SIDE = 4000


def _transparent(img: Image.Image) -> bool:
    return img.mode in ("RGBA", "LA", "PA") or (img.mode == "P" and "transparency" in img.info)


def load(data: bytes) -> tuple[Image.Image, Image.Image | None]:
    """ENT-1: the image in RGB, its transparent areas white (the colours of GEN-12,
    sketches), and in RGBA if it has transparency (else None); both at most MAX_SIDE px on
    their long side. Decoded once."""
    img: Image.Image = Image.open(io.BytesIO(data))
    img.draft(img.mode, (MAX_SIDE, MAX_SIDE))  # a large JPEG decodes at a smaller scale
    img = ImageOps.exif_transpose(img) or img
    img = _eight_bit(img)
    if not _transparent(img):
        return _capped(img.convert("RGB")), None
    rgba = img if img.mode == "RGBA" else img.convert("RGBA")
    del img
    lowest, _ = cast(tuple[int, int], rgba.getchannel("A").getextrema())
    see_through = lowest < 255
    rgba = _capped(rgba)  # Pillow resizes RGBA premultiplied: hidden colours do not leak
    white = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    rgb = Image.alpha_composite(white, rgba).convert("RGB")
    return rgb, rgba if see_through else None


def _eight_bit(img: Image.Image) -> Image.Image:
    """A grey image of more than 8 bits (16-bit PNG or TIFF, 32-bit integer or float TIFF) as
    8-bit grey, its range scaled: Pillow's own conversion clips it at 255, nearly all white.
    A 16-bit grey PNG's transparent grey becomes an alpha channel."""
    if img.mode not in ("I", "F") and not img.mode.startswith("I;16"):
        return img
    a = np.nan_to_num(np.asarray(img).astype(np.float32), nan=0.0, posinf=0.0, neginf=0.0)
    low, high = (float(a.min()), float(a.max())) if a.size else (0.0, 0.0)
    if img.mode.startswith("I;16"):
        top, bottom = 65535.0, 0.0
    elif img.mode == "F" and low >= 0 and high <= 1:
        top, bottom = 1.0, 0.0
    elif img.mode == "F" and low >= 0 and high <= 255:
        top, bottom = 255.0, 0.0
    elif img.mode == "I" and low >= 0 and high <= 255:
        top, bottom = 255.0, 0.0  # 8-bit values stored as 32-bit integers
    elif img.mode == "I" and low >= 0 and high <= 65535:
        top, bottom = 65535.0, 0.0  # a 16-bit grey read as 32-bit integers
    else:
        top, bottom = high, low
    span = top - bottom or 1.0
    grey = Image.fromarray(np.rint(np.clip((a - bottom) / span, 0, 1) * 255).astype(np.uint8))
    hidden = img.info.get("transparency")
    if isinstance(hidden, int) and img.mode != "F":
        alpha = Image.fromarray(np.where(np.asarray(img) == hidden, 0, 255).astype(np.uint8))
        return Image.merge("LA", (grey, alpha))
    return grey


def _capped(img: Image.Image) -> Image.Image:
    w, h = img.size
    k = MAX_SIDE / max(w, h)
    if k >= 1:
        return img
    return img.resize((max(1, round(w * k)), max(1, round(h * k))), Image.Resampling.LANCZOS)


def load_transparent(data: bytes) -> Image.Image | None:
    """The image with its alpha channel, if it has transparency; None otherwise (ENT-1)."""
    return load(data)[1]


def opaque(img: Image.Image, params: ImageParams) -> np.ndarray:
    """ENT-1: the pixels of the framed image that belong to the drawing."""
    return np.asarray(frame(img.getchannel("A"), params)) >= OPAQUE


def load_image(data: bytes) -> Image.Image:
    """RGB image; transparent areas count as white (the colours of GEN-12, sketches)."""
    return load(data)[0]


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


def fill_transparent(img: Image.Image, tick: Tick = no_tick) -> Image.Image:
    """ENT-1: the grey of an RGBA image, out of the drawing where transparent: there it takes
    the grey of the nearest opaque pixel, smoothed, so the edge of the transparency makes no
    step of grey for the techniques to draw. Done at the image's imported size, before any
    resize mixes in the colours hidden under the transparency."""
    grey = img.convert("RGB").convert("L")
    inside = np.asarray(img.getchannel("A")) >= OPAQUE
    if not inside.any() or inside.all():
        return grey
    # scipy lets go of the interpreter: run in a worker, a cancel stops waiting (ARC-3)
    edt = partial(
        ndimage.distance_transform_edt, ~inside, return_distances=False, return_indices=True
    )
    rows, cols = in_worker(edt, tick, FILL_STAGE, 0.0)
    values = np.asarray(grey)
    near = values[rows, cols]
    del rows, cols
    tick(FILL_STAGE, 0.6)
    blur = partial(ndimage.gaussian_filter, near, FILL_BLUR, output=np.float32)
    del near
    smooth = in_worker(blur, tick, FILL_STAGE, 0.6)
    del blur
    tick(FILL_STAGE, 0.9)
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
