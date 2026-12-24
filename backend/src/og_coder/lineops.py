"""Operations on lists of lines in mm, used by the composition and its modifiers:
resampling, cutting by a region, and the silhouette of a set of lines."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np
import shapely
from numba import njit
from PIL import Image, ImageDraw
from scipy import ndimage
from shapely.geometry.base import BaseGeometry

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
    z, line, vertex = _resample(pts, lid, float(step))
    return Points(z, line, vertex)


@njit(cache=True)
def _resample(
    pts: np.ndarray, lid: np.ndarray, step: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Each segment of a line cut in as few equal parts as keep them within `step`; the
    last point of each line closes it. One pass to count, one to fill: a dense drawing
    gives tens of millions of points."""
    m = len(pts)
    counts = np.ones(m - 1, dtype=np.int64)
    total = 1
    for i in range(m - 1):
        if lid[i] == lid[i + 1]:
            c = int(np.ceil(abs(pts[i + 1] - pts[i]) / step))
            counts[i] = max(c, 1)
        total += counts[i]
    z = np.empty(total, dtype=np.complex128)
    line = np.empty(total, dtype=np.int64)
    vertex = np.empty(total, dtype=np.bool_)
    o = 0
    for i in range(m - 1):
        a = pts[i]
        d = pts[i + 1] - a if lid[i] == lid[i + 1] else 0j
        c = counts[i]
        for k in range(c):
            z[o] = a + d * (k / c)
            line[o] = lid[i]
            vertex[o] = k == 0
            o += 1
    z[o] = pts[m - 1]
    line[o] = lid[m - 1]
    vertex[o] = True
    return z, line, vertex


def unflatten(pts: Points, keep: np.ndarray | None = None, thin: bool = False) -> list[Line]:
    """Lines back from points: runs of kept points of one line, of two points at least.
    `thin` keeps only the original vertices and the ends of each run. Worked out on every
    point at once, then split in one go."""
    idx = np.flatnonzero(keep) if keep is not None else np.arange(len(pts.z))
    if len(idx) < 2:
        return []
    breaks = np.flatnonzero((np.diff(idx) != 1) | (pts.line[idx[1:]] != pts.line[idx[:-1]])) + 1
    starts = np.concatenate([[0], breaks])
    ends = np.concatenate([breaks, [len(idx)]])
    sizes = ends - starts
    run = np.repeat(np.arange(len(sizes)), sizes)
    chosen = (sizes >= 2)[run]
    if thin:
        ends_too = pts.vertex[idx].copy()
        ends_too[starts] = True
        ends_too[ends - 1] = True
        chosen &= ends_too
    kept = idx[chosen]
    if not len(kept):
        return []
    counts = np.bincount(run[chosen], minlength=len(sizes))
    counts = counts[counts > 0]
    return np.split(pts.z[kept], np.cumsum(counts)[:-1])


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


def grid_region(mask: np.ndarray, step: float, origin: tuple[float, float] = (0.0, 0.0)) -> Region:
    """The region of a boolean grid whose cells are `step` mm, the first at `origin`."""
    x0, y0 = origin
    rows, cols = mask.shape

    def inside(z: np.ndarray) -> np.ndarray:
        col = np.floor((z.real - x0) / step).astype(np.int64)
        row = np.floor((z.imag - y0) / step).astype(np.int64)
        on = (col >= 0) & (col < cols) & (row >= 0) & (row < rows)
        out = np.zeros(np.shape(z), dtype=bool)
        out[on] = mask[row[on], col[on]]
        return out

    return inside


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


# --- solid fill for wide pens (markers, highlighters) -------------------------------------

JOIN_SPACINGS = 2.0  # a stroke ending this many spacings from another's start, inside, joins it


