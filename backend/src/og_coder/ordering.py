"""OPT-2 and OPT-3: the greedy nearest-end ordering of the lines, compiled with numba.

Each step takes the free line end nearest to the pen (a uniform grid of the ends, searched
ring by ring), draws that line from it, and, for a closed line with reloop, starts it at its
vertex nearest to the pen. The grid is rebuilt on the free ends once half of them are used.
"""

from __future__ import annotations

import time

import numpy as np
from numba import njit

from .progress import Tick, no_tick

ENDS_PER_CELL = 2.0


@njit(cache=True)
def _build(ends: np.ndarray, free: np.ndarray) -> tuple:  # type: ignore[type-arg]
    rows = np.flatnonzero(free)
    xs, ys = ends[rows, 0], ends[rows, 1]
    x0, y0 = xs.min(), ys.min()
    w, h = max(xs.max() - x0, 1e-9), max(ys.max() - y0, 1e-9)
    # the longer side bounds it too, so ends in one row (h about 0) get a few cells, not 4096
    size = max(
        np.sqrt(w * h * ENDS_PER_CELL / len(rows)), max(w, h) * ENDS_PER_CELL / len(rows), 1e-6
    )
    nx = min(int(w / size) + 1, 4096)
    ny = min(int(h / size) + 1, 4096)
    size = max(w / nx, h / ny) * (1 + 1e-9)
    cell = np.minimum((xs - x0) / size, nx - 1).astype(np.int64) * ny + np.minimum(
        (ys - y0) / size, ny - 1
    ).astype(np.int64)
    order = np.argsort(cell, kind="mergesort")
    start = np.zeros(nx * ny + 1, dtype=np.int64)
    for c in cell:
        start[c + 1] += 1
    start = np.cumsum(start)
    return rows[order], start, x0, y0, size, nx, ny


