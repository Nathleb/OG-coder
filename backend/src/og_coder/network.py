"""OPT-1: merge the lines that touch, through the network they make.

Lines whose ends touch another line, at its end or in its middle (within the tolerance),
form a network: each such end splits the line it lands on, and the pieces are the edges of
a graph whose nodes are the ends that meet. Every connected network is then drawn in as few
strokes as can be without drawing an edge twice (Euler): one per pair of nodes where an odd
number of edges meet, at least one. At a node the stroke goes on along the edge that turns
the least. Lines that touch nothing are left as they are.
"""

from __future__ import annotations

from collections import defaultdict

import numpy as np
import shapely
from scipy.spatial import cKDTree

from .model import Line, line_lengths

SEARCH_PIECE = 2.0  # mm: the longest piece of segment one box covers in the search
Edge = tuple[int, int]  # (piece, direction): 0 from its start, 1 from its end


def _hits(lines: list[Line], tolerance: float) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Every end (2i: start of line i, 2i + 1: its end) within `tolerance` of another line:
    the end, the line and the distance along it of the nearest point. Searched segment by
    segment: a long line's bounding box would hold most of the drawing."""
    counts = np.array([len(ln) for ln in lines])
    offsets = np.concatenate([[0], np.cumsum(counts)])
    pts = np.concatenate(lines)
    last = np.zeros(len(pts), dtype=bool)
    last[offsets[1:] - 1] = True
    first = np.flatnonzero(~last)  # each segment, by the index of its first point
    owner = np.repeat(np.arange(len(lines)), counts - 1)
    steps = np.append(np.abs(np.diff(pts)), 0.0)
    steps[last] = 0.0
    walked = np.concatenate([[0.0], np.cumsum(steps)])[:-1]
    walked -= np.repeat(walked[offsets[:-1]], counts)  # along each line from its start
    ends = np.array([[ln[0], ln[-1]] for ln in lines]).ravel()
    end_points = shapely.points(ends.real, ends.imag)
    # first the lines' own boxes: most lines (circles of a halftone, dots) are near no other
    # end, and their segments need no search
    starts = offsets[:-1]
    line_boxes = shapely.box(
        np.minimum.reduceat(pts.real, starts),
        np.minimum.reduceat(pts.imag, starts),
        np.maximum.reduceat(pts.real, starts),
        np.maximum.reduceat(pts.imag, starts),
    )
    e, li = shapely.STRtree(line_boxes).query(end_points, predicate="dwithin", distance=tolerance)
    other = li != e // 2
    candidate = np.zeros(len(lines), dtype=bool)
    candidate[li[other]] = True
    first = first[candidate[owner]]
    a, b = pts[first], pts[first + 1]
    owner = owner[candidate[owner]]
    # a long slanted segment (a hatch) has a box over much paper: searched in short pieces
    parts = np.maximum(1, np.ceil(np.abs(b - a) / SEARCH_PIECE)).astype(np.int64)
    seg = np.repeat(np.arange(len(a)), parts)
    k = np.arange(len(seg)) - np.repeat(np.cumsum(parts) - parts, parts)
    p0 = a[seg] + (b[seg] - a[seg]) * (k / parts[seg])
    p1 = a[seg] + (b[seg] - a[seg]) * ((k + 1) / parts[seg])
    boxes = shapely.box(
        np.minimum(p0.real, p1.real),
        np.minimum(p0.imag, p1.imag),
        np.maximum(p0.real, p1.real),
        np.maximum(p0.imag, p1.imag),
    )
    asking = np.unique(e[other])  # the ends near another line's box
    e, piece = shapely.STRtree(boxes).query(
        end_points[asking], predicate="dwithin", distance=tolerance
    )
    e, s = asking[e], seg[piece]
    if len(e):  # an end near two pieces of one segment counts once
        pair = np.unique(e.astype(np.int64) * len(a) + s)
        e, s = pair // len(a), pair % len(a)
    other = owner[s] != e // 2
    e, s = e[other], s[other]
    d = b[s] - a[s]
    size2 = np.abs(d) ** 2
    t = np.where(size2 > 0, ((ends[e] - a[s]) * d.conjugate()).real / np.maximum(size2, 1e-300), 0)
    t = np.clip(t, 0.0, 1.0)
    dist = np.abs(ends[e] - (a[s] + d * t))
    near = dist <= tolerance
    e, s, t, dist = e[near], s[near], t[near], dist[near]
    line = owner[s]
    along = walked[first[s]] + t * np.abs(d[near])
    # the nearest point of each line to each end
    order = np.lexsort((dist, line, e))
    e, line, along = e[order], line[order], along[order]
    firsts = np.ones(len(e), dtype=bool)
    firsts[1:] = (e[1:] != e[:-1]) | (line[1:] != line[:-1])
    return e[firsts], line[firsts], along[firsts]


