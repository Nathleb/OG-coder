"""OPT-1: merge the lines that touch, through the network they make.

Lines whose ends touch another line, at its end or in its middle (within the tolerance),
form a network: each such end splits the line it lands on, and the pieces are the edges of
a graph whose nodes are the ends that meet. Every connected network is then drawn in as few
strokes as can be without drawing an edge twice (Euler): one per pair of nodes where an odd
number of edges meet, at least one. At a node the stroke goes on along the edge that turns
the least. Lines that touch nothing are left as they are.
"""

from __future__ import annotations

import numpy as np
import shapely
from numba import njit
from scipy.spatial import cKDTree

from .model import Line, line_lengths

SEARCH_PIECE = 2.0  # mm: the longest piece of segment one box covers in the search
BRUTE_PAIRS = 64  # odd nodes of a network paired by comparing all, below a grid
Edge = tuple[int, int]  # (piece, direction): 0 from its start, 1 from its end


Hits = tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]


def _hits(lines: list[Line], tolerance: float) -> Hits:
    """Every end (2i: start of line i, 2i + 1: its end) within `tolerance` of another line:
    the end, the line, the distance along it of the nearest point and that point. Searched
    segment by segment: a long line's bounding box would hold most of the drawing."""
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
    point = a[s] + d[near] * t
    # the nearest point of each line to each end
    order = np.lexsort((dist, line, e))
    e, line, along, point = e[order], line[order], along[order], point[order]
    firsts = np.ones(len(e), dtype=bool)
    firsts[1:] = (e[1:] != e[:-1]) | (line[1:] != line[:-1])
    return e[firsts], line[firsts], along[firsts], point[firsts]