@njit(cache=True)
def _scan(
    c: int,
    px: float,
    py: float,
    ends: np.ndarray,
    used: np.ndarray,
    grid_rows: np.ndarray,
    start: np.ndarray,
    best: int,
    best_d: float,
) -> tuple:  # type: ignore[type-arg]
    """The nearer of (best, best_d) and the free ends of cell c; the lowest row on a tie."""
    for k in range(start[c], start[c + 1]):
        row = grid_rows[k]
        if used[row // 2]:
            continue
        d = (ends[row, 0] - px) ** 2 + (ends[row, 1] - py) ** 2
        if d < best_d or (d == best_d and row < best):
            best, best_d = row, d
    return best, best_d


@njit(cache=True)
def _nearest(
    px: float,
    py: float,
    ends: np.ndarray,
    used: np.ndarray,
    grid_rows: np.ndarray,
    start: np.ndarray,
    x0: float,
    y0: float,
    size: float,
    nx: int,
    ny: int,
) -> int:
    """The free end nearest to (px, py); the lowest row on a tie."""
    cx = min(max(int((px - x0) // size), 0), nx - 1)
    cy = min(max(int((py - y0) // size), 0), ny - 1)
    best, best_d = -1, np.inf
    r = 0
    while True:
        # the ring's cells inside the grid only: a flat grid (ends in one row) has rings
        # thousands of cells wide, which a scan of the whole square would make cubic
        j_lo, j_hi = max(cy - r, 0), min(cy + r, ny - 1)
        for i in range(max(cx - r, 0), min(cx + r, nx - 1) + 1):
            if i == cx - r or i == cx + r:
                for j in range(j_lo, j_hi + 1):
                    best, best_d = _scan(
                        i * ny + j, px, py, ends, used, grid_rows, start, best, best_d
                    )
            else:
                if cy - r >= 0:
                    best, best_d = _scan(
                        i * ny + cy - r, px, py, ends, used, grid_rows, start, best, best_d
                    )
                if cy + r < ny:
                    best, best_d = _scan(
                        i * ny + cy + r, px, py, ends, used, grid_rows, start, best, best_d
                    )
        lo_x, hi_x = x0 + (cx - r) * size, x0 + (cx + r + 1) * size
        lo_y, hi_y = y0 + (cy - r) * size, y0 + (cy + r + 1) * size
        if cx - r <= 0 and cy - r <= 0 and cx + r >= nx - 1 and cy + r >= ny - 1:
            return best  # the whole grid searched
        if best >= 0 and lo_x <= px <= hi_x and lo_y <= py <= hi_y:
            margin = min(px - lo_x, hi_x - px, py - lo_y, hi_y - py)
            if best_d <= margin * margin:
                return best
        r += 1


@njit(cache=True)
def _steps(
    ends: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    offsets: np.ndarray,
    closed: np.ndarray,
    reloop: bool,
    used: np.ndarray,
    rows: np.ndarray,
    turns: np.ndarray,
    free: np.ndarray,
    grid: tuple,  # type: ignore[type-arg]
    since: int,
    step0: int,
    step1: int,
    px: float,
    py: float,
) -> tuple:  # type: ignore[type-arg]
    """Steps step0 to step1 of the ordering; returns the state the next steps start from."""
    n = len(closed)
    grid_rows, start, x0, y0, size, nx, ny = grid
    for step in range(step0, step1):
        if since > (n - step) and n - step > 64:
            for i in range(n):
                free[2 * i] = free[2 * i + 1] = not used[i]
            grid_rows, start, x0, y0, size, nx, ny = _build(ends, free)
            since = 0
        row = _nearest(px, py, ends, used, grid_rows, start, x0, y0, size, nx, ny)
        line = row // 2
        used[line] = True
        since += 1
        rows[step] = row
        a, b = offsets[line], offsets[line + 1]
        count = b - a
        last = a + count - 1 if row % 2 == 0 else a  # where the oriented line ends
        if reloop and closed[line]:
            # np.argmin over the oriented line without its closing point: first minimum
            k, best = 0, np.inf
            for t in range(count - 1):
                q = a + t if row % 2 == 0 else b - 1 - t
                d = abs(complex(xs[q] - px, ys[q] - py))
                if d < best:
                    k, best = t, d
            turns[step] = k
            if k:
                last = a + k if row % 2 == 0 else b - 1 - k
        px, py = xs[last], ys[last]
    return (grid_rows, start, x0, y0, size, nx, ny), since, px, py


CHUNK_SECONDS = 0.2  # time of the ordering between two ticks


def greedy_order(
    ends: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    offsets: np.ndarray,
    closed: np.ndarray,
    sx: float,
    sy: float,
    reloop: bool,
    tick: Tick = no_tick,
) -> tuple[np.ndarray, np.ndarray]:
    """The rows taken in turn (row 2i: line i forwards, 2i + 1: backwards) and, for each,
    the vertex a closed line starts from (0: as it is). Run in chunks of about
    CHUNK_SECONDS with a tick between; the chunks carry the whole state, so the result is
    the same as in one run."""
    n = len(closed)
    used = np.zeros(n, dtype=np.bool_)
    rows = np.empty(n, dtype=np.int64)
    turns = np.zeros(n, dtype=np.int64)
    if not n:
        return rows, turns
    free = np.ones(2 * n, dtype=np.bool_)
    grid = _build(ends, free)
    since, px, py = 0, float(sx), float(sy)
    step, chunk = 0, 2048
    while step < n:
        tick("Ordre des tracés", step / n)
        stop = min(n, step + chunk)
        t0 = time.perf_counter()
        grid, since, px, py = _steps(
            ends, xs, ys, offsets, closed, reloop, used, rows, turns, free, grid, since,
            step, stop, px, py,
        )  # fmt: skip
        took = time.perf_counter() - t0
        chunk = int(min(max(chunk * CHUNK_SECONDS / max(took, 1e-4), 256), 4 * chunk))
        step = stop
    return rows, turns
