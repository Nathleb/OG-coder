"""Cleanup (NET-2, NET-3, NET-4, NET-7) and optimisation (OPT-1, OPT-2, OPT-3).

Steps run in this order on every layer:
cut at the document's frame (PLA-3) -> placement (fit, scale, offset) -> cut at the sheet's
edge (PLA-3) -> group (NET-7) -> smooth and simplify (NET-3) -> overlaps (NET-4)
-> minimum length (NET-2) -> merge (OPT-1) -> sort and reloop (OPT-2, OPT-3).

OPT-5: the steps that do not change what the paper shows (overlaps, merge, ordering) each
have a time budget, STEP_BUDGET for all the layers together; past it the step is abandoned
and its input passes through, a valid drawing, and the result says which step was skipped.

Placement runs first so that every length below is a length on the paper; the frame cut
comes before it, so that fitting puts what the frame shows inside the margins.
The minimum length filter runs after the steps that can shorten a line, so no
output line is shorter than it; it runs again on the merge's output, whose network
cuts a line where another one's end lands in its middle.
"""

from __future__ import annotations

import hashlib
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from functools import partial
from itertools import pairwise
from typing import Literal, cast

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict, Field
from scipy.spatial import cKDTree
from shapely import LineString

from . import overlaps
from .cache import Lru
from .model import Drawing, Line, line_lengths
from .network import merge_network
from .ordering import greedy_order
from .progress import Tick, no_tick

STEP_BUDGET = 10.0  # s, OPT-5: what each optimisation step may take, all layers together
SMOOTH_SIMPLIFY_MM = 0.02  # below what the pen can show
SHEET_EPS = 1e-3  # mm: a point this close to the edge of the sheet is on it (as in stats)

Align = Literal["tl", "t", "tr", "l", "c", "r", "bl", "b", "br"]
# where an alignment puts the drawing in the margins: fraction of the free space, x then y
_ANCHOR: dict[str, tuple[float, float]] = {
    "tl": (0, 0), "t": (0.5, 0), "tr": (1, 0),
    "l": (0, 0.5), "c": (0.5, 0.5), "r": (1, 0.5),
    "bl": (0, 1), "b": (0.5, 1), "br": (1, 1),
}  # fmt: skip


class CleanupParams(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)  # NaN or Infinity from the API: 422
    fit: bool = Field(False, description="Scale the drawing to the sheet, inside the margin")
    margin: float = Field(10.0, ge=0, description="Margin used by fit, mm")
    align: Align = Field("c", description="PLA-1: where fit puts the drawing in the margins")
    rotation: float = Field(
        0.0, description="PLA-1: degrees, anticlockwise on the sheet, about the frame centre"
    )
    scale: float = Field(100.0, gt=0, description="PLA-1: size in %, around the drawing centre")
    offset_x: float = Field(0.0, description="PLA-1: shift to the right, mm")
    offset_y: float = Field(0.0, description="PLA-1: shift upwards (machine Y), mm")
    group_tolerance: float = Field(0.0, ge=0, description="NET-7: join ends closer than this, mm")
    smooth: int = Field(0, ge=0, le=5, description="NET-3: smoothing passes")
    simplify: float = Field(0.05, ge=0, description="NET-3: simplification tolerance, mm")
    overlap_tolerance: float = Field(0.0, ge=0, description="NET-4: 0 disables, mm")
    min_length: float = Field(0.0, ge=0, description="NET-2: shorter lines are removed, mm")
    merge_tolerance: float = Field(0.05, ge=0, description="OPT-1: linemerge tolerance, mm")
    sort: bool = Field(True, description="OPT-2: order lines to reduce travel")
    reloop: bool = Field(True, description="OPT-3: start closed lines near the pen")


# the settings that only place the drawing (PLA-1): what they do is the placement Transform
PLACEMENT_FIELDS = {"fit", "margin", "align", "rotation", "scale", "offset_x", "offset_y"}


