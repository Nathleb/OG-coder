"""Thumbnails: lines drawn into a small transparent PNG, in one dark ink.

Shared by `scripts/thumbnails.py`, which renders the static pictures of the techniques,
effects, modifiers and examples into `frontend/public/thumbs/`, and by the API, which draws
the sketches of the user's folder on demand and keeps them on disk (`SketchThumbs`).
"""

from __future__ import annotations

import hashlib
import io
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from .documents import _limited, load_with_limit
from .model import Drawing, Line
from .profiles import config_dir
from .sketch import Sheet, SketchError, run_sketch

INK = (0x1D, 0x24, 0x33)  # dark ink of the light theme; the dark theme inverts the picture
SIZE = (240, 170)  # px, the aspect of the default sheet
SUPERSAMPLE = 4  # drawn this many times larger, then reduced: antialiased lines
STROKE = 1.0  # px at the final size
MARGIN = 4  # px around the frame
ALPHA_LEVELS = 16  # of the antialiased ink
VERSION = "1"  # part of the cache key: bump when the rendering changes

Frame = tuple[float, float, float, float]  # x0, y0, x1, y1 in mm


def render_lines(
    lines: list[Line],
    frame: Frame,
    size: tuple[int, int] = SIZE,
    stroke: float = STROKE,
) -> Image.Image:
    """The lines (mm) inside `frame`, fitted and centred in `size`: RGBA, transparent
    paper, ink alpha antialiased."""
    k = SUPERSAMPLE
    w, h = size[0] * k, size[1] * k
    x0, y0, x1, y1 = frame
    m = MARGIN * k * size[0] / SIZE[0]
    scale = min((w - 2 * m) / max(x1 - x0, 1e-9), (h - 2 * m) / max(y1 - y0, 1e-9))
    ox = (w - (x1 - x0) * scale) / 2 - x0 * scale
    oy = (h - (y1 - y0) * scale) / 2 - y0 * scale
    mask = Image.new("L", (w, h), 0)
    pen = ImageDraw.Draw(mask)
    width = max(1, round(stroke * k))
    r = width / 2
    for ln in lines:
        if len(ln) == 0:
            continue
        xs = ln.real * scale + ox
        ys = ln.imag * scale + oy
        pts = np.column_stack([xs, ys])
        if len(pts) == 1 or np.ptp(pts, axis=0).max() < width:
            # a dot, or a line shorter than the pen: a round spot
            cx, cy = pts.mean(axis=0)
            pen.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
            continue
        pen.line(pts.ravel().tolist(), fill=255, width=width, joint="curve")
    alpha = mask.reduce(k)
    out = Image.new("RGBA", size, (*INK, 0))
    out.putalpha(alpha)
    return out


def to_png(image: Image.Image) -> bytes:
    """A picture of `render_lines` as a small PNG: one colour, its alpha in a few levels,
    stored as a palette (about half the size of RGBA, the same to the eye)."""
    levels = ALPHA_LEVELS
    alpha = image.getchannel("A").point(lambda a: round(a * (levels - 1) / 255))
    indexed = Image.frombytes("P", alpha.size, alpha.tobytes())
    indexed.putpalette(list(INK) * levels)
    transparency = bytes(round(i * 255 / (levels - 1)) for i in range(levels))
    buf = io.BytesIO()
    indexed.save(buf, "PNG", optimize=True, transparency=transparency)
    return buf.getvalue()


def drawing_lines(drawing: Drawing) -> list[Line]:
    return [ln for layer in drawing.layers for ln in layer.lines]


def sketch_png(code: bytes, name: str, sheet: tuple[float, float]) -> bytes | None:
    """A sketch drawn at its default settings on `sheet`, with the time limits of the app;
    None when it fails or draws nothing."""
    try:
        loaded = load_with_limit(code.decode("utf-8", "replace"), name)
        drawing = _limited(lambda: run_sketch(loaded, {}, Sheet(*sheet), name))
    except SketchError:
        return None
    lines = drawing_lines(drawing)
    if not lines:
        return None
    return to_png(render_lines(lines, (0.0, 0.0, *sheet)))


class SketchThumbs:
    """Thumbnails of the sketches of the folder, kept on disk under the config dir, keyed by
    file name, modification time and size (and the sheet). A failure is kept too, as an
    empty file, so a broken sketch is not run again until it changes; an older picture of
    the same file is deleted when a new one is drawn."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or config_dir() / "thumbs" / "sketches"

    def get(self, path: Path, sheet: tuple[float, float]) -> bytes | None:
        st = path.stat()
        name = _digest(path.name)
        version = _digest(f"{VERSION}|{st.st_mtime_ns}|{st.st_size}|{sheet[0]}x{sheet[1]}")
        cached = self.root / f"{name}-{version}.png"
        if cached.exists():
            return cached.read_bytes() or None
        png = sketch_png(path.read_bytes(), path.name, sheet)
        self.root.mkdir(parents=True, exist_ok=True)
        for old in self.root.glob(f"{name}-*.png"):
            old.unlink(missing_ok=True)
        tmp = self.root / f"{name}-{version}.{threading.get_ident()}.tmp"  # one per request
        tmp.write_bytes(png or b"")
        tmp.replace(cached)
        return png


def _digest(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:12]
