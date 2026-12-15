"""NET-4: drop the parts of each line that run within the tolerance of an earlier line.

Compiled with numba. The lines are read in order; each segment of a line is tested against
the segments kept so far (found through a uniform grid): the points of a segment within the
tolerance of a kept segment form one interval along it (the capsule around a segment is
convex), computed exactly. What no interval covers is kept, unless it is no longer than the
tolerance; the kept pieces join the grid once their whole line is done. Within a line
only an exact retrace (back over its own earlier segment, for longer than the tolerance)
is removed: the near-parallel segments of a curve are not overlaps.
"""

from __future__ import annotations

import time

import numpy as np
from numba import njit

from .model import Line
from .progress import Tick, no_tick

MAX_CELLS = 4_000_000
MIN_CELL = 0.3  # mm: the grid's smallest cell (finer is slower on sparse drawings)
EMPTY = 1e-12  # a covered interval shorter than this (a tangent) cuts nothing
RETRACE = 1e-7  # mm: a line running this close to its own earlier segment retraces it

KEPT, REMOVED, WHOLE = 0, 1, 2  # kinds of output piece: WHOLE is the input line, unchanged


@njit(cache=True)
def _grow(a: np.ndarray, n: int) -> np.ndarray:
    """`a`, with room for index `n`."""
    while n >= len(a):
        a = np.concatenate((a, np.empty_like(a)))
    return a


@njit(cache=True)
def _span(f0: float, f1: float, lo: float, hi: float) -> tuple[float, float]:
    """The t where lo <= f0 + t * f1 <= hi."""
    if f1 == 0.0:
        if lo <= f0 <= hi:
            return -np.inf, np.inf
        return np.inf, -np.inf
    t0, t1 = (lo - f0) / f1, (hi - f0) / f1
    return (t0, t1) if t0 <= t1 else (t1, t0)


@njit(cache=True)
def _covered(
    ax: float,
    ay: float,
    dx: float,
    dy: float,
    cx: float,
    cy: float,
    ex: float,
    ey: float,
    r: float,
) -> tuple[float, float]:
    """The t in [0, 1] where A + t * D lies within r of the segment CE (empty if lo > hi)."""
    ux, uy = ex - cx, ey - cy
    l2 = ux * ux + uy * uy
    wx, wy = ax - cx, ay - cy
    a = dx * dx + dy * dy
    if a == 0.0:  # a point: within r of CE or not
        t = 0.0 if l2 == 0.0 else min(max((wx * ux + wy * uy) / l2, 0.0), 1.0)
        px, py = wx - t * ux, wy - t * uy
        return (0.0, 1.0) if px * px + py * py <= r * r else (1.0, 0.0)
    lo, hi = np.inf, -np.inf
    for k in range(2):  # the discs at both ends
        px, py = (wx, wy) if k == 0 else (ax - ex, ay - ey)
        bh = px * dx + py * dy
        disc = bh * bh - a * (px * px + py * py - r * r)
        if disc >= 0.0:
            s = np.sqrt(disc)
            lo, hi = min(lo, (-bh - s) / a), max(hi, (-bh + s) / a)
    if l2 > 0.0:  # the band along the segment
        rl = r * np.sqrt(l2)
        p0, p1 = _span(wx * ux + wy * uy, dx * ux + dy * uy, 0.0, l2)
        q0, q1 = _span(ux * wy - uy * wx, ux * dy - uy * dx, -rl, rl)
        s0, s1 = max(p0, q0), min(p1, q1)
        if s0 <= s1:
            lo, hi = min(lo, s0), max(hi, s1)
    return max(lo, 0.0), min(hi, 1.0)


@njit(cache=True)
def _cells(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    pad: float,
    gx: float,
    gy: float,
    cell: float,
    nx: int,
    ny: int,
) -> tuple[int, int, int, int]:
    """The range of grid cells under the box of (x0, y0) and (x1, y1), grown by `pad`."""
    i0 = min(max(int((min(x0, x1) - pad - gx) / cell), 0), nx - 1)
    i1 = min(max(int((max(x0, x1) + pad - gx) / cell), 0), nx - 1)
    j0 = min(max(int((min(y0, y1) - pad - gy) / cell), 0), ny - 1)
    j1 = min(max(int((max(y0, y1) + pad - gy) / cell), 0), ny - 1)
    return i0, i1, j0, j1