@dataclass
class CleanupResult:
    drawing: Drawing
    removed: Drawing  # lines and pieces deleted by NET-2 and NET-4, for display
    transform: Transform  # placement applied to the input
    steps: list[Step]  # APE-7: output of each step, in order, ending with "result"
    placed: Drawing  # the input cut at its frame and placed, before the cut at the sheet
    skipped: list[str] = field(default_factory=list)  # OPT-5: the steps abandoned, in order
    # names this result while it is kept: what is made from it (the answer to the interface,
    # the G-code) is kept under it
    token: str = field(default_factory=lambda: uuid.uuid4().hex, compare=False)

    @property
    def warnings(self) -> list[str]:
        """OPT-5: what the user is told about the steps abandoned."""
        return [skip_message(step) for step in self.skipped]


# OPT-5: the steps with a time budget, what is lost when one is abandoned
BUDGETED = {
    "overlaps": ("Superpositions abandonnées", "les traits superposés restent"),
    "merge": ("Fusion abandonnée", "levées non optimisées"),
    "sort": ("Ordre des tracés abandonné", "trajets à vide non optimisés"),
}


def skip_message(step: str) -> str:
    what, lost = BUDGETED[step]
    return f"{what} après {STEP_BUDGET:.0f} s : dessin trop dense, {lost}."


class _OverBudget(Exception):
    pass


class _Budget:
    """OPT-5: the time each budgeted step has used, over the layers. A step checks its
    budget at its ticks; once over, it is abandoned for every layer."""

    def __init__(self, seconds: float, tick: Tick) -> None:
        self.seconds = seconds
        self.tick = tick
        self.used: dict[str, float] = {}
        self.skipped: list[str] = []

    def run[T](self, step: str, work: Callable[[Tick], T]) -> T | None:
        """`work` with a tick that also checks the step's budget; None once over it."""
        if step in self.skipped:
            return None
        start = time.monotonic()
        deadline = start + self.seconds - self.used.get(step, 0.0)

        def tick(stage: str, fraction: float | None = None) -> None:
            self.tick(stage, fraction)
            if time.monotonic() >= deadline:
                raise _OverBudget

        try:
            return work(tick)
        except _OverBudget:
            self.skipped.append(step)
            return None
        finally:
            self.used[step] = self.used.get(step, 0.0) + time.monotonic() - start


Frame = tuple[float, float, float, float]  # x0, y0, x1, y1 in mm


@dataclass(frozen=True)
class Transform:
    """p -> p * k + t, on complex points in mm; a complex k also rotates."""

    k: complex = 1.0
    t: complex = 0j

    @property
    def scale(self) -> float:
        return abs(self.k)

    def then(self, k: complex, t: complex) -> Transform:
        return Transform(self.k * k, self.t * k + t)

    def apply(self, p: complex) -> complex:
        return p * self.k + self.t

    def frame(self, f: Frame) -> Frame:
        """The frame placed, before its rotation: its centre moves, its sides scale."""
        c = self.apply(complex((f[0] + f[2]) / 2, (f[1] + f[3]) / 2))
        half = complex(f[2] - f[0], f[3] - f[1]) * self.scale / 2
        return (c.real - half.real, c.imag - half.imag, c.real + half.real, c.imag + half.imag)

    @property
    def angle(self) -> float:
        """Rotation in page space (Y down), radians: what a canvas rotates by."""
        return float(np.angle(self.k))


