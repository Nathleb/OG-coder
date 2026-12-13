"""Cleanup (NET-2, NET-3, NET-4, NET-7) and optimisation (OPT-1, OPT-2, OPT-3).

Steps run in this order on every layer:
placement (fit, scale, offset) -> group (NET-7) -> smooth and simplify (NET-3) -> overlaps (NET-4)
-> minimum length (NET-2) -> merge (OPT-1) -> sort and reloop (OPT-2, OPT-3).

Placement runs first so that every length below is a length on the paper.
The minimum length filter runs after the steps that can shorten a line, so no
output line is shorter than it.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field, replace

import numpy as np
import shapely
from pydantic import BaseModel, Field
from scipy.spatial import cKDTree
from shapely import LineString, MultiLineString
from shapely.geometry.base import BaseGeometry
from shapely.ops import unary_union

from .model import Drawing, Line, line_length
from .progress import Tick, no_tick

SMOOTH_SIMPLIFY_MM = 0.02  # below what the pen can show


class CleanupParams(BaseModel):
    fit: bool = Field(False, description="Scale and centre the drawing in the sheet")
    margin: float = Field(10.0, ge=0, description="Margin used by fit, mm")
    scale: float = Field(100.0, gt=0, description="PLA-1: size in %, around the drawing centre")
    offset_x: float = Field(0.0, description="PLA-1: shift to the right, mm")
    offset_y: float = Field(0.0, description="PLA-1: shift upwards (machine Y), mm")
    group_tolerance: float = Field(0.0, ge=0, description="NET-7: join ends closer than this, mm")
    smooth: int = Field(0, ge=0, le=5, description="NET-3: smoothing passes")
    simplify: float = Field(0.0, ge=0, description="NET-3: simplification tolerance, mm")
    overlap_tolerance: float = Field(0.0, ge=0, description="NET-4: 0 disables, mm")
    min_length: float = Field(0.0, ge=0, description="NET-2: shorter lines are removed, mm")
    merge_tolerance: float = Field(0.05, ge=0, description="OPT-1: linemerge tolerance, mm")
    sort: bool = Field(True, description="OPT-2: order lines to reduce travel")
    reloop: bool = Field(True, description="OPT-3: start closed lines near the pen")


@dataclass
class CleanupResult:
    drawing: Drawing
    removed: Drawing  # lines and pieces deleted by NET-2 and NET-4, for display
    transform: Transform  # placement applied to the input
    steps: list[Step]  # APE-7: output of each step, in order, ending with "result"


Frame = tuple[float, float, float, float]  # x0, y0, x1, y1 in mm


@dataclass(frozen=True)
class Transform:
    """p -> p * k + t, on complex points in mm."""

    k: float = 1.0
    t: complex = 0j

    def then(self, k: float, t: complex) -> Transform:
        return Transform(self.k * k, self.t * k + t)

    def frame(self, f: Frame) -> Frame:
        a = complex(f[0], f[1]) * self.k + self.t
        b = complex(f[2], f[3]) * self.k + self.t
        return (a.real, a.imag, b.real, b.imag)


def placement(frame: Frame, params: CleanupParams, sheet: tuple[float, float]) -> Transform:
    """Fit the frame to the sheet if asked, scale around its centre, then shift (PLA-1)."""
    width, height = sheet
    tr = Transform()
    if params.fit:
        x0, y0, x1, y1 = frame
        w, h = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
        s = min(max(width - 2 * params.margin, 1e-9) / w, max(height - 2 * params.margin, 1e-9) / h)
        tr = Transform(s, complex((width - w * s) / 2, (height - h * s) / 2) - complex(x0, y0) * s)
        frame = tr.frame(frame)
    centre = complex((frame[0] + frame[2]) / 2, (frame[1] + frame[3]) / 2)
    k = params.scale / 100
    shift = complex(params.offset_x, -params.offset_y)  # page Y points down
    return tr.then(k, centre - centre * k + shift)


def _endpoints(lines: list[Line]) -> np.ndarray:
    """(2n, 2) array: row 2i is the start of line i, row 2i + 1 its end."""
    ends = np.empty(2 * len(lines), dtype=complex)
    ends[0::2] = [ln[0] for ln in lines]
    ends[1::2] = [ln[-1] for ln in lines]
    return np.column_stack([ends.real, ends.imag])


def _concat(parts: list[Line]) -> Line:
    out = [parts[0]]
    for seg in parts[1:]:
        out.append(seg[1:] if abs(out[-1][-1] - seg[0]) < 1e-9 else seg)
    return np.concatenate(out)


def place(
    drawing: Drawing,
    params: CleanupParams,
    sheet: tuple[float, float],
    frame: Frame | None = None,
) -> tuple[Drawing, Transform]:
    """Apply the placement. The frame defaults to the drawing bounds; for an image it is
    the whole image, so the image and its lines move together."""
    frame = frame or drawing.bounds()
    if frame is None:
        return drawing, Transform()
    tr = placement(frame, params, sheet)
    placed = [replace(la, lines=[ln * tr.k + tr.t for ln in la.lines]) for la in drawing.layers]
    return Drawing(placed), tr


def merge_lines(lines: list[Line], tolerance: float) -> list[Line]:
    return merge_lines_marked(lines, tolerance)[0]


def merge_lines_marked(lines: list[Line], tolerance: float) -> tuple[list[Line], list[bool]]:
    """Join lines whose ends are within `tolerance`, flipping them when needed.

    Same result as vpype's linemerge, but the closest pairs of ends are joined
    first and all pairs come from one KD-tree query, which keeps it fast on
    tens of thousands of lines.
    """
    lines = [ln for ln in lines if len(ln) >= 1]
    n = len(lines)
    if tolerance <= 0 or n < 2:
        return lines, [False] * n
    ends = _endpoints(lines)
    pairs = cKDTree(ends).query_pairs(tolerance, output_type="ndarray")
    pairs = pairs[pairs[:, 0] // 2 != pairs[:, 1] // 2]
    if not len(pairs):
        return lines, [False] * n
    gaps = np.hypot(*(ends[pairs[:, 0]] - ends[pairs[:, 1]]).T)
    link = np.full(2 * n, -1)
    parent = np.arange(n)

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for a, b in pairs[np.argsort(gaps, kind="stable")].tolist():
        if link[a] >= 0 or link[b] >= 0:
            continue
        ra, rb = root(a // 2), root(b // 2)
        if ra == rb:  # would close a chain on itself
            continue
        link[a], link[b] = b, a
        parent[ra] = rb

    out: list[Line] = []
    joined: list[bool] = []
    visited = np.zeros(n, dtype=bool)
    for i in range(n):
        if visited[i] or (link[2 * i] >= 0 and link[2 * i + 1] >= 0):
            continue
        e = 2 * i if link[2 * i] < 0 else 2 * i + 1  # enter by the free end
        parts = []
        while True:
            visited[e // 2] = True
            parts.append(lines[e // 2] if e % 2 == 0 else lines[e // 2][::-1])
            nxt = link[e ^ 1]
            if nxt < 0:
                break
            e = int(nxt)
        out.append(_concat(parts))
        joined.append(len(parts) > 1)
    return out, joined


def filter_short(lines: list[Line], min_length: float) -> tuple[list[Line], list[Line]]:
    if min_length <= 0:
        return lines, []
    kept: list[Line] = []
    removed: list[Line] = []
    for ln in lines:
        (kept if line_length(ln) >= min_length else removed).append(ln)
    return kept, removed


def is_closed(line: Line, tolerance: float = 1e-6) -> bool:
    return len(line) > 2 and abs(line[0] - line[-1]) <= tolerance


def chaikin(line: Line, passes: int) -> Line:
    closed = is_closed(line)
    for _ in range(passes):
        if len(line) < 3:
            return line
        a, b = line[:-1], line[1:]
        q, r = 0.75 * a + 0.25 * b, 0.25 * a + 0.75 * b
        inner = np.empty(2 * len(a), dtype=complex)
        inner[0::2], inner[1::2] = q, r
        if closed:
            line = np.concatenate([inner, inner[:1]])
        else:
            line = np.concatenate([line[:1], inner[1:-1], line[-1:]])
    return line


def simplify(line: Line, tolerance: float) -> Line:
    if tolerance <= 0 or len(line) < 3:
        return line
    geom = LineString(np.column_stack([line.real, line.imag])).simplify(
        tolerance, preserve_topology=False
    )
    xy = np.asarray(geom.coords)
    return xy[:, 0] + 1j * xy[:, 1] if len(xy) >= 2 else line


def _parts(geom: BaseGeometry) -> list[LineString]:
    if geom.is_empty:
        return []
    if isinstance(geom, LineString):
        return [geom]
    if isinstance(geom, MultiLineString):
        return list(geom.geoms)
    return [g for g in getattr(geom, "geoms", []) if isinstance(g, LineString)]


def _to_line(geom: LineString) -> Line:
    xy = np.asarray(geom.coords)
    return xy[:, 0] + 1j * xy[:, 1]


def remove_overlaps(
    lines: list[Line], tolerance: float, tick: Tick = no_tick
) -> tuple[list[Line], list[Line]]:
    """Drop the parts of each line that run within `tolerance` of an earlier line."""
    if tolerance <= 0:
        return lines, []
    cell = max(10 * tolerance, 5.0)
    grid: dict[tuple[int, int], list[int]] = defaultdict(list)
    buffers: list[BaseGeometry] = []
    kept: list[Line] = []
    removed: list[Line] = []

    def cells(geom: BaseGeometry) -> list[tuple[int, int]]:
        x0, y0, x1, y1 = geom.bounds
        i0, j0 = int((x0 - tolerance) // cell), int((y0 - tolerance) // cell)
        i1, j1 = int((x1 + tolerance) // cell), int((y1 + tolerance) // cell)
        return [(i, j) for i in range(i0, i1 + 1) for j in range(j0, j1 + 1)]

    for n, ln in enumerate(lines):
        if n % 500 == 0:
            tick("Superpositions", n / len(lines))
        geom = LineString(np.column_stack([ln.real, ln.imag]))
        near = list({i for c in cells(geom) for i in grid.get(c, ())})
        hits: list[BaseGeometry] = []
        if near:
            candidates = np.array([buffers[i] for i in near], dtype=object)
            hits = list(candidates[shapely.intersects(candidates, geom)])
        if hits:
            cover = unary_union(hits)
            rest = _parts(geom.difference(cover))
            removed.extend(_to_line(p) for p in _parts(geom.intersection(cover)))
        else:
            rest = [geom]
        for part in rest:
            if part.length <= tolerance:
                removed.append(_to_line(part))
                continue
            kept.append(ln if part is geom else _to_line(part))
            buffers.append(part.buffer(tolerance, quad_segs=2))
            for c in cells(part):
                grid[c].append(len(buffers) - 1)
    return kept, removed


def rotate_to_nearest(line: Line, pos: complex) -> Line:
    k = int(np.argmin(np.abs(line[:-1] - pos)))
    if k == 0:
        return line
    return np.concatenate([line[k:-1], line[:k], line[k : k + 1]])


def sort_lines(lines: list[Line], start: complex, reloop: bool) -> tuple[list[Line], complex]:
    """Greedy nearest-end ordering, flipping lines when their end is closer (linesort)."""
    n = len(lines)
    if not n:
        return lines, start
    all_ends = _endpoints(lines)
    used = np.zeros(n, dtype=bool)
    pos = start
    out: list[Line] = []
    tree_rows = np.arange(2 * n)
    tree = cKDTree(all_ends)
    stale = 0
    while len(out) < n:
        if stale > len(tree_rows) // 2:  # rebuild without the used lines
            tree_rows = np.flatnonzero(~used[np.arange(2 * n) // 2])
            tree = cKDTree(all_ends[tree_rows])
            stale = 0
        k = min(8, len(tree_rows))
        while True:
            _, hits = tree.query([pos.real, pos.imag], k=k)
            rows = tree_rows[np.atleast_1d(hits)]
            free = rows[~used[rows // 2]]
            if len(free) or k == len(tree_rows):
                break
            k = min(4 * k, len(tree_rows))
        row = int(free[0])
        used[row // 2] = True
        stale += 2
        line = lines[row // 2] if row % 2 == 0 else lines[row // 2][::-1]
        if reloop and is_closed(line):
            line = rotate_to_nearest(line, pos)
        out.append(line)
        pos = line[-1]
    return out, pos


@dataclass
class Step:
    """Output of one pipeline step, per layer, with what the step changed (APE-7)."""

    id: str
    label: str
    lines: list[list[Line]] = field(default_factory=list)
    removed: list[list[Line]] = field(default_factory=list)  # deleted by this step
    joined: list[list[Line]] = field(default_factory=list)  # output lines made by joining


class _Recorder:
    def __init__(self) -> None:
        self.steps: dict[str, Step] = {}

    def __call__(
        self,
        step_id: str,
        label: str,
        lines: list[Line],
        removed: list[Line] | None = None,
        joined: list[Line] | None = None,
    ) -> None:
        step = self.steps.setdefault(step_id, Step(step_id, label))
        step.lines.append(lines)
        step.removed.append(removed or [])
        step.joined.append(joined or [])


def _joins(lines: list[Line], tolerance: float) -> tuple[list[Line], list[Line]]:
    out, joined = merge_lines_marked(lines, tolerance)
    return out, [ln for ln, j in zip(out, joined, strict=True) if j]


def clean_lines(
    lines: list[Line],
    params: CleanupParams,
    record: _Recorder | None = None,
    tick: Tick = no_tick,
) -> tuple[list[Line], list[Line]]:
    """Steps NET-7 to OPT-1 on one layer. Returns kept and removed lines."""
    rec = record or _Recorder()
    rec("input", "Entrée", lines)
    if params.group_tolerance > 0:
        tick("Regroupement", None)
        lines, joined = _joins(lines, params.group_tolerance)
        rec("group", "Regroupement", lines, joined=joined)
    if params.smooth or params.simplify:
        # each smoothing pass doubles the points: always simplify a little after it
        tolerance = max(params.simplify, SMOOTH_SIMPLIFY_MM) if params.smooth else params.simplify
        tick("Lissage et simplification", None)
        lines = [simplify(chaikin(ln, params.smooth), tolerance) for ln in lines]
        rec("smooth", "Lissage et simplification", lines)
    lines, overlapped = remove_overlaps(lines, params.overlap_tolerance, tick)
    if params.overlap_tolerance > 0:
        rec("overlaps", "Superpositions", lines, removed=overlapped)
    lines, short = filter_short(lines, params.min_length)
    if params.min_length > 0:
        rec("min_length", "Longueur minimale", lines, removed=short)
    if params.merge_tolerance > 0:
        tick("Fusion", None)
        lines, joined = _joins(lines, params.merge_tolerance)
        rec("merge", "Fusion", lines, joined=joined)
    return lines, overlapped + short


def run_cleanup(
    drawing: Drawing,
    params: CleanupParams,
    sheet: tuple[float, float],
    frame: Frame | None = None,
    tick: Tick = no_tick,
) -> CleanupResult:
    height = sheet[1]
    drawing, transform = place(drawing, params, sheet, frame)
    pen = complex(0, height)  # machine origin, bottom-left of the sheet
    out_layers, removed_layers = [], []
    record = _Recorder()
    for layer in drawing.layers:
        kept, removed = clean_lines(layer.lines, params, record, tick)
        if params.sort:
            tick("Ordre des tracés", None)
            kept, pen = sort_lines(kept, pen, params.reloop)
        record("result", "Résultat", kept)
        out_layers.append(replace(layer, lines=kept))
        removed_layers.append(replace(layer, lines=removed))
    if not drawing.layers:  # nothing drawn (an empty composition): the steps exist, empty
        for step_id, label in (("input", "Entrée"), ("result", "Résultat")):
            record.steps[step_id] = Step(step_id, label)
    return CleanupResult(
        Drawing(out_layers), Drawing(removed_layers), transform, list(record.steps.values())
    )