def shapes(lines: Sequence[Line], widen: float = 0.0) -> BaseGeometry:
    """The region of a set of lines as polygons: its closed lines, filled, a closed line
    inside another making a hole in it (and one inside that hole an island); with `widen`,
    every line widened by that much."""
    polys = []
    for ln in lines:
        if is_closed(ln):
            poly = shapely.make_valid(shapely.Polygon(np.column_stack([ln.real, ln.imag])))
            polys += _polygons(poly)
    region: BaseGeometry = shapely.GeometryCollection()
    if polys:
        # depth: how many other shapes hold this one; even depths are filled, odd are holes
        inner, outer = shapely.STRtree(polys).query(polys, predicate="within")
        nested = inner != outer
        inner, outer = inner[nested], outer[nested]
        depth = np.bincount(inner, minlength=len(polys))
        parts = []
        for i in np.flatnonzero(depth % 2 == 0):
            holes = inner[(outer == i) & (depth[inner] == depth[i] + 1)]
            parts.append(shapely.difference(polys[i], shapely.union_all([polys[h] for h in holes])))
        region = shapely.union_all(parts)
    if widen > 0:
        strokes = [
            shapely.LineString(np.column_stack([ln.real, ln.imag])) for ln in lines if len(ln) >= 2
        ]
        region = shapely.union(region, shapely.union_all(shapely.buffer(strokes, widen)))
    return region


def mask_shapes(mask: np.ndarray, res: float, smooth: float = 0.0) -> BaseGeometry:
    """The region of a boolean grid of cells of `res` units as polygons, its outline smoothed
    over `smooth` units so that it keeps no staircase of pixels."""
    field = np.asarray(mask, dtype=np.float64)
    if smooth > 0:
        field = ndimage.gaussian_filter(field, smooth / res)
    return shapes(contours(field, res, 0.5))


def _polygons(geom: BaseGeometry) -> list[shapely.Polygon]:
    if isinstance(geom, shapely.Polygon):
        return [] if geom.is_empty else [geom]
    return [p for g in getattr(geom, "geoms", []) for p in _polygons(g)]


def _arc(z: np.ndarray, i1: int, t1: float, i2: int, t2: float) -> np.ndarray:
    """Along the ring of vertices z, forward from the point at edge i1, fraction t1, to the
    point at edge i2, fraction t2; the whole ring when they are the same point."""
    m = len(z)
    a = z[i1] + t1 * (z[(i1 + 1) % m] - z[i1])
    b = z[i2] + t2 * (z[(i2 + 1) % m] - z[i2])
    count = (i2 - i1) % m
    if count == 0 and t2 <= t1:
        count = m
    return np.concatenate([[a], z[(i1 + 1 + np.arange(count)) % m], [b]])


@dataclass
class _Stroke:
    parts: list[np.ndarray]
    stops: list[tuple[int, int]]  # (index in parts, crossing): where the pen is at a pass end

    def line(self) -> Line:
        z = np.concatenate(self.parts)
        keep = np.r_[True, np.abs(np.diff(z)) > 1e-9]
        return np.asarray(z[keep])