def placement(frame: Frame, params: CleanupParams, sheet: tuple[float, float]) -> Transform:
    """Rotate the frame about its centre, fit it to the margins at its alignment if asked,
    then scale around its centre and shift (PLA-1)."""
    width, height = sheet
    x0, y0, x1, y1 = frame
    w, h = max(x1 - x0, 1e-9), max(y1 - y0, 1e-9)
    centre = complex((x0 + x1) / 2, (y0 + y1) / 2)
    turned = params.rotation % 360 != 0
    # anticlockwise on the sheet is clockwise in page space, whose Y points down
    rot = complex(np.exp(-1j * np.radians(params.rotation))) if turned else 1.0
    rw = w * abs(rot.real) + h * abs(rot.imag)  # extent of the turned frame
    rh = w * abs(rot.imag) + h * abs(rot.real)
    tr = Transform(rot, centre - centre * rot) if turned else Transform()
    if params.fit:
        m = params.margin
        s = min(max(width - 2 * m, 1e-9) / rw, max(height - 2 * m, 1e-9) / rh)
        ax, ay = _ANCHOR[params.align]

        def corner(size: float, extent: float, anchor: float) -> float:
            if anchor == 0.5:
                return (size - extent * s) / 2
            return m if anchor == 0 else size - m - extent * s

        top_left = complex(corner(width, rw, ax), corner(height, rh, ay))
        if turned:
            tr = Transform(rot * s, top_left + complex(rw, rh) * s / 2 - centre * rot * s)
        else:
            tr = Transform(s, top_left - complex(x0, y0) * s)
    placed = tr.apply(centre)
    k = params.scale / 100
    shift = complex(params.offset_x, -params.offset_y)  # page Y points down
    return tr.then(k, placed - placed * k + shift)


def placed_by(
    frame: Frame, params: CleanupParams, sheet: tuple[float, float], content: Frame | None = None
) -> Transform:
    """The placement of a sheet of couches: fitting puts what they draw on, `content`, inside
    the margins (an image alone on the sheet fills them); the free size scales and turns the
    whole frame about its centre, wherever its couches are."""
    return placement(content if params.fit and content else frame, params, sheet)


@dataclass(frozen=True)
class PlacementInfo:
    """The placement as the free mode would give it, and the size of the frame on paper:
    what the interface keeps when the drawing leaves the fit mode (moved by hand)."""

    scale: float  # %, of the frame's own size
    offset_x: float  # mm, to the right
    offset_y: float  # mm, upwards
    width: float  # mm, the turned frame on the paper
    height: float


def placement_info(frame: Frame, tr: Transform) -> PlacementInfo:
    centre = complex((frame[0] + frame[2]) / 2, (frame[1] + frame[3]) / 2)
    shift = tr.apply(centre) - centre
    w, h = frame[2] - frame[0], frame[3] - frame[1]
    c, s = abs(np.cos(tr.angle)), abs(np.sin(tr.angle))
    return PlacementInfo(
        scale=tr.scale * 100,
        offset_x=shift.real,
        offset_y=-shift.imag,
        width=float((w * c + h * s) * tr.scale),
        height=float((w * s + h * c) * tr.scale),
    )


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
    content: Frame | None = None,
) -> tuple[Drawing, Transform]:
    """Apply the placement. The frame defaults to the drawing bounds; `content` is the part
    of it that fitting puts inside the margins (see `placed_by`)."""
    frame = frame or drawing.bounds()
    if frame is None:
        return drawing, Transform()
    tr = placed_by(frame, params, sheet, content)
    placed = [replace(la, lines=[ln * tr.k + tr.t for ln in la.lines]) for la in drawing.layers]
    return Drawing(placed), tr


def merge_lines(lines: list[Line], tolerance: float) -> list[Line]:
    return merge_lines_marked(lines, tolerance)[0]


def merge_lines_marked(
    lines: list[Line], tolerance: float, tick: Tick = no_tick
) -> tuple[list[Line], list[bool]]:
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

    for count, (a, b) in enumerate(pairs[np.argsort(gaps, kind="stable")].tolist()):
        if count % 100_000 == 0:
            tick("Regroupement", count / len(pairs))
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
    long = line_lengths(lines) >= min_length
    kept = [ln for ln, ok in zip(lines, long, strict=True) if ok]
    removed = [ln for ln, ok in zip(lines, long, strict=True) if not ok]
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


CHAIKIN_CHUNK = 5000  # lines between two ticks of the smoothing


def chaikin_many(lines: list[Line], passes: int, tick: Tick = no_tick) -> list[Line]:
    """`chaikin` on every line, a tick between chunks: a cancel stops it (ARC-3)."""
    out: list[Line] = []
    for i in range(0, max(len(lines), 1), CHAIKIN_CHUNK):
        tick("Lissage et simplification", None)
        out += [chaikin(ln, passes) for ln in lines[i : i + CHAIKIN_CHUNK]]
    return out