@njit(cache=True)
def _at(xs: np.ndarray, ys: np.ndarray, a: int, m: int, w: float) -> tuple[float, float]:
    """The point at w = segment + t along the line of m >= 2 points starting at a."""
    j = min(int(w), m - 2)
    t = w - j
    return xs[a + j] + (xs[a + j + 1] - xs[a + j]) * t, ys[a + j] + (ys[a + j + 1] - ys[a + j]) * t


@njit(cache=True)
def _emit(
    xs: np.ndarray,
    ys: np.ndarray,
    a: int,
    m: int,
    u: float,
    v: float,
    ox: np.ndarray,
    oy: np.ndarray,
    npt: int,
) -> tuple[np.ndarray, np.ndarray, int, float]:
    """The piece of the line from u to v appended to (ox, oy), and its length."""
    ox, oy = _grow(ox, npt + m + 2), _grow(oy, npt + m + 2)
    if m < 2:
        ox[npt], oy[npt] = xs[a], ys[a]
        return ox, oy, npt + 1, 0.0
    first = npt
    ox[npt], oy[npt] = _at(xs, ys, a, m, u)
    npt += 1
    for k in range(int(u) + 1, m):
        if k >= v:
            break
        ox[npt], oy[npt] = xs[a + k], ys[a + k]
        npt += 1
    ox[npt], oy[npt] = _at(xs, ys, a, m, v)
    npt += 1
    length = 0.0
    for q in range(first, npt - 1):
        length += np.hypot(ox[q + 1] - ox[q], oy[q + 1] - oy[q])
    return ox, oy, npt, length


@njit(cache=True)
def _retraced(
    xs: np.ndarray, ys: np.ndarray, a: int, m: int, tol: float
) -> tuple[np.ndarray, np.ndarray]:
    """Where the line of m points starting at a runs again over itself (within RETRACE of an
    earlier segment of its own) for longer than `tol`: intervals along it, u = segment + t.
    Only an exact retrace counts: the near-parallel segments of a curve are its own ink."""
    lo_out, hi_out = np.empty(8), np.empty(8)
    nu = 0
    if m < 3:
        return lo_out[:0], hi_out[:0]
    nseg = m - 1
    # a grid of the line's own segments, filled as they are passed
    bx0, by0 = xs[a : a + m].min(), ys[a : a + m].min()
    bw, bh = xs[a : a + m].max() - bx0, ys[a : a + m].max() - by0
    # cells of about a segment (a line that runs over itself crowds its own few curves),
    # at most 16 per segment
    walked = 0.0
    for j in range(nseg):
        walked += np.hypot(xs[a + j + 1] - xs[a + j], ys[a + j + 1] - ys[a + j])
    cell = max(walked / nseg, np.sqrt(max(bw * bh, 1e-12) / (16 * nseg)), 1e-6)
    nx, ny = int(bw / cell) + 1, int(bh / cell) + 1
    brute = nseg <= 64
    head = np.full(1 if brute else nx * ny, -1, dtype=np.int64)
    nxt, of = np.empty(4 * nseg + 16, dtype=np.int64), np.empty(4 * nseg + 16, dtype=np.int64)
    nnode = 0
    stamp = np.full(nseg, -1, dtype=np.int64)
    clo, chi = np.empty(16), np.empty(16)
    for j in range(nseg):
        ax, ay = xs[a + j], ys[a + j]
        dx, dy = xs[a + j + 1] - ax, ys[a + j + 1] - ay
        nc = 0
        if brute:
            for s in range(j):
                lo, hi = _covered(
                    ax, ay, dx, dy, xs[a + s], ys[a + s], xs[a + s + 1], ys[a + s + 1], RETRACE
                )
                if hi - lo > EMPTY:
                    clo, chi = _grow(clo, nc), _grow(chi, nc)
                    clo[nc], chi[nc] = lo, hi
                    nc += 1
        else:
            i0, i1, j0, j1 = _cells(
                ax,
                ay,
                ax + dx,
                ay + dy,
                RETRACE,
                bx0,
                by0,
                cell,
                nx,
                ny,
            )
            for ci in range(i0, i1 + 1):
                for cj in range(j0, j1 + 1):
                    node = head[cj * nx + ci]
                    while node >= 0:
                        s = of[node]
                        node = nxt[node]
                        if stamp[s] == j:
                            continue
                        stamp[s] = j
                        lo, hi = _covered(
                            ax,
                            ay,
                            dx,
                            dy,
                            xs[a + s],
                            ys[a + s],
                            xs[a + s + 1],
                            ys[a + s + 1],
                            RETRACE,
                        )
                        if hi - lo > EMPTY:
                            clo, chi = _grow(clo, nc), _grow(chi, nc)
                            clo[nc], chi[nc] = lo, hi
                            nc += 1
            i0, i1, j0, j1 = _cells(ax, ay, ax + dx, ay + dy, 0.0, bx0, by0, cell, nx, ny)
            for ci in range(i0, i1 + 1):
                for cj in range(j0, j1 + 1):
                    c = cj * nx + ci
                    nxt, of = _grow(nxt, nnode), _grow(of, nnode)
                    nxt[nnode], of[nnode] = head[c], j
                    head[c] = nnode
                    nnode += 1
        if nc:
            for k in np.argsort(clo[:nc]):
                lo, hi = j + clo[k], j + chi[k]
                if nu and lo <= hi_out[nu - 1]:
                    hi_out[nu - 1] = max(hi_out[nu - 1], hi)
                else:
                    lo_out, hi_out = _grow(lo_out, nu), _grow(hi_out, nu)
                    lo_out[nu], hi_out[nu] = lo, hi
                    nu += 1
    # only the retraces longer than the tolerance: a hairpin's tip is not one
    cum = np.zeros(m)
    for j in range(nseg):
        cum[j + 1] = cum[j] + np.hypot(xs[a + j + 1] - xs[a + j], ys[a + j + 1] - ys[a + j])
    keep = 0
    for k in range(nu):
        if _along(cum, hi_out[k], nseg) - _along(cum, lo_out[k], nseg) > tol:
            lo_out[keep], hi_out[keep] = lo_out[k], hi_out[k]
            keep += 1
    return lo_out[:keep], hi_out[:keep]