def _fill_polygon(
    poly: shapely.Polygon, turn: complex, spacing: float, outline: bool, zigzag: bool
) -> list[Line]:
    """Passes over one polygon, horizontal in the frame turned by `turn`, joined along its
    edge into as few strokes as the shape allows; lines back in the polygon's frame."""
    rings = [poly.exterior, *poly.interiors]
    zs = [(np.asarray(r.coords)[:-1] @ np.array([1.0, 1j])) * turn for r in rings]
    ys = np.concatenate([z.imag for z in zs])
    top, bottom = float(ys.min()), float(ys.max())
    eps = min(0.01 * spacing, (bottom - top) / 2)
    n = int(np.ceil((bottom - top - 2 * eps) / spacing)) + 1
    levels = np.linspace(top + eps, bottom - eps, n) if n > 1 else np.array([(top + bottom) / 2])

    # crossings of every ring with every pass: an edge from y0 to y1 holds the levels in
    # [min, max), so a pass through a vertex counts it once or twice, never an odd time
    found = []
    for r, z in enumerate(zs):
        y0 = z.imag
        y1 = np.roll(y0, -1)
        lo = np.searchsorted(levels, np.minimum(y0, y1))
        count = np.searchsorted(levels, np.maximum(y0, y1)) - lo
        edge = np.repeat(np.arange(len(z)), count)
        lvl = np.repeat(lo - np.cumsum(count) + count, count) + np.arange(int(count.sum()))
        t = (levels[lvl] - y0[edge]) / (y1[edge] - y0[edge])
        x = (z[edge] + t * (np.roll(z, -1)[edge] - z[edge])).real
        found.append((np.full(len(edge), r), edge, t, lvl, x))
    ring_of, edge_of, t_of, level_of, x_of = (np.concatenate(f) for f in zip(*found, strict=True))
    if len(x_of) < 2:
        return [np.append(zs[0], zs[0][:1]) * np.conj(turn)]

    # passes: the crossings of a level, paired from left to right (even-odd)
    order = np.lexsort((x_of, level_of))
    ends = order.reshape(-1, 2)
    seg_of = np.empty(len(order), dtype=np.int64)
    seg_of[order] = np.arange(len(order)) // 2
    other = np.empty(len(order), dtype=np.int64)
    other[ends[:, 0]], other[ends[:, 1]] = ends[:, 1], ends[:, 0]
    # neighbours along each ring: the arc between two consecutive crossings meets no pass,
    # so it joins two passes on next levels, or closes a pass (a cap) or two (a notch)
    nxt = np.empty(len(order), dtype=np.int64)
    prv = np.empty(len(order), dtype=np.int64)
    for r in range(len(zs)):
        mine = np.flatnonzero(ring_of == r)
        seq = mine[np.lexsort((t_of[mine], edge_of[mine]))]
        nxt[seq], prv[seq] = np.roll(seq, -1), np.roll(seq, 1)

    def point(c: int) -> complex:
        return complex(x_of[c], levels[level_of[c]])

    def near(c: int, forward: bool) -> int:
        return int(nxt[c] if forward else prv[c])

    drawn: set[int] = set()  # arcs drawn, by the crossing they leave forward

    def arc(c: int, forward: bool) -> np.ndarray:
        d = near(c, forward)
        a, b = (c, d) if forward else (d, c)
        drawn.add(a)
        z = zs[ring_of[c]]
        out = _arc(z, int(edge_of[a]), float(t_of[a]), int(edge_of[b]), float(t_of[b]))
        return out if forward else out[::-1]

    def cap(c: int) -> bool | None:
        """Direction of an arc not drawn yet from c to the other end of its pass."""
        for forward in (True, False):
            if near(c, forward) == other[c] and (c if forward else near(c, False)) not in drawn:
                return forward
        return None

    used = np.zeros(len(ends), dtype=bool)

    def leads(c: int) -> bool:
        return any(near(c, f) != other[c] and not used[seg_of[near(c, f)]] for f in (True, False))

    strokes: list[_Stroke] = []
    for s in range(len(ends)):
        if used[s]:
            continue
        used[s] = True
        a, b = int(ends[s, 0]), int(ends[s, 1])
        if not zigzag:
            strokes.append(_Stroke([np.array([point(a), point(b)])], [(0, a), (1, b)]))
            continue
        if not leads(b) and leads(a):
            a, b = b, a  # finish the first pass where the next one starts
        st = _Stroke([], [])
        start = None if outline else cap(b)
        if start is not None:
            st.parts.append(arc(b, start))  # the edge beyond the first pass
        st.stops.append((len(st.parts), a))
        st.parts.append(np.array([point(a), point(b)]))
        end, heading = b, 1
        while True:
            best: tuple[int, int, bool] | None = None
            for forward in (True, False):
                c = near(end, forward)
                if c == other[end] or used[seg_of[c]]:
                    continue
                step = int(level_of[c] - level_of[end])
                rank = 0 if step == heading else 1 if step == 0 else 2
                if best is None or rank < best[0]:
                    best = (rank, c, forward)
            if best is None:
                last = None if outline else cap(end)
                if last is not None:
                    st.parts.append(arc(end, last))  # the edge beyond the last pass
                st.stops.append((len(st.parts), end))
                break
            _, c, forward = best
            st.stops.append((len(st.parts), end))
            st.parts.append(arc(end, forward))
            used[seg_of[c]] = True
            st.stops.append((len(st.parts), c))
            st.parts.append(np.array([point(c), point(int(other[c]))]))
            heading = int(level_of[c] - level_of[end]) or heading
            end = int(other[c])
        strokes.append(st)

    if outline:
        # each ring traced once, where a stroke starts on it (the passes then cover the
        # blot where the pen lands), else where a stroke goes by, else on its own
        inserts: list[list[tuple[int, np.ndarray]]] = [[] for _ in strokes]
        for r, z in enumerate(zs):
            spots = [
                (k > 0, i, k, c)
                for i, st in enumerate(strokes)
                for k, c in st.stops
                if ring_of[c] == r
            ]
            if spots:
                _, i, k, c = min(spots, key=lambda spot: spot[:2])
                e, t = int(edge_of[c]), float(t_of[c])
                inserts[i].append((k, _arc(z, e, t, e, t)))
            else:
                strokes.append(_Stroke([np.append(z, z[:1])], []))
        for st, ins in zip(strokes, inserts, strict=False):
            for k, ring_loop in sorted(ins, key=lambda x: -x[0]):
                st.parts.insert(k, ring_loop)
    return [st.line() * np.conj(turn) for st in strokes]