def simplify(line: Line, tolerance: float) -> Line:
    if tolerance <= 0 or len(line) < 3:
        return line
    geom = LineString(np.column_stack([line.real, line.imag])).simplify(
        tolerance, preserve_topology=False
    )
    xy = np.asarray(geom.coords)
    return xy[:, 0] + 1j * xy[:, 1] if len(xy) >= 2 else line


SIMPLIFY_CHUNK = 256  # points: Douglas-Peucker grows as the square of a winding line's size


SIMPLIFY_POINTS = 500_000  # points simplified in one GEOS call, between two ticks


def simplify_many(lines: list[Line], tolerance: float, tick: Tick = no_tick) -> list[Line]:
    """`simplify` on every line, in vectorised GEOS calls of about SIMPLIFY_POINTS points.
    A long line is simplified in pieces of SIMPLIFY_CHUNK points sharing their ends: on a
    spiral or a scribble the algorithm would otherwise take quadratic time. Every point
    stays within `tolerance`."""
    if tolerance <= 0 or not lines:
        return lines
    cum = np.cumsum([len(ln) for ln in lines])
    cuts = np.searchsorted(cum, np.arange(SIMPLIFY_POINTS, cum[-1], SIMPLIFY_POINTS))
    bounds = sorted({0, len(lines), *cuts.tolist()})
    out: list[Line] = []
    for i0, i1 in pairwise(bounds):
        tick("Lissage et simplification", i0 / len(lines))
        out += _simplify_group(lines[i0:i1], tolerance)
    return out


def _simplify_group(lines: list[Line], tolerance: float) -> list[Line]:
    todo = [i for i, ln in enumerate(lines) if len(ln) >= 3]
    if tolerance <= 0 or not todo:
        return lines
    pieces: list[Line] = []
    owner_of: list[int] = []  # the line of each piece
    for i in todo:
        ln = lines[i]
        starts = range(0, max(len(ln) - 1, 1), SIMPLIFY_CHUNK)
        for k in starts:
            pieces.append(ln[k : k + SIMPLIFY_CHUNK + 1])
            owner_of.append(i)
    pts = np.concatenate(pieces)
    index = np.repeat(np.arange(len(pieces)), [len(pc) for pc in pieces])
    geoms = shapely.simplify(
        shapely.linestrings(pts.real, pts.imag, indices=index), tolerance, preserve_topology=False
    )
    xy, owner = shapely.get_coordinates(geoms, return_index=True)
    cuts = np.searchsorted(owner, np.arange(1, len(pieces)))
    parts: dict[int, list[Line]] = {}
    for i, part in zip(owner_of, np.split(xy[:, 0] + 1j * xy[:, 1], cuts), strict=True):
        got = parts.setdefault(i, [])
        got.append(part if not got else part[1:])  # the shared end once
    out = list(lines)
    for i, got in parts.items():
        joined = np.concatenate(got)
        if len(joined) >= 2:
            out[i] = joined
    return out


def remove_overlaps(
    lines: list[Line], tolerance: float, tick: Tick = no_tick
) -> tuple[list[Line], list[Line]]:
    """Drop the parts of each line that run within `tolerance` of an earlier line."""
    if tolerance <= 0:
        return lines, []
    return overlaps.remove_overlaps([ln for ln in lines if len(ln)], tolerance, tick)


def rotate_to_nearest(line: Line, pos: complex) -> Line:
    k = int(np.argmin(np.abs(line[:-1] - pos)))
    if k == 0:
        return line
    return np.concatenate([line[k:-1], line[:k], line[k : k + 1]])