def _split(line: Line, at: list[float]) -> list[Line]:
    """`line` cut at these distances along it (0 < d < length), the cut points added."""
    cum = np.concatenate([[0.0], np.cumsum(np.abs(np.diff(line)))])
    pieces = []
    last_i, last_pt = 0, line[0]
    for d in sorted(set(at)):
        i = int(np.searchsorted(cum, d, side="right")) - 1
        i = min(max(i, 0), len(line) - 2)
        seg = cum[i + 1] - cum[i]
        t = 0.0 if seg <= 0 else (d - cum[i]) / seg
        pt = line[i] + (line[i + 1] - line[i]) * t
        inner = line[last_i + 1 : i + 1]
        pieces.append(np.concatenate([[last_pt], inner, [pt]]))
        last_i, last_pt = i, pt
    pieces.append(np.concatenate([[last_pt], line[last_i + 1 :]]))
    return [p for p in pieces if len(p) >= 2]


def _pieces(
    lines: list[Line],
    tolerance: float,
    hits: tuple[np.ndarray, np.ndarray, np.ndarray] | None = None,
) -> tuple[list[Line], list[int]]:
    """The lines cut where another line's end lands in their middle, and the ends moved onto
    them; each piece with the line it comes from. `hits` are the lines' `_hits`, if known."""
    ends = np.array([[ln[0], ln[-1]] for ln in lines]).ravel()
    hit_end, hit_line, along = hits if hits is not None else _hits(lines, tolerance)
    at: dict[int, list[float]] = defaultdict(list)
    # an end that meets another line's end is joined there, not moved into a middle
    xy = np.column_stack([ends.real, ends.imag])
    pairs = cKDTree(xy).query_pairs(tolerance, output_type="ndarray")
    pairs = pairs[pairs[:, 0] // 2 != pairs[:, 1] // 2]
    meets = np.zeros(len(ends), dtype=bool)
    meets[pairs.ravel()] = True
    length = line_lengths(lines)
    middle = ~meets[hit_end] & (along > tolerance) & (along < length[hit_line] - tolerance)
    moved: dict[int, complex] = {}
    for e, li, d in zip(hit_end[middle], hit_line[middle], along[middle], strict=True):
        if int(e) in moved:  # an end lands on one line only
            continue
        at[int(li)].append(float(d))
        moved[int(e)] = _point_at(lines[int(li)], float(d))
    out: list[Line] = []
    source: list[int] = []
    for i, line in enumerate(lines):
        if 2 * i in moved or 2 * i + 1 in moved:
            line = line.copy()
            if 2 * i in moved:
                line[0] = moved[2 * i]
            if 2 * i + 1 in moved:
                line[-1] = moved[2 * i + 1]
        parts = _split(line, at[i]) if i in at else [line]
        out += parts
        source += [i] * len(parts)
    return out, source


def _point_at(line: Line, d: float) -> complex:
    cum = np.concatenate([[0.0], np.cumsum(np.abs(np.diff(line)))])
    i = min(max(int(np.searchsorted(cum, d, side="right")) - 1, 0), len(line) - 2)
    seg = cum[i + 1] - cum[i]
    t = 0.0 if seg <= 0 else (d - cum[i]) / seg
    return complex(line[i] + (line[i + 1] - line[i]) * t)


def _direction(piece: Line, forward: bool, at_start: bool) -> complex:
    """The unit direction of travel along a piece, at its first or last point."""
    p = piece if forward else piece[::-1]
    v = p[1] - p[0] if at_start else p[-1] - p[-2]
    return v / abs(v) if abs(v) > 0 else 0j


def _trails(pieces: list[Line], tolerance: float) -> list[list[Edge]]:
    """Cover every piece once, in as few trails as the network allows."""
    n = len(pieces)
    ends = np.array([[p[0], p[-1]] for p in pieces]).ravel()
    xy = np.column_stack([ends.real, ends.imag])
    parent = np.arange(2 * n)

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = int(parent[i])
        return i

    for a, b in cKDTree(xy).query_pairs(tolerance, output_type="ndarray").tolist():
        ra, rb = root(a), root(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    node = [root(i) for i in range(2 * n)]
    adj: dict[int, list[Edge]] = defaultdict(list)
    for k in range(n):
        adj[node[2 * k]].append((k, 0))  # leaves the node forwards
        adj[node[2 * k + 1]].append((k, 1))  # leaves the node backwards
    # pair the odd nodes of each network with virtual edges (id >= n), nearest first
    comp = {v: v for v in adj}

    def croot(v: int) -> int:
        while comp[v] != v:
            comp[v] = comp[comp[v]]
            v = comp[v]
        return v

    for k in range(n):
        a, b = croot(node[2 * k]), croot(node[2 * k + 1])
        if a != b:
            comp[max(a, b)] = min(a, b)
    odd: dict[int, list[int]] = defaultdict(list)
    for v in sorted(adj):
        if len(adj[v]) % 2:
            odd[croot(v)].append(v)
    virtual: list[tuple[int, int]] = []
    for vs in odd.values():
        pts = xy[vs]
        free = list(range(len(vs)))
        while free:
            a = free.pop(0)
            d = np.hypot(*(pts[free] - pts[a]).T)
            b = free.pop(int(np.argmin(d)))
            vid = n + len(virtual)
            virtual.append((vs[a], vs[b]))
            adj[vs[a]].append((vid, 0))
            adj[vs[b]].append((vid, 1))
    used = np.zeros(n + len(virtual), dtype=bool)

    def other(edge: Edge) -> int:
        k, back = edge
        if k >= n:
            a, b = virtual[k - n]
            return b if back == 0 else a
        return node[2 * k + 1] if back == 0 else node[2 * k]

    def heading(edge: Edge, at_start: bool) -> complex:
        k, back = edge
        if k >= n:
            return 0j
        return _direction(pieces[k], back == 0, at_start)

    trails: list[list[Edge]] = []
    for start in sorted(adj):
        if all(used[k] for k, _ in adj[start]):
            continue
        # Hierholzer, preferring at each node the edge that turns the least
        stack: list[tuple[int, Edge | None]] = [(start, None)]
        circuit: list[Edge] = []
        while stack:
            v, came = stack[-1]
            options = [e for e in adj[v] if not used[e[0]]]
            if options:
                if came is not None and len(options) > 1:
                    arrive = heading(came, at_start=False)
                    options.sort(key=lambda e: -(arrive.conjugate() * heading(e, True)).real)
                e = options[0]
                used[e[0]] = True
                stack.append((other(e), e))
            else:
                stack.pop()
                if came is not None:
                    circuit.append(came)
        circuit.reverse()
        # cut the circuit at its virtual edges
        cuts = [i for i, (k, _) in enumerate(circuit) if k >= n]
        if cuts:
            circuit = circuit[cuts[0] + 1 :] + circuit[: cuts[0] + 1]
        trail: list[Edge] = []
        for e in circuit:
            if e[0] >= n:
                if trail:
                    trails.append(trail)
                trail = []
            else:
                trail.append(e)
        if trail:
            trails.append(trail)
    return trails


def _concat(parts: list[Line]) -> Line:
    out = [parts[0]]
    for seg in parts[1:]:
        out.append(seg[1:] if abs(out[-1][-1] - seg[0]) < 1e-9 else seg)
    return np.concatenate(out)


def _moving(lines: list[Line]) -> np.ndarray:
    """For each line, whether it goes anywhere (a dot stays on one point)."""
    counts = np.array([len(ln) for ln in lines])
    pts = np.concatenate(lines)
    starts = np.repeat(pts[np.concatenate([[0], np.cumsum(counts)[:-1]])], counts)
    owner = np.repeat(np.arange(len(lines)), counts)
    return np.bincount(owner, weights=pts != starts, minlength=len(lines)) > 0


def merge_network(lines: list[Line], tolerance: float) -> tuple[list[Line], list[bool]]:
    """The lines merged through the networks they make, and for each whether it was joined."""
    keep = [ln for ln in lines if len(ln) >= 1]
    if tolerance <= 0 or len(keep) < 2:
        return keep, [False] * len(keep)
    moving = _moving(keep)
    dots = [ln for ln, m in zip(keep, moving, strict=True) if not m]
    real = [ln for ln, m in zip(keep, moving, strict=True) if m]
    if len(real) < 2:
        return keep, [False] * len(keep)
    # only the lines that touch another one go into a network
    hit_end, hit_line, along = _hits(real, tolerance)
    touching = np.zeros(len(real), dtype=bool)
    touching[hit_end // 2] = True
    touching[hit_line] = True
    alone = [ln for ln, t in zip(real, touching, strict=True) if not t]
    linked = [ln for ln, t in zip(real, touching, strict=True) if t]
    out: list[Line] = list(alone)
    joined = [False] * len(alone)
    if linked:
        # the hits, renumbered among the linked lines (every hit is between two of them)
        new = np.cumsum(touching) - 1
        hits = (2 * new[hit_end // 2] + hit_end % 2, new[hit_line], along)
        pieces, _ = _pieces(linked, tolerance, hits)
        for trail in _trails(pieces, tolerance):
            parts = [pieces[k] if back == 0 else pieces[k][::-1] for k, back in trail]
            out.append(_concat(parts))
            joined.append(len(parts) > 1)
    return out + dots, joined + [False] * len(dots)