@njit(cache=True)
def _along(cum: np.ndarray, u: float, nseg: int) -> float:
    """The length along the line up to u = segment + t, from its cumulated lengths."""
    j = min(int(u), nseg - 1)
    out: float = cum[j] + (cum[j + 1] - cum[j]) * (u - j)
    return out


@njit(cache=True)
def _union(
    alo: np.ndarray, ahi: np.ndarray, blo: np.ndarray, bhi: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """The union of two sorted lists of disjoint intervals, sorted and disjoint."""
    lo, hi = np.concatenate((alo, blo)), np.concatenate((ahi, bhi))
    order = np.argsort(lo, kind="mergesort")
    olo, ohi = np.empty(len(lo)), np.empty(len(lo))
    n = 0
    for k in order:
        if n and lo[k] <= ohi[n - 1]:
            ohi[n - 1] = max(ohi[n - 1], hi[k])
        else:
            olo[n], ohi[n] = lo[k], hi[k]
            n += 1
    return olo[:n], ohi[:n]


@njit(cache=True)
def _kernel(
    xs: np.ndarray,
    ys: np.ndarray,
    offsets: np.ndarray,
    tol: float,
    gx: float,
    gy: float,
    cell: float,
    nx: int,
    ny: int,
    i0: int,
    i1: int,
    state: tuple[np.ndarray, ...],
    head: np.ndarray,
    counters: np.ndarray,
) -> tuple[tuple[np.ndarray, ...], tuple[np.ndarray, ...]]:
    """Lines i0 to i1, after the lines before them (`state`, `head` and `counters` carry
    the kept segments and their grid from one call to the next). Output pieces: points
    (x, y), start of each piece in them (and the end), its line and its kind (KEPT,
    REMOVED, or WHOLE with no points: the line as it is); then the new state."""
    # the kept segments, and the grid: per cell (head) a linked list of nodes, each a segment
    sax, say, sbx, sby, stamp, nxt, of = state
    nseg, registered, nnode, query = counters[0], counters[1], counters[2], counters[3]
    ox, oy = np.empty(1024), np.empty(1024)
    npt = 0
    start = np.zeros(1024, dtype=np.int64)
    line = np.empty(1024, dtype=np.int64)
    kind = np.empty(1024, dtype=np.int8)
    npc = 0
    ulo, uhi = np.empty(64), np.empty(64)  # covered intervals of the line, along it
    clo, chi = np.empty(64), np.empty(64)  # covered intervals of one segment
    for i in range(i0, i1):
        a, m = offsets[i], offsets[i + 1] - offsets[i]
        nu = 0
        for j in range(m - 1):
            ax, ay = xs[a + j], ys[a + j]
            dx, dy = xs[a + j + 1] - ax, ys[a + j + 1] - ay
            nc = 0
            parts = int(np.sqrt(dx * dx + dy * dy) / cell) + 1
            for q in range(parts):
                t0, t1 = q / parts, (q + 1) / parts
                i0, i1, j0, j1 = _cells(
                    ax + dx * t0,
                    ay + dy * t0,
                    ax + dx * t1,
                    ay + dy * t1,
                    tol,
                    gx,
                    gy,
                    cell,
                    nx,
                    ny,
                )
                for ci in range(i0, i1 + 1):
                    for cj in range(j0, j1 + 1):
                        node = head[cj * nx + ci]
                        while node >= 0:
                            s = of[node]
                            node = nxt[node]
                            if stamp[s] == query:
                                continue
                            stamp[s] = query
                            lo, hi = _covered(ax, ay, dx, dy, sax[s], say[s], sbx[s], sby[s], tol)
                            if hi - lo > EMPTY:
                                clo, chi = _grow(clo, nc), _grow(chi, nc)
                                clo[nc], chi[nc] = lo, hi
                                nc += 1
            query += 1
            if nc:
                for k in np.argsort(clo[:nc]):
                    lo, hi = j + clo[k], j + chi[k]
                    if nu and lo <= uhi[nu - 1]:
                        uhi[nu - 1] = max(uhi[nu - 1], hi)
                    else:
                        ulo, uhi = _grow(ulo, nu), _grow(uhi, nu)
                        ulo[nu], uhi[nu] = lo, hi
                        nu += 1
        back_lo, back_hi = _retraced(xs, ys, a, m, tol)
        if len(back_lo):
            ulo, uhi = _union(ulo[:nu], uhi[:nu], back_lo, back_hi)
            nu = len(ulo)
        first = npc
        whole = False
        if nu == 0 and m >= 2:  # nothing covers the line: kept as it is if long enough
            length = 0.0
            for j in range(m - 1):
                length += np.hypot(xs[a + j + 1] - xs[a + j], ys[a + j + 1] - ys[a + j])
            if length > tol:
                whole = True
                start, line, kind = _grow(start, npc + 1), _grow(line, npc), _grow(kind, npc)
                start[npc], line[npc], kind[npc] = npt, i, WHOLE
                npc += 1
                start[npc] = npt
                for j in range(m - 1):
                    sax, say = _grow(sax, nseg), _grow(say, nseg)
                    sbx, sby = _grow(sbx, nseg), _grow(sby, nseg)
                    sax[nseg], say[nseg] = xs[a + j], ys[a + j]
                    sbx[nseg], sby[nseg] = xs[a + j + 1], ys[a + j + 1]
                    nseg += 1
        if not whole:  # the runs along the line, covered or not, from u to v
            end = float(max(m - 1, 0))
            u = 0.0
            for k in range(nu + 1):
                v = ulo[k] if k < nu else end
                for covered in (False, True):
                    if covered:
                        if k == nu:
                            break
                        u, v = ulo[k], uhi[k]
                    elif not (v > u + EMPTY or (k == 0 and nu == 0)):
                        continue
                    start, line, kind = _grow(start, npc + 1), _grow(line, npc), _grow(kind, npc)
                    start[npc], line[npc] = npt, i
                    ox, oy, npt, length = _emit(xs, ys, a, m, u, v, ox, oy, npt)
                    kind[npc] = REMOVED if covered or length <= tol else KEPT
                    npc += 1
                    start[npc] = npt
                if k < nu:
                    u = uhi[k]
            for p in range(first, npc):
                if kind[p] != KEPT:
                    continue
                for q in range(start[p], start[p + 1] - 1):
                    sax, say = _grow(sax, nseg), _grow(say, nseg)
                    sbx, sby = _grow(sbx, nseg), _grow(sby, nseg)
                    sax[nseg], say[nseg] = ox[q], oy[q]
                    sbx[nseg], sby[nseg] = ox[q + 1], oy[q + 1]
                    nseg += 1
        # the new kept segments into the grid cells they cross
        stamp = _grow(stamp, nseg)
        for s in range(registered, nseg):
            stamp[s] = -1
            dx, dy = sbx[s] - sax[s], sby[s] - say[s]
            parts = int(np.sqrt(dx * dx + dy * dy) / cell) + 1
            for q in range(parts):
                t0, t1 = q / parts, (q + 1) / parts
                i0, i1, j0, j1 = _cells(
                    sax[s] + dx * t0,
                    say[s] + dy * t0,
                    sax[s] + dx * t1,
                    say[s] + dy * t1,
                    0.0,
                    gx,
                    gy,
                    cell,
                    nx,
                    ny,
                )
                for ci in range(i0, i1 + 1):
                    for cj in range(j0, j1 + 1):
                        c = cj * nx + ci
                        if head[c] >= 0 and of[head[c]] == s:
                            continue
                        nxt, of = _grow(nxt, nnode), _grow(of, nnode)
                        nxt[nnode], of[nnode] = head[c], s
                        head[c] = nnode
                        nnode += 1
        registered = nseg
    counters[0], counters[1], counters[2], counters[3] = nseg, registered, nnode, query
    return (ox[:npt], oy[:npt], start[: npc + 1], line[:npc], kind[:npc]), (
        sax,
        say,
        sbx,
        sby,
        stamp,
        nxt,
        of,
    )


CHUNK_POINTS = 5_000  # points of lines in the first chunk between two ticks
CHUNK_SECONDS = 0.3  # the time a chunk should take, at most


def remove_overlaps(
    lines: list[Line], tolerance: float, tick: Tick = no_tick
) -> tuple[list[Line], list[Line]]:
    """Kept lines and pieces, in order, and the removed pieces (covered, or too short)."""
    if tolerance <= 0 or not lines:
        return lines, []
    counts = np.array([len(ln) for ln in lines], dtype=np.int64)
    offsets = np.concatenate([[0], np.cumsum(counts)]).astype(np.int64)
    pts = np.concatenate(lines)
    xs, ys = np.ascontiguousarray(pts.real), np.ascontiguousarray(pts.imag)
    gx, gy = xs.min() - tolerance, ys.min() - tolerance
    w, h = xs.max() + tolerance - gx, ys.max() + tolerance - gy
    cell = max(4 * tolerance, MIN_CELL, np.sqrt(w * h / MAX_CELLS))
    nx, ny = int(w / cell) + 1, int(h / cell) + 1
    state: tuple[np.ndarray, ...] = (
        *(np.empty(1024) for _ in range(4)),
        np.full(1024, -1, dtype=np.int64),
        np.empty(4096, dtype=np.int64),
        np.empty(4096, dtype=np.int64),
    )
    head = np.full(nx * ny, -1, dtype=np.int64)
    counters = np.zeros(4, dtype=np.int64)
    # the lines in chunks, a tick between two; a chunk's size follows the time the last one
    # took, so a cancel stops the work within a fraction of a second (the output does not
    # depend on the chunks)
    kept: list[Line] = []
    removed: list[Line] = []
    budget, i0 = CHUNK_POINTS, 0
    while i0 < len(lines):
        tick("Superpositions", i0 / len(lines))
        i1 = max(int(np.searchsorted(offsets, offsets[i0] + budget, side="right")) - 1, i0 + 1)
        i1 = min(i1, len(lines))
        began = time.perf_counter()
        out, state = _kernel(
            xs, ys, offsets, tolerance, gx, gy, cell, nx, ny, i0, i1, state, head, counters
        )
        ox, oy, start, owner, kind = out
        piece_pts = ox + 1j * oy
        at = start.tolist()
        for p, (i, k) in enumerate(zip(owner.tolist(), kind.tolist(), strict=True)):
            if k == WHOLE:
                kept.append(lines[i])
            else:
                (kept if k == KEPT else removed).append(piece_pts[at[p] : at[p + 1]])
        took = time.perf_counter() - began
        budget = (
            budget * 2
            if took < CHUNK_SECONDS / 3
            else budget // 2
            if took > CHUNK_SECONDS
            else budget
        )
        budget, i0 = max(budget, 100), i1
    return kept, removed