@njit(cache=True)
def _split_all(
    pts: np.ndarray, offsets: np.ndarray, cut_line: np.ndarray, cut_at: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Every line cut at its distances along it (sorted by line then distance, each once),
    the cut points added; pieces of fewer than two points dropped. Returns the points, the
    start of each piece in them (and the end) and the line of each piece."""
    n = len(offsets) - 1
    out = np.empty(len(pts) + 2 * len(cut_at), dtype=np.complex128)
    starts = np.empty(n + len(cut_at) + 1, dtype=np.int64)
    source = np.empty(n + len(cut_at), dtype=np.int64)
    npt, npc, c = 0, 0, 0
    for i in range(n):
        a, m = offsets[i], offsets[i + 1] - offsets[i]
        last_i, last_pt = 0, pts[a]
        if c < len(cut_line) and cut_line[c] == i:
            cum = np.zeros(m)
            for k in range(m - 1):
                cum[k + 1] = cum[k] + abs(pts[a + k + 1] - pts[a + k])
            while c < len(cut_line) and cut_line[c] == i:
                d = cut_at[c]
                c += 1
                k = np.searchsorted(cum, d, side="right") - 1
                k = min(max(k, 0), m - 2)
                seg = cum[k + 1] - cum[k]
                t = 0.0 if seg <= 0 else (d - cum[k]) / seg
                pt = pts[a + k] + (pts[a + k + 1] - pts[a + k]) * t
                size = 1 + max(k - last_i, 0) + 1
                if size >= 2:
                    starts[npc], source[npc] = npt, i
                    npc += 1
                    out[npt] = last_pt
                    npt += 1
                    for q in range(last_i + 1, k + 1):
                        out[npt] = pts[a + q]
                        npt += 1
                    out[npt] = pt
                    npt += 1
                last_i, last_pt = k, pt
        if 1 + (m - last_i - 1) >= 2:
            starts[npc], source[npc] = npt, i
            npc += 1
            out[npt] = last_pt
            npt += 1
            for q in range(last_i + 1, m):
                out[npt] = pts[a + q]
                npt += 1
    starts[npc] = npt
    return out[:npt], starts[: npc + 1], source[:npc]


def _pieces(
    lines: list[Line], tolerance: float, hits: Hits | None = None
) -> tuple[list[Line], list[int]]:
    """The lines cut where another line's end lands in their middle, and the ends moved onto
    them; each piece with the line it comes from. `hits` are the lines' `_hits`, if known."""
    ends = np.array([[ln[0], ln[-1]] for ln in lines]).ravel()
    hit_end, hit_line, along, point = hits if hits is not None else _hits(lines, tolerance)
    # an end that meets another line's end is joined there, not moved into a middle
    xy = np.column_stack([ends.real, ends.imag])
    pairs = cKDTree(xy).query_pairs(tolerance, output_type="ndarray")
    pairs = pairs[pairs[:, 0] // 2 != pairs[:, 1] // 2]
    meets = np.zeros(len(ends), dtype=bool)
    meets[pairs.ravel()] = True
    length = line_lengths(lines)
    middle = ~meets[hit_end] & (along > tolerance) & (along < length[hit_line] - tolerance)
    e, li, d, pt = hit_end[middle], hit_line[middle], along[middle], point[middle]
    # an end lands on one line only, the first of its hits (they are sorted by end)
    _, first = np.unique(e, return_index=True)
    e, li, d, pt = e[first], li[first], d[first], pt[first]
    counts = np.array([len(ln) for ln in lines], dtype=np.int64)
    offsets = np.concatenate([[0], np.cumsum(counts)]).astype(np.int64)
    pts = np.concatenate(lines)
    pts[np.where(e % 2 == 0, offsets[e // 2], offsets[e // 2 + 1] - 1)] = pt
    cuts = np.unique(np.column_stack([li.astype(np.float64), d]), axis=0)
    flat, starts, source = _split_all(
        pts, offsets, cuts[:, 0].astype(np.int64), np.ascontiguousarray(cuts[:, 1])
    )
    bounds = starts.tolist()
    out = [flat[bounds[k] : bounds[k + 1]] for k in range(len(bounds) - 1)]
    return out, source.tolist()


@njit(cache=True)
def _root(parent: np.ndarray, i: int) -> int:
    while parent[i] != i:
        parent[i] = parent[parent[i]]
        i = parent[i]
    return i


@njit(cache=True)
def _grid(xs: np.ndarray, ys: np.ndarray, alive: np.ndarray) -> tuple:  # type: ignore[type-arg]
    """The alive points sorted into a uniform grid of about two per cell."""
    rows = np.flatnonzero(alive)
    x0, y0 = xs[rows].min(), ys[rows].min()
    w, h = max(xs[rows].max() - x0, 1e-9), max(ys[rows].max() - y0, 1e-9)
    # about two points per cell, and no more cells than points on a thin strip
    size = max(np.sqrt(w * h * 2.0 / len(rows)), max(w, h) / len(rows), 1e-9)
    nx, ny = min(int(w / size) + 1, 2048), min(int(h / size) + 1, 2048)
    size = max(w / nx, h / ny) * (1 + 1e-9)
    cell = np.empty(len(rows), dtype=np.int64)
    for q in range(len(rows)):
        ci = min(int((xs[rows[q]] - x0) / size), nx - 1)
        cj = min(int((ys[rows[q]] - y0) / size), ny - 1)
        cell[q] = ci * ny + cj
    order = np.argsort(cell, kind="mergesort")
    start = np.zeros(nx * ny + 1, dtype=np.int64)
    for c in cell:
        start[c + 1] += 1
    return rows[order], np.cumsum(start), x0, y0, size, nx, ny


@njit(cache=True)
def _pair_nearest(xs: np.ndarray, ys: np.ndarray) -> np.ndarray:
    """Pairs (2k, 2k + 1) of the points: the first free point and the free point nearest to
    it (the lowest on a tie), until none is left."""
    m = len(xs)
    alive = np.ones(m, dtype=np.bool_)
    out = np.empty(m - m % 2, dtype=np.int64)
    left, built, first, k = m, m, 0, 0
    if m <= BRUTE_PAIRS:
        for a in range(m):
            if not alive[a] or left < 2:
                continue
            alive[a] = False
            best, best_d = -1, np.inf
            for b in range(a + 1, m):
                if alive[b]:
                    d = np.hypot(xs[b] - xs[a], ys[b] - ys[a])
                    if d < best_d:
                        best, best_d = b, d
            alive[best] = False
            left -= 2
            out[k], out[k + 1] = a, best
            k += 2
        return out
    rows, start, x0, y0, size, nx, ny = _grid(xs, ys, alive)
    while left >= 2:
        while not alive[first]:
            first += 1
        a = first
        alive[a] = False
        left -= 1
        if left < built // 2:
            rows, start, x0, y0, size, nx, ny = _grid(xs, ys, alive)
            built = left
        cx = min(max(int((xs[a] - x0) // size), 0), nx - 1)
        cy = min(max(int((ys[a] - y0) // size), 0), ny - 1)
        best, best_d = -1, np.inf
        r = 0
        while True:
            for ci in range(cx - r, cx + r + 1):
                if ci < 0 or ci >= nx:
                    continue
                edge = ci == cx - r or ci == cx + r
                for cj in range(cy - r, cy + r + 1):
                    if cj < 0 or cj >= ny or not (edge or cj == cy - r or cj == cy + r):
                        continue
                    c = ci * ny + cj
                    for q in range(start[c], start[c + 1]):
                        b = rows[q]
                        if not alive[b]:
                            continue
                        d = np.hypot(xs[b] - xs[a], ys[b] - ys[a])
                        if d < best_d or (d == best_d and b < best):
                            best, best_d = b, d
            # the cells past ring r are at least r cells away
            if best >= 0 and best_d < r * size:
                break
            if r > nx + ny:
                break
            r += 1
        alive[best] = False
        left -= 1
        out[k], out[k + 1] = a, best
        k += 2
    return out


@njit(cache=True)
def _trails_kernel(
    n: int,
    node: np.ndarray,
    ex: np.ndarray,
    ey: np.ndarray,
    hx: np.ndarray,
    hy: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    """Hierholzer over the pieces (edge 2k + 0 leaves piece k's start node forwards, 2k + 1
    its end node backwards), the odd nodes of each network paired by virtual edges (k >= n).
    `hx, hy` are the unit headings: 4k + 0 forwards at the start, + 1 forwards at the end,
    + 2 backwards at the start, + 3 backwards at the end. Returns the trails' edges and the
    start of each trail."""
    nn = 2 * n
    deg = np.zeros(nn, dtype=np.int64)
    for v in node:
        deg[v] += 1
    # the networks of nodes: union through the pieces, the lowest node as root
    comp = np.arange(nn)
    for k in range(n):
        a, b = _root(comp, node[2 * k]), _root(comp, node[2 * k + 1])
        if a != b:
            comp[max(a, b)] = min(a, b)
    odd = np.flatnonzero(deg % 2 == 1)
    croot = np.empty(len(odd), dtype=np.int64)
    for q in range(len(odd)):
        croot[q] = _root(comp, odd[q])
    order = np.argsort(croot, kind="mergesort")  # by network, each in node order
    virtual = np.empty(len(odd), dtype=np.int64)  # node of each virtual edge's ends
    nv = 0
    q = 0
    while q < len(order):
        r = q
        while r < len(order) and croot[order[r]] == croot[order[q]]:
            r += 1
        vs = odd[order[q:r]]
        pairs = _pair_nearest(ex[vs], ey[vs])
        for p in range(0, len(pairs), 2):
            virtual[nv], virtual[nv + 1] = vs[pairs[p]], vs[pairs[p + 1]]
            nv += 2
        q = r
    nvirt = nv // 2
    # adjacency: per node its real edges by piece, then its virtual edge
    for p in range(nv):
        deg[virtual[p]] += 1
    first = np.zeros(nn + 1, dtype=np.int64)
    first[1:] = np.cumsum(deg)
    fill = first[:-1].copy()
    adj = np.empty(first[-1], dtype=np.int64)
    for e in range(nn):
        v = node[e]
        adj[fill[v]] = e
        fill[v] += 1
    for p in range(nv):
        v = virtual[p]
        adj[fill[v]] = 2 * n + p  # virtual edge (n + p // 2), direction p % 2
        fill[v] += 1
    used = np.zeros(n + nvirt, dtype=np.bool_)
    left = first[1:] - first[:-1]  # unused edges at each node
    out = np.empty(n, dtype=np.int64)
    starts = np.empty(n + 1, dtype=np.int64)
    nout, ntrail = 0, 0
    stack_v = np.empty(n + nvirt + 1, dtype=np.int64)
    stack_e = np.empty(n + nvirt + 1, dtype=np.int64)
    circuit = np.empty(n + nvirt, dtype=np.int64)
    for start in range(nn):
        if left[start] == 0:
            continue
        top = 0
        stack_v[0], stack_e[0] = start, -1
        nc = 0
        while top >= 0:
            v, came = stack_v[top], stack_e[top]
            pick = -1
            if left[v] > 0:
                ax, ay = 0.0, 0.0
                if came >= 0 and came < 2 * n:  # arriving heading
                    k, back = came >> 1, came & 1
                    ax, ay = hx[4 * k + 2 * back + 1], hy[4 * k + 2 * back + 1]
                best = -np.inf
                for q in range(first[v], first[v + 1]):
                    e = adj[q]
                    if used[e >> 1]:
                        continue
                    if pick < 0 and (came < 0 or left[v] == 1):
                        pick = e
                        break
                    score = 0.0
                    if e < 2 * n:
                        k, back = e >> 1, e & 1
                        score = ax * hx[4 * k + 2 * back] + ay * hy[4 * k + 2 * back]
                    if score > best:
                        best, pick = score, e
            if pick >= 0:
                k, back = pick >> 1, pick & 1
                used[k] = True
                if k >= n:
                    a, b = virtual[2 * (k - n)], virtual[2 * (k - n) + 1]
                    w = b if back == 0 else a
                    left[a] -= 1
                    left[b] -= 1
                else:
                    w = node[2 * k + 1] if back == 0 else node[2 * k]
                    left[node[2 * k]] -= 1
                    left[node[2 * k + 1]] -= 1
                top += 1
                stack_v[top], stack_e[top] = w, pick
            else:
                top -= 1
                if came >= 0:
                    circuit[nc] = came
                    nc += 1
        # the circuit in travel order, cut at its virtual edges, from just after the first
        circuit[:nc] = circuit[:nc][::-1].copy()
        shift = 0
        for q in range(nc):
            if circuit[q] >= 2 * n:
                shift = q + 1
                break
        size = 0
        for q in range(nc):
            e = circuit[(q + shift) % nc]
            if e >= 2 * n:
                if size:
                    starts[ntrail] = nout - size
                    ntrail += 1
                size = 0
            else:
                out[nout] = e
                nout += 1
                size += 1
        if size:
            starts[ntrail] = nout - size
            ntrail += 1
    starts[ntrail] = nout
    return out, starts[: ntrail + 1]


def _headings(pieces: list[Line]) -> np.ndarray:
    """The unit heading of each piece at its start and its end, forwards then backwards."""
    second = np.array([p[1] - p[0] for p in pieces])
    last = np.array([p[-1] - p[-2] for p in pieces])
    heads = np.column_stack([second, last, -last, -second]).ravel()
    size = np.abs(heads)
    return np.where(size > 0, heads / np.where(size > 0, size, 1), 0j)


def _trails(pieces: list[Line], tolerance: float) -> list[list[Edge]]:
    """Cover every piece once, in as few trails as the network allows."""
    n = len(pieces)
    ends = np.array([[p[0], p[-1]] for p in pieces]).ravel()
    parent = np.arange(2 * n)
    pairs = cKDTree(np.column_stack([ends.real, ends.imag])).query_pairs(
        tolerance, output_type="ndarray"
    )
    node = _nodes(parent, pairs.astype(np.int64))
    heads = _headings(pieces)
    edges, starts = _trails_kernel(
        n,
        node,
        np.ascontiguousarray(ends.real),
        np.ascontiguousarray(ends.imag),
        np.ascontiguousarray(heads.real),
        np.ascontiguousarray(heads.imag),
    )
    edge = [(e >> 1, e & 1) for e in edges.tolist()]
    return [edge[a:b] for a, b in zip(starts[:-1].tolist(), starts[1:].tolist(), strict=True)]


@njit(cache=True)
def _nodes(parent: np.ndarray, pairs: np.ndarray) -> np.ndarray:
    """The node of each end: ends within the tolerance meet, the lowest end as the node."""
    for q in range(len(pairs)):
        a, b = _root(parent, pairs[q, 0]), _root(parent, pairs[q, 1])
        if a != b:
            parent[max(a, b)] = min(a, b)
    out = np.empty(len(parent), dtype=np.int64)
    for i in range(len(parent)):
        out[i] = _root(parent, i)
    return out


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
    hit_end, hit_line, along, point = _hits(real, tolerance)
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
        hits = (2 * new[hit_end // 2] + hit_end % 2, new[hit_line], along, point)
        pieces, _ = _pieces(linked, tolerance, hits)
        for trail in _trails(pieces, tolerance):
            parts = [pieces[k] if back == 0 else pieces[k][::-1] for k, back in trail]
            out.append(_concat(parts))
            joined.append(len(parts) > 1)
    return out + dots, joined + [False] * len(dots)