def sort_lines(
    lines: list[Line], start: complex, reloop: bool, tick: Tick = no_tick
) -> tuple[list[Line], complex]:
    """Greedy nearest-end ordering, flipping lines when their end is closer (linesort)."""
    n = len(lines)
    if not n:
        return lines, start
    pts = np.concatenate(lines)
    offsets = np.concatenate([[0], np.cumsum([len(ln) for ln in lines])])
    closed = np.array([is_closed(ln) for ln in lines], dtype=bool)
    rows, turns = greedy_order(
        _endpoints(lines),
        pts.real.copy(),
        pts.imag.copy(),
        offsets,
        closed,
        start.real,
        start.imag,
        reloop,
        tick,
    )
    out: list[Line] = []
    for row, k in zip(rows.tolist(), turns.tolist(), strict=True):
        line = lines[row // 2] if row % 2 == 0 else lines[row // 2][::-1]
        if k:
            line = np.concatenate([line[k:-1], line[:k], line[k : k + 1]])
        out.append(line)
    return out, out[-1][-1]


@dataclass
class Step:
    """Output of one pipeline step, per layer, with what the step changed (APE-7)."""

    id: str
    label: str
    lines: list[list[Line]] = field(default_factory=list)
    removed: list[list[Line]] = field(default_factory=list)  # deleted by this step
    joined: list[list[Line]] = field(default_factory=list)  # output lines made by joining
    skipped: bool = False  # OPT-5: abandoned past its time budget, on some layer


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
        skipped: bool = False,
    ) -> None:
        step = self.steps.setdefault(step_id, Step(step_id, label))
        step.lines.append(lines)
        step.removed.append(removed or [])
        step.joined.append(joined or [])
        step.skipped = step.skipped or skipped


def _joins(
    lines: list[Line], tolerance: float, network: bool = False, tick: Tick = no_tick
) -> tuple[list[Line], list[Line]]:
    """End to end (NET-7), or through the network of the lines that touch (OPT-1)."""
    out, joined = (merge_network if network else merge_lines_marked)(lines, tolerance, tick)
    return out, [ln for ln, j in zip(out, joined, strict=True) if j]


def _outside(lines: list[Line], rect: Frame) -> np.ndarray:
    """For each line, whether a point of it lies off the rectangle."""
    if not lines:
        return np.zeros(0, dtype=bool)
    counts = np.array([len(ln) for ln in lines])
    pts = np.concatenate(lines)
    x0, y0, x1, y1 = rect
    off = (
        (pts.real < x0 - SHEET_EPS)
        | (pts.imag < y0 - SHEET_EPS)
        | (pts.real > x1 + SHEET_EPS)
        | (pts.imag > y1 + SHEET_EPS)
    )
    starts = np.concatenate([[0], np.cumsum(counts)[:-1]])
    return np.add.reduceat(off, starts) > 0


CLIP_POINTS = 200_000  # points of lines cut at a rectangle between two ticks


def clip_to_rect(
    lines: list[Line], rect: Frame, tick: Tick = no_tick, stage: str = "Hors feuille"
) -> tuple[list[Line], list[Line]]:
    """The lines cut at the edge of a rectangle: what lies in it, and what was cut off.
    A line inside the rectangle is left as it is."""
    off = _outside(lines, rect)
    if not off.any():
        return lines, []
    kept = [ln for ln, o in zip(lines, off, strict=True) if not o]
    cut = [ln for ln, o in zip(lines, off, strict=True) if o]
    removed = [ln for ln in cut if len(ln) < 2]  # a dot off the rectangle is cut whole
    real = [ln for ln in cut if len(ln) >= 2]
    if not real:
        return kept, removed
    cum = np.cumsum([len(ln) for ln in real])
    cuts = np.searchsorted(cum, np.arange(CLIP_POINTS, cum[-1], CLIP_POINTS))
    bounds = sorted({0, len(real), *cuts.tolist()})
    inside: list[Line] = []
    for i0, i1 in pairwise(bounds):
        tick(stage, i0 / len(real))
        group = real[i0:i1]
        pts = np.concatenate(group)
        index = np.repeat(np.arange(len(group)), [len(ln) for ln in group])
        geoms = shapely.linestrings(pts.real, pts.imag, indices=index)
        inside += _drawn_lines(shapely.clip_by_rect(geoms, *rect))
        removed += _drawn_lines(shapely.difference(geoms, shapely.box(*rect)))
    return kept + inside, removed


