"""OPT-1: merge the lines that touch, through the network they make.

Lines whose ends touch another line, at its end or in its middle (within the tolerance),
form a network: each such end splits the line it lands on, and the pieces are the edges of
a graph whose nodes are the ends that meet (each within the tolerance of the node's first
end, so a node never spreads). Every connected network is then drawn in as few
strokes as can be without drawing an edge twice (Euler): one per pair of nodes where an odd
number of edges meet, at least one. At a node the stroke goes on along the edge that turns
the least. Lines that touch nothing are left as they are.
"""

from __future__ import annotations

import numpy as np
from numba import njit
from scipy.spatial import cKDTree

from .model import Line, line_lengths
from .progress import Tick, no_tick

MAX_CELLS = 4_000_000  # of the grid of segments searched for the hits
MAX_ENTRIES = 10_000_000  # about the most segment pieces the grid holds
BRUTE_PAIRS = 64  # odd nodes of a network paired by comparing all, below a grid
Edge = tuple[int, int]  # (piece, direction): 0 from its start, 1 from its end


Hits = tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]


@njit(cache=True)
def _segment_grid(
    pts: np.ndarray, last: np.ndarray, gx: float, gy: float, cell: float, nx: int, ny: int
) -> tuple[np.ndarray, np.ndarray]:
    """The segments (by the index of their first point) in every cell they cross: the start
    of each cell's list, then the lists."""
    counts = np.zeros(nx * ny + 1, dtype=np.int64)
    for fill in range(2):
        if fill:
            cell_seg = np.empty(counts[-1], dtype=np.int64)
            cursor = counts[:-1].copy()
        for p in range(len(pts) - 1):
            if last[p]:
                continue
            a, d = pts[p], pts[p + 1] - pts[p]
            parts = int(abs(d) / cell) + 1
            for q in range(parts):
                p0, p1 = a + d * (q / parts), a + d * ((q + 1) / parts)
                i0 = min(max(int((min(p0.real, p1.real) - gx) / cell), 0), nx - 1)
                i1 = min(max(int((max(p0.real, p1.real) - gx) / cell), 0), nx - 1)
                j0 = min(max(int((min(p0.imag, p1.imag) - gy) / cell), 0), ny - 1)
                j1 = min(max(int((max(p0.imag, p1.imag) - gy) / cell), 0), ny - 1)
                for ci in range(i0, i1 + 1):
                    for cj in range(j0, j1 + 1):
                        c = ci * ny + cj
                        if fill:
                            cell_seg[cursor[c]] = p
                            cursor[c] += 1
                        else:
                            counts[c + 1] += 1
        if not fill:
            counts = np.cumsum(counts)
    return counts, cell_seg


