"""Operations on lists of lines in mm, used by the composition and its modifiers:
resampling, cutting by a region, and the silhouette of a set of lines."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

from .model import Line

Region = Callable[[np.ndarray], np.ndarray]  # complex points in mm -> inside, bool
CLOSED_MM = 0.3  # a line whose ends are this near is a closed shape
STROKE_MM = 0.4  # width of a stroke in a silhouette


@dataclass
class Points:
    """Lines flattened: every point, the line it belongs to, and whether it is a vertex of
    the original line (or a point added by resampling)."""

    z: np.ndarray
    line: np.ndarray
    vertex: np.ndarray


def flatten(lines: Sequence[Line], step: float | None = None) -> Points | None:
    """The points of the lines; with `step`, segments resampled to at most `step` mm."""
    kept = [np.asarray(ln, dtype=np.complex128) for ln in lines if len(ln) >= 2]
    if not kept:
        return None
    lengths = np.array([len(ln) for ln in kept])
    pts = np.concatenate(kept)
    lid = np.repeat(np.arange(len(kept)), lengths)
    if step is None:
        return Points(pts, lid, np.ones(len(pts), dtype=bool))
    a, b = pts[:-1], pts[1:]
    same = lid[:-1] == lid[1:]
    n = np.where(same, np.maximum(1, np.ceil(np.abs(b - a) / step)), 1).astype(np.int64)
    seg = np.repeat(np.arange(len(a)), n)
    k = np.arange(int(n.sum())) - np.repeat(np.cumsum(n) - n, n)
    t = np.where(same[seg], k / n[seg], 0.0)
    z = np.append(a[seg] + (b - a)[seg] * t, pts[-1])
    return Points(z, np.append(lid[:-1][seg], lid[-1]), np.append(k == 0, True))


def unflatten(pts: Points, keep: np.ndarray | None = None, thin: bool = False) -> list[Line]:
    """Lines back from points: runs of kept points of one line. `thin` keeps only the
    original vertices and the ends of each run."""
    idx = np.flatnonzero(keep) if keep is not None else np.arange(len(pts.z))
    if len(idx) < 2:
        return []
    breaks = np.flatnonzero((np.diff(idx) != 1) | (pts.line[idx[1:]] != pts.line[idx[:-1]])) + 1
    out: list[Line] = []
    for run in np.split(idx, breaks):
        if len(run) < 2:
            continue
        if thin:
            mask = pts.vertex[run].copy()
            mask[0] = mask[-1] = True
            run = run[mask]
        out.append(pts.z[run])
    return out


def map_points(
    lines: Sequence[Line], fn: Callable[[np.ndarray], np.ndarray], step: float
) -> list[Line]:
    """Every point moved by `fn` (complex in, complex out), lines resampled first so that a
    straight segment bends."""
    pts = flatten(lines, step)
    if pts is None:
        return []
    pts.z = np.asarray(fn(pts.z), dtype=np.complex128)
    return unflatten(pts)


def clip(
    lines: Sequence[Line], inside: Region, keep_inside: bool = True, step: float = 0.2
) -> list[Line]:
    """The parts of the lines inside the region, or outside it."""
    pts = flatten(lines, step)
    if pts is None:
        return []
    keep = np.asarray(inside(pts.z), dtype=bool)
    return unflatten(pts, keep if keep_inside else ~keep, thin=True)


def is_closed(ln: Line) -> bool:
    return len(ln) >= 4 and abs(ln[0] - ln[-1]) < CLOSED_MM


@dataclass
class Raster:
    """A region of the sheet as a grid of cells of `res` mm, origin at the sheet's corner."""

    mask: np.ndarray
    res: float

    def __call__(self, z: np.ndarray) -> np.ndarray:
        h, w = self.mask.shape
        col = np.floor(z.real / self.res).astype(np.int64)
        row = np.floor(z.imag / self.res).astype(np.int64)
        ok = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        out = np.zeros(z.shape, dtype=bool)
        out[ok] = self.mask[row[ok], col[ok]]
        return out

    def grown(self, mm: float) -> Raster:
        """The region widened by `mm`, or narrowed if negative."""
        if abs(mm) < self.res / 2:
            return self
        if mm > 0:
            mask = ndimage.distance_transform_edt(~self.mask) * self.res <= mm
        else:
            mask = ndimage.distance_transform_edt(self.mask) * self.res > -mm
        return Raster(np.asarray(mask), self.res)


def grid(width: float, height: float, res: float) -> np.ndarray:
    """Centres of the cells of a raster of the sheet, complex."""
    w, h = max(1, int(np.ceil(width / res))), max(1, int(np.ceil(height / res)))
    xs, ys = np.meshgrid((np.arange(w) + 0.5) * res, (np.arange(h) + 0.5) * res)
    return np.asarray(xs + 1j * ys)


def silhouette(
    lines: Sequence[Line],
    width: float,
    height: float,
    res: float,
    strokes: bool = True,
    solid: bool = True,
) -> Raster:
    """What a set of lines covers: with `solid` the inside of its closed shapes, and with
    `strokes` the width of the pen along every line."""
    w, h = max(1, int(np.ceil(width / res))), max(1, int(np.ceil(height / res)))
    img = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(img)
    pen = max(1, round(STROKE_MM / res))
    for ln in lines:
        if len(ln) < 2:
            continue
        flat = np.column_stack([ln.real / res, ln.imag / res]).ravel().tolist()
        if solid and is_closed(ln):
            draw.polygon(flat, fill=255)
        if strokes:
            draw.line(flat, fill=255, width=pen)
    return Raster(np.asarray(img) > 0, res)


def region_raster(inside: Region, width: float, height: float, res: float) -> Raster:
    z = grid(width, height, res)
    return Raster(np.asarray(inside(z), dtype=bool).reshape(z.shape), res)


def contours(mask: np.ndarray, res: float, level: float = 0.5) -> list[Line]:
    """The outlines of a boolean or grey grid of cells of `res` mm, closed where they can."""
    from skimage import measure

    padded = np.pad(np.asarray(mask, dtype=np.float64), 1, constant_values=0.0)
    out: list[Line] = []
    for c in measure.find_contours(padded, level):
        if len(c) >= 3:
            out.append(((c[:, 1] - 0.5) + 1j * (c[:, 0] - 0.5)) * res)
    return out


def hatch(
    width: float, height: float, spacing: float, angle_deg: float, centre: complex | None = None
) -> list[Line]:
    """Parallel lines over the whole sheet."""
    c = centre if centre is not None else complex(width / 2, height / 2)
    reach = float(np.hypot(width, height))
    rot = np.exp(1j * np.radians(angle_deg))
    out: list[Line] = []
    for k in np.arange(-reach / 2, reach / 2 + spacing, max(spacing, 0.05)):
        out.append(c + rot * np.array([-reach / 2 + 1j * k, reach / 2 + 1j * k]))
    return out


def offset(ln: Line, distance: float) -> Line:
    """The line moved sideways by `distance` mm, along its normals."""
    if len(ln) < 2:
        return ln
    d = np.gradient(ln)
    norm = np.abs(d)
    norm[norm == 0] = 1.0
    return np.asarray(ln + 1j * d / norm * distance)