def _drawn_lines(geoms: np.ndarray) -> list[Line]:
    """The lines of some geometries, in order: every part that is a line of some length."""
    parts = shapely.get_parts(geoms)
    parts = parts[(shapely.get_type_id(parts) == 1) & (shapely.length(parts) > 0)]
    if not len(parts):
        return []
    xy, owner = shapely.get_coordinates(parts, return_index=True)
    cuts = np.searchsorted(owner, np.arange(1, len(parts)))
    return list(np.split(xy[:, 0] + 1j * xy[:, 1], cuts))


def cut_to_frame(
    drawing: Drawing, frame: Frame | None, tick: Tick = no_tick
) -> tuple[Drawing, list[list[Line]]]:
    """PLA-3: the lines cut at the edge of their document's frame (a sketch's sheet, an
    image), so that the drawing is what its frame shows; and, per layer, what was cut off.
    Without a frame the drawing is its own bounds: nothing is cut."""
    if frame is None:
        return drawing, [[] for _ in drawing.layers]
    parts = [clip_to_rect(la.lines, frame, tick, "Cadre") for la in drawing.layers]
    kept = [replace(la, lines=p[0]) for la, p in zip(drawing.layers, parts, strict=True)]
    return Drawing(kept), [p[1] for p in parts]


class _Stages:
    """The steps of one layer's cleanup kept between computations: each is keyed by the key
    of its input and its own settings, so a change of one setting reruns its step and those
    after it, and a layer that did not change reruns nothing. Once a step is abandoned for
    lack of time (OPT-5), nothing after it is kept: its input passed through unchanged."""

    def __init__(self, memo: Lru | None, key: str) -> None:
        self.memo = memo
        self.key = key if memo is not None else ""

    def run[T](self, name: str, settings: object, work: Callable[[], T | None]) -> T | None:
        if self.memo is None or not self.key:
            return work()
        key = hashlib.sha1(f"{self.key}|{name}|{settings!r}".encode()).hexdigest()
        hit = self.memo.peek(key)
        if isinstance(hit, tuple):
            self.key = key
            return cast("T", hit[0])
        value = work()
        if value is None:  # abandoned: what follows works on its input, unchanged
            self.key = ""
            return None
        self.memo.put(key, (value,))
        self.key = key
        return value


def clean_lines(
    lines: list[Line],
    params: CleanupParams,
    record: _Recorder | None = None,
    tick: Tick = no_tick,
    budget: _Budget | None = None,
    stages: _Stages | None = None,
) -> tuple[list[Line], list[Line]]:
    """Steps NET-7 to OPT-1 on one layer. Returns kept and removed lines."""
    rec = record or _Recorder()
    budget = budget or _Budget(STEP_BUDGET, tick)
    run = (stages or _Stages(None, "")).run
    if params.group_tolerance > 0:
        tick("Regroupement", None)
        gt, before = params.group_tolerance, lines
        grouped = run("group", gt, lambda: _joins(before, gt, tick=tick))
        assert grouped is not None
        lines, joined = grouped
        rec("group", "Regroupement", lines, joined=joined)
    if params.smooth or params.simplify:
        # each smoothing pass doubles the points: always simplify a little after it
        tolerance = max(params.simplify, SMOOTH_SIMPLIFY_MM) if params.smooth else params.simplify
        before = lines
        smoothed = run(
            "smooth",
            (params.smooth, tolerance),
            lambda: simplify_many(chaikin_many(before, params.smooth, tick), tolerance, tick),
        )
        assert smoothed is not None
        lines = smoothed
        rec("smooth", "Lissage et simplification", lines)
    overlapped: list[Line] = []
    if params.overlap_tolerance > 0:
        tol, before = params.overlap_tolerance, lines
        done = run(
            "overlaps",
            tol,
            lambda: budget.run("overlaps", lambda t: remove_overlaps(before, tol, t)),
        )
        if done is not None:
            lines, overlapped = done
        rec("overlaps", "Superpositions", lines, removed=overlapped, skipped=done is None)
    before = lines
    filtered = run("min_length", params.min_length, lambda: filter_short(before, params.min_length))
    assert filtered is not None
    lines, short = filtered
    if params.min_length > 0:
        rec("min_length", "Longueur minimale", lines, removed=short)
    if params.merge_tolerance > 0:
        tol, before = params.merge_tolerance, lines

        def merge(t: Tick) -> tuple[list[Line], list[Line], list[Line]]:
            t("Fusion", None)
            out, joined = _joins(before, tol, network=True, tick=t)
            # the merge cuts a line where another one's end lands in its middle: a piece
            # drawn alone may be shorter than the minimum length (NET-2, TST-3)
            out, cut = filter_short(out, params.min_length)
            return out, joined, cut

        merged = run("merge", tol, lambda: budget.run("merge", merge))
        cut_short: list[Line] = []
        joined = []
        if merged is not None:
            lines, joined, cut_short = merged
            short = short + cut_short
        rec("merge", "Fusion", lines, removed=cut_short, joined=joined, skipped=merged is None)
    # what lies off the sheet is shown by its own step only, never over the drawing
    return lines, overlapped + short