@njit(cache=True)
def _hits_chunk(
    pts: np.ndarray,
    offsets: np.ndarray,
    owner: np.ndarray,
    walked: np.ndarray,
    length: np.ndarray,
    tol: float,
    e0: int,
    e1: int,
    cell_start: np.ndarray,
    cell_seg: np.ndarray,
    gx: float,
    gy: float,
    cell: float,
    nx: int,
    ny: int,
    stamp: np.ndarray,
    meets: np.ndarray,
    touching: np.ndarray,
    hit_line: np.ndarray,
    hit_along: np.ndarray,
    hit_point: np.ndarray,
) -> None:
    """For the ends e0 to e1 that meet no other line's end: mark the lines that touch, and
    keep the first line (by number) whose nearest point to the end lies in its middle,
    farther than `tol` from its ends."""
    cand_line = np.empty(64, dtype=np.int64)
    cand_seg = np.empty(64, dtype=np.int64)
    cand_dist, cand_t = np.empty(64), np.empty(64)
    for e in range(e0, e1):
        hit_line[e] = -1
        if meets[e]:  # joined at that end, never moved into a middle
            continue
        i = e // 2
        q = pts[offsets[i]] if e % 2 == 0 else pts[offsets[i + 1] - 1]
        i0 = min(max(int((q.real - tol - gx) / cell), 0), nx - 1)
        i1 = min(max(int((q.real + tol - gx) / cell), 0), nx - 1)
        j0 = min(max(int((q.imag - tol - gy) / cell), 0), ny - 1)
        j1 = min(max(int((q.imag + tol - gy) / cell), 0), ny - 1)
        nc = 0
        for ci in range(i0, i1 + 1):
            for cj in range(j0, j1 + 1):
                c = ci * ny + cj
                for k in range(cell_start[c], cell_start[c + 1]):
                    s = cell_seg[k]
                    if stamp[s] == e:
                        continue
                    stamp[s] = e
                    li = owner[s]
                    if li == i:
                        continue
                    a, d = pts[s], pts[s + 1] - pts[s]
                    size2 = abs(d) ** 2
                    t = ((q - a) * d.conjugate()).real / max(size2, 1e-300) if size2 > 0 else 0.0
                    t = min(max(t, 0.0), 1.0)
                    dist = abs(q - (a + d * t))
                    if dist > tol:
                        continue
                    touching[li] = True
                    touching[i] = True
                    if nc == len(cand_line):
                        cand_line = np.concatenate((cand_line, np.empty_like(cand_line)))
                        cand_seg = np.concatenate((cand_seg, np.empty_like(cand_seg)))
                        cand_dist = np.concatenate((cand_dist, np.empty_like(cand_dist)))
                        cand_t = np.concatenate((cand_t, np.empty_like(cand_t)))
                    cand_line[nc], cand_seg[nc], cand_dist[nc], cand_t[nc] = li, s, dist, t
                    nc += 1
        if nc == 0:
            continue
        order = np.argsort(cand_line[:nc], kind="mergesort")
        g = 0
        while g < nc:  # each line in turn, its nearest point (the lowest segment on a tie)
            li = cand_line[order[g]]
            best = order[g]
            h = g + 1
            while h < nc and cand_line[order[h]] == li:
                k = order[h]
                if cand_dist[k] < cand_dist[best] or (
                    cand_dist[k] == cand_dist[best] and cand_seg[k] < cand_seg[best]
                ):
                    best = k
                h += 1
            s, t = cand_seg[best], cand_t[best]
            d = pts[s + 1] - pts[s]
            along = walked[s] + t * abs(d)
            if tol < along < length[li] - tol:
                hit_line[e], hit_along[e], hit_point[e] = li, along, pts[s] + d * t
                break
            g = h


HITS_CHUNK = 2048  # ends searched between two ticks
MEETS_CHUNK = 50_000  # ends whose nearest ends are queried between two ticks
NODES_CHUNK = 50_000  # piece ends put in nodes between two ticks