def _chain(strokes: list[Line], inside: BaseGeometry, reach: float) -> list[Line]:
    """Strokes joined end to start when they are near and the join stays inside."""
    shapely.prepare(inside)
    pending = list(strokes)
    out: list[Line] = []
    while pending:
        cur = pending.pop(0)
        while True:
            end = cur[-1]
            best: tuple[float, int, bool] | None = None
            for j, st in enumerate(pending):
                for rev in (False, True):
                    d = abs((st[-1] if rev else st[0]) - end)
                    if d <= reach and (best is None or d < best[0]):
                        best = (d, j, rev)
            if best is None:
                break
            d, j, rev = best
            nxt = pending[j][::-1] if rev else pending[j]
            join = shapely.LineString([(end.real, end.imag), (nxt[0].real, nxt[0].imag)])
            if d > 1e-9 and not inside.covers(join):
                break
            pending.pop(j)
            cur = np.concatenate([cur, nxt])
        out.append(cur)
    return out


def solid_fill(
    region: BaseGeometry,
    width: float,
    overlap: float = 0.15,
    angle: float = 0.0,
    outline: bool = False,
    zigzag: bool = True,
) -> list[Line]:
    """Lines that cover a region like a solid colour with a pen `width` wide (a marker, a
    highlighter). The ink stays inside: the passes run in the region inset by half the
    width, so parts thinner than the pen are left out. Passes are `angle` degrees from the
    x axis, `overlap` (0 to 0.9) of the width over each other. With `zigzag` the passes of
    a piece of the region are one back-and-forth stroke, joined along its edge, which they
    also cover: each lift leaves a blot. Without it, every pass goes the same way.
    `outline` traces the edge first, from where the passes then start."""
    if width <= 0 or region.is_empty:
        return []
    spacing = width * (1 - float(np.clip(overlap, 0.0, 0.9)))
    tidy = 0.05 * width  # slivers and spikes of the inset region, thinner than this, go
    inset = region.buffer(-width / 2).buffer(-tidy).buffer(tidy).simplify(0.01 * width)
    turn = np.exp(-1j * np.radians(angle))
    out: list[Line] = []
    for poly in _polygons(inset):
        strokes = _fill_polygon(poly, turn, spacing, outline, zigzag)
        if zigzag:
            strokes = _chain(strokes, poly.buffer(0.01 * spacing), JOIN_SPACINGS * spacing)
        out += strokes
    return out