def run_cleanup(
    drawing: Drawing,
    params: CleanupParams,
    sheet: tuple[float, float],
    frame: Frame | None = None,
    tick: Tick = no_tick,
    budget: float | None = None,
    content: Frame | None = None,
    memo: Lru | None = None,
    keys: list[str] | None = None,
) -> CleanupResult:
    """PLA-3: the lines are cut at their frame before placement, so that fitting puts what
    the frame shows inside the margins, then at the sheet's edge; NET-7 to OPT-1 follow.

    With a `memo` and the `keys` of the layers of the drawing (of their lines), the steps of
    each layer are kept between computations (`_Stages`)."""
    height = sheet[1]
    tick("Cadre", None)
    framed, frame_cut = cut_to_frame(drawing, frame, tick)
    tick("Mise en page", None)
    placed, transform = place(framed, params, sheet, frame, content)

    def move(lines: list[Line]) -> list[Line]:
        return [ln * transform.k + transform.t for ln in lines]

    page = (0.0, 0.0, *sheet)
    pen = complex(0, height)  # machine origin, bottom-left of the sheet
    out_layers, removed_layers = [], []
    record = _Recorder()
    budgets = _Budget(STEP_BUDGET if budget is None else budget, tick)
    # the step exists for every layer or none, so that the steps line up across layers
    off_sheet = any(frame_cut) or any(_outside(la.lines, page).any() for la in placed.layers)
    layers = zip(drawing.layers, placed.layers, frame_cut, strict=True)
    for index, (source, layer, cut) in enumerate(layers):
        lines = layer.lines
        record("input", "Entrée", move(source.lines) if cut else lines)
        if off_sheet:
            lines, sheet_cut = clip_to_rect(lines, page, tick)
            # what lies off the frame or the sheet is shown by this step only
            record("sheet", "Hors feuille", lines, removed=move(cut) + sheet_cut)
        where = (complex(transform.k), complex(transform.t), sheet, frame, content, off_sheet)
        start = f"{keys[index]}|{where!r}" if keys is not None else ""
        stages = _Stages(memo, start)
        kept, removed = clean_lines(lines, params, record, tick, budgets, stages)
        if params.sort:
            work = partial(budgets.run, "sort", partial(sort_lines, kept, pen, params.reloop))
            done = stages.run("sort", (complex(pen), params.reloop), work)
            if done is not None:
                kept, pen = done
            elif kept:  # abandoned: the lines keep their order
                pen = kept[-1][-1]
        record("result", "Résultat", kept)
        out_layers.append(replace(layer, lines=kept))
        removed_layers.append(replace(layer, lines=removed))
    if not drawing.layers:  # nothing drawn (an empty composition): the steps exist, empty
        for step_id, label in (("input", "Entrée"), ("result", "Résultat")):
            record.steps[step_id] = Step(step_id, label)
    return CleanupResult(
        Drawing(out_layers),
        Drawing(removed_layers),
        transform,
        list(record.steps.values()),
        placed,
        budgets.skipped,
    )