def _hits(
    lines: list[Line], tolerance: float, tick: Tick = no_tick
) -> tuple[np.ndarray, np.ndarray, Hits]:
    """Which lines touch another one, which ends meet another line's end, and the ends that
    land in another line's middle: the end (2i: start of line i, 2i + 1: its end), the
    first such line by number, the distance along it of its point nearest to the end, and
    that point.

    Two lines touch when an end of one is within `tolerance` of the other. An end that
    meets another line's end is joined there and never moved into a middle: its search is
    skipped (most ends of a dense drawing), so a line only such an end lands on stays out
    of the networks, where it would have been an edge alone, drawn as it is."""
    counts = np.array([len(ln) for ln in lines], dtype=np.int64)
    offsets = np.concatenate([[0], np.cumsum(counts)]).astype(np.int64)
    pts = np.concatenate(lines).astype(np.complex128)
    last = np.zeros(len(pts), dtype=bool)
    last[offsets[1:] - 1] = True
    steps = np.append(np.abs(np.diff(pts)), 0.0)
    steps[last] = 0.0
    walked = np.concatenate([[0.0], np.cumsum(steps)])[:-1]
    walked -= np.repeat(walked[offsets[:-1]], counts)  # along each line from its start
    owner = np.repeat(np.arange(len(lines), dtype=np.int64), counts)
    gx, gy = pts.real.min() - tolerance, pts.imag.min() - tolerance
    w, h = pts.real.max() + tolerance - gx, pts.imag.max() + tolerance - gy
    # cells of twice the tolerance (a dense drawing holds hundreds of segments in each),
    # larger when the segments are so long that they would fill too many cells
    total = float(steps.sum())
    cell = max(2 * tolerance, np.sqrt(w * h / MAX_CELLS), total / MAX_ENTRIES, 1e-6)
    nx, ny = int(w / cell) + 1, int(h / cell) + 1
    tick("Fusion", 0.0)
    cell_start, cell_seg = _segment_grid(pts, last, gx, gy, cell, nx, ny)
    tick("Fusion", 0.0)
    n_ends = 2 * len(lines)
    stamp = np.full(len(pts), -1, dtype=np.int64)
    ends = pts[np.column_stack([offsets[:-1], offsets[1:] - 1]).ravel()]
    xy = np.column_stack([ends.real, ends.imag])
    tree = cKDTree(xy)
    # an end meets another line's end when one of its 3 nearest ends within the tolerance
    # is of another line (2 at most are its own line's); in chunks, so that stacked copies
    # of a dense drawing, with millions of pairs of ends, still tick
    meets = np.zeros(n_ends, dtype=np.bool_)
    bound = np.nextafter(tolerance, np.inf)
    for a in range(0, n_ends, MEETS_CHUNK):
        tick("Fusion", 0.0)
        b = min(a + MEETS_CHUNK, n_ends)
        d, j = tree.query(xy[a:b], k=min(3, n_ends), distance_upper_bound=bound)
        d, j = d.reshape(b - a, -1), j.reshape(b - a, -1)
        mine = (np.arange(a, b) // 2)[:, None]
        meets[a:b] = ((d <= tolerance) & (j // 2 != mine)).any(axis=1)
    touching = meets.reshape(-1, 2).any(axis=1)
    tick("Fusion", 0.0)
    hit_line = np.full(n_ends, -1, dtype=np.int64)
    hit_along, hit_point = np.zeros(n_ends), np.zeros(n_ends, dtype=np.complex128)
    length = line_lengths(lines)
    for e0 in range(0, n_ends, HITS_CHUNK):
        tick("Fusion", 0.5 * e0 / n_ends)
        _hits_chunk(
            pts, offsets, owner, walked, length, tolerance, e0, min(e0 + HITS_CHUNK, n_ends),
            cell_start, cell_seg, gx, gy, cell, nx, ny,
            stamp, meets, touching, hit_line, hit_along, hit_point,
        )  # fmt: skip
    e = np.flatnonzero(hit_line >= 0)
    return touching, meets, (e, hit_line[e], hit_along[e], hit_point[e])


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
    lines: list[Line],
    tolerance: float,
    found: tuple[np.ndarray, Hits] | None = None,
    tick: Tick = no_tick,
) -> tuple[list[Line], list[int]]:
    """The lines cut where another line's end lands in their middle, and the ends moved onto
    them; each piece with the line it comes from. `found` are the ends that meet another
    line's end and the hits, from `_hits`, if known."""
    meets, (hit_end, hit_line, along, point) = found or _hits(lines, tolerance)[1:]
    # an end that meets another line's end is joined there, not moved into a middle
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
    tick("Fusion", 0.5)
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
def _graph(
    n: int, node: np.ndarray, ex: np.ndarray, ey: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The graph of the pieces: edge 2k + 0 leaves piece k's start node forwards, 2k + 1 its
    end node backwards; the odd nodes of each network are paired by virtual edges (k >= n).
    Returns the start of each node's edges, the edges, and the nodes of the virtual
    edges' ends."""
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
    return first, adj, virtual[:nv]


@njit(cache=True)
def _walk(
    n: int,
    node: np.ndarray,
    hx: np.ndarray,
    hy: np.ndarray,
    first: np.ndarray,
    adj: np.ndarray,
    virtual: np.ndarray,
    used: np.ndarray,
    left: np.ndarray,
    out: np.ndarray,
    starts: np.ndarray,
    stack_v: np.ndarray,
    stack_e: np.ndarray,
    circuit: np.ndarray,
    st: np.ndarray,
    budget: int,
) -> bool:
    """Hierholzer over the graph, preferring at each node the edge that turns the least.
    `hx, hy` are the unit headings: 4k + 0 forwards at the start, + 1 forwards at the end,
    + 2 backwards at the start, + 3 backwards at the end. Writes the trails' edges in `out`
    and the start of each trail in `starts`. Stops after about `budget` edges looked at,
    its place kept in `st` (start node, stack top, circuit size, edges and trails written,
    whether a circuit is open): True once every edge is used."""
    nn = 2 * n
    start, top, nc, nout, ntrail, active = st[0], st[1], st[2], st[3], st[4], st[5]
    work = 0
    while True:
        if not active:
            while start < nn and left[start] == 0:
                start += 1
            if start >= nn:
                break
            top = 0
            stack_v[0], stack_e[0] = start, -1
            nc = 0
            active = 1
        while top >= 0:
            if work >= budget:
                st[0], st[1], st[2], st[3], st[4], st[5] = start, top, nc, nout, ntrail, active
                return False
            v, came = stack_v[top], stack_e[top]
            work += 1 + first[v + 1] - first[v]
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
        active = 0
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
    st[0], st[1], st[2], st[3], st[4], st[5] = start, top, nc, nout, ntrail, active
    return True


def _headings(pieces: list[Line]) -> np.ndarray:
    """The unit heading of each piece at its start and its end, forwards then backwards."""
    second = np.array([p[1] - p[0] for p in pieces])
    last = np.array([p[-1] - p[-2] for p in pieces])
    heads = np.column_stack([second, last, -last, -second]).ravel()
    size = np.abs(heads)
    return np.where(size > 0, heads / np.where(size > 0, size, 1), 0j)


WALK_BUDGET = 2_000_000  # edges looked at by the trail walk between two ticks


def _trails(pieces: list[Line], tolerance: float, tick: Tick = no_tick) -> list[list[Edge]]:
    """Cover every piece once, in as few trails as the network allows."""
    n = len(pieces)
    ends = np.array([[p[0], p[-1]] for p in pieces]).ravel()
    ex, ey = np.ascontiguousarray(ends.real), np.ascontiguousarray(ends.imag)
    gx, gy = ex.min(), ey.min()
    w, h = ex.max() - gx, ey.max() - gy
    cell = max(tolerance, np.sqrt(w * h / MAX_CELLS), 1e-6)
    nx, ny = int(w / cell) + 1, int(h / cell) + 1
    cell_start, cell_points = _point_grid(ex, ey, gx, gy, cell, nx, ny)
    node = np.full(2 * n, -1, dtype=np.int64)
    for e0 in range(0, 2 * n, NODES_CHUNK):
        tick("Fusion", 0.5)
        _nodes(ex, ey, tolerance, e0, min(e0 + NODES_CHUNK, 2 * n), node,
               cell_start, cell_points, gx, gy, cell, nx, ny)  # fmt: skip
    tick("Fusion", 0.5)
    heads = _headings(pieces)
    tick("Fusion", 0.5)
    hx, hy = np.ascontiguousarray(heads.real), np.ascontiguousarray(heads.imag)
    first, adj, virtual = _graph(
        n, node, np.ascontiguousarray(ends.real), np.ascontiguousarray(ends.imag)
    )
    tick("Fusion", 0.5)
    size = n + len(virtual) // 2
    used = np.zeros(size, dtype=np.bool_)
    left = first[1:] - first[:-1]  # unused edges at each node
    edges = np.empty(n, dtype=np.int64)
    starts = np.empty(n + 1, dtype=np.int64)
    stack_v, stack_e = np.empty(size + 1, dtype=np.int64), np.empty(size + 1, dtype=np.int64)
    circuit = np.empty(size, dtype=np.int64)
    st = np.zeros(6, dtype=np.int64)
    while True:
        tick("Fusion", 0.5 + 0.5 * st[3] / max(n, 1))
        args = (first, adj, virtual, used, left, edges, starts, stack_v, stack_e, circuit, st)
        if _walk(n, node, hx, hy, *args, WALK_BUDGET):
            break
    starts = starts[: st[4] + 1]
    edge = [(e >> 1, e & 1) for e in edges.tolist()]
    return [edge[a:b] for a, b in zip(starts[:-1].tolist(), starts[1:].tolist(), strict=True)]


@njit(cache=True)
def _point_grid(
    xs: np.ndarray, ys: np.ndarray, gx: float, gy: float, cell: float, nx: int, ny: int
) -> tuple:  # type: ignore[type-arg]
    """The points of each cell of a uniform grid: cell c holds those of start[c]:start[c + 1]."""
    cx = np.minimum(((xs - gx) / cell).astype(np.int64), nx - 1)
    cy = np.minimum(((ys - gy) / cell).astype(np.int64), ny - 1)
    c = cx * ny + cy
    start = np.zeros(nx * ny + 1, dtype=np.int64)
    for k in range(len(c)):
        start[c[k] + 1] += 1
    start = np.cumsum(start)
    fill = start[:-1].copy()
    points = np.empty(len(c), dtype=np.int64)
    for k in range(len(c)):
        points[fill[c[k]]] = k
        fill[c[k]] += 1
    return start, points


@njit(cache=True)
def _nodes(
    ex: np.ndarray,
    ey: np.ndarray,
    tolerance: float,
    e0: int,
    e1: int,
    node: np.ndarray,
    start: np.ndarray,
    points: np.ndarray,
    gx: float,
    gy: float,
    cell: float,
    nx: int,
    ny: int,
) -> None:
    """The nodes of the ends e0 to e1, into `node`, which holds the earlier ends' already.
    Each end not yet in a node, in order, starts one with the free ends within the
    tolerance of it (in its cell and those around: cells are as wide as the tolerance at
    least), so a node spans at most twice the tolerance: joined from neighbour to
    neighbour, the ends of a dense drawing would make one node across the sheet, and its
    strokes would jump across it with the pen down. The first end is the node."""
    tol2 = tolerance * tolerance
    for e in range(e0, e1):
        if node[e] >= 0:
            continue
        node[e] = e
        cx = min(int((ex[e] - gx) / cell), nx - 1)
        cy = min(int((ey[e] - gy) / cell), ny - 1)
        for i in range(max(cx - 1, 0), min(cx + 1, nx - 1) + 1):
            for j in range(max(cy - 1, 0), min(cy + 1, ny - 1) + 1):
                c = i * ny + j
                for k in range(start[c], start[c + 1]):
                    f = points[k]
                    if node[f] < 0 and (ex[f] - ex[e]) ** 2 + (ey[f] - ey[e]) ** 2 <= tol2:
                        node[f] = e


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


def merge_network(
    lines: list[Line], tolerance: float, tick: Tick = no_tick
) -> tuple[list[Line], list[bool]]:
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
    touching, meets, (hit_end, hit_line, along, point) = _hits(real, tolerance, tick)
    alone = [ln for ln, t in zip(real, touching, strict=True) if not t]
    linked = [ln for ln, t in zip(real, touching, strict=True) if t]
    out: list[Line] = list(alone)
    joined = [False] * len(alone)
    if linked:
        # the hits, renumbered among the linked lines (every hit is between two of them)
        new = np.cumsum(touching) - 1
        hits = (2 * new[hit_end // 2] + hit_end % 2, new[hit_line], along, point)
        own = meets.reshape(-1, 2)[touching].ravel()
        pieces, _ = _pieces(linked, tolerance, (own, hits), tick)
        for count, trail in enumerate(_trails(pieces, tolerance, tick)):
            if count % 20_000 == 0:
                tick("Fusion", 1.0)
            parts = [pieces[k] if back == 0 else pieces[k][::-1] for k, back in trail]
            out.append(_concat(parts))
            joined.append(len(parts) > 1)
    return out + dots, joined + [False] * len(dots)
