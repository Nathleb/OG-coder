"""Numba kernels of the simulated effects: reaction-diffusion, differential growth,
strange attractors and circle packing. The effects call them in chunks, so that a
computation can be cancelled between two chunks (GEN-5)."""

from __future__ import annotations

import math

import numpy as np
from numba import njit, prange


@njit(cache=True, inline="always")
def _gray_scott_cell(a, b, a2, b2, feed, kill, i, im, ip, j, jm, jp):  # type: ignore[no-untyped-def]
    aij = a[i, j]
    bij = b[i, j]
    la = (
        -aij
        + np.float32(0.2) * (a[im, j] + a[ip, j] + a[i, jm] + a[i, jp])
        + np.float32(0.05) * (a[im, jm] + a[im, jp] + a[ip, jm] + a[ip, jp])
    )
    lb = (
        -bij
        + np.float32(0.2) * (b[im, j] + b[ip, j] + b[i, jm] + b[i, jp])
        + np.float32(0.05) * (b[im, jm] + b[im, jp] + b[ip, jm] + b[ip, jp])
    )
    abb = aij * bij * bij
    f = feed[i, j]
    na = aij + la - abb + f * (np.float32(1.0) - aij)
    nb = bij + np.float32(0.5) * lb + abb - (kill[i, j] + f) * bij
    a2[i, j] = min(np.float32(1.0), max(np.float32(0.0), na))
    # no slow subnormals: what is nearly gone is gone
    b2[i, j] = min(np.float32(1.0), nb) if nb > np.float32(1e-20) else np.float32(0.0)


@njit(cache=True, parallel=True, fastmath=True)
def _gray_scott_step(
    a: np.ndarray, b: np.ndarray, a2: np.ndarray, b2: np.ndarray, feed: np.ndarray, kill: np.ndarray
) -> None:
    """One step over float32 grids. Inside a row the neighbours need no bound check, so the
    compiler turns the loop into vector instructions; the first and last column reflect."""
    h, w = a.shape
    for i in prange(h):
        im = max(i - 1, 0)
        ip = min(i + 1, h - 1)
        _gray_scott_cell(a, b, a2, b2, feed, kill, i, im, ip, 0, 0, min(1, w - 1))
        for j in range(1, w - 1):
            _gray_scott_cell(a, b, a2, b2, feed, kill, i, im, ip, j, j - 1, j + 1)
        if w > 1:
            _gray_scott_cell(a, b, a2, b2, feed, kill, i, im, ip, w - 1, w - 2, w - 1)


def gray_scott(
    a: np.ndarray,
    b: np.ndarray,
    feed: float | np.ndarray,
    kill: float | np.ndarray,
    steps: int,
) -> tuple[np.ndarray, np.ndarray]:
    """`steps` steps of the Gray-Scott reaction-diffusion (after K. Sims): A feeds, B eats A
    and dies. 3x3 Laplacian, diffusion 1 and 0.5, borders reflected. Feed and kill are one
    value, or one per cell, so that the pattern changes across the grid."""
    # float32 halves the memory each step reads, the bound of this kernel
    a = np.ascontiguousarray(a, np.float32)
    b = np.ascontiguousarray(b, np.float32)
    feed = np.ascontiguousarray(np.broadcast_to(np.asarray(feed, np.float32), a.shape))
    kill = np.ascontiguousarray(np.broadcast_to(np.asarray(kill, np.float32), a.shape))
    a2, b2 = np.empty_like(a), np.empty_like(b)
    if _gray_scott_run(a, b, a2, b2, feed, kill, steps):
        return a2, b2
    return a, b


@njit(cache=True)
def _gray_scott_run(
    a: np.ndarray,
    b: np.ndarray,
    a2: np.ndarray,
    b2: np.ndarray,
    feed: np.ndarray,
    kill: np.ndarray,
    steps: int,
) -> bool:
    """Steps back and forth between the two buffers; True if the result is in a2, b2."""
    for s in range(steps):
        if s % 2 == 0:
            _gray_scott_step(a, b, a2, b2, feed, kill)
        else:
            _gray_scott_step(a2, b2, a, b, feed, kill)
    return steps % 2 == 1


@njit(cache=True, nogil=True)
def grow(
    px: np.ndarray,
    py: np.ndarray,
    nxt: np.ndarray,
    prv: np.ndarray,
    n: int,
    iterations: int,
    radius: float,
    max_edge: float,
    attraction: float,
    repulsion: float,
    bounds: np.ndarray,
    rate: float,
    seed: int,
    stop: np.ndarray,
) -> int:
    """Differential growth: closed chains of nodes pulled towards their neighbours, pushed
    away from every other node nearer than `radius`, and split where an edge grows longer
    than `max_edge`, or at random at `rate` per edge and step. Arrays have room for len(px)
    nodes; returns the new count. Returns early once `stop[0]` is set (GEN-5): nodes piled
    in a few cells make one step take seconds."""
    np.random.seed(seed)
    x0, y0, x1, y1 = bounds[0], bounds[1], bounds[2], bounds[3]
    cap = len(px)
    gw = int((x1 - x0) / radius) + 1
    gh = int((y1 - y0) / radius) + 1
    head = np.empty(gw * gh, dtype=np.int64)
    link = np.empty(cap, dtype=np.int64)
    fx = np.empty(cap)
    fy = np.empty(cap)
    crowd = np.zeros(cap, dtype=np.int64)  # nodes within `radius`: a crowded node stops growing
    for _ in range(iterations):
        head[:] = -1
        for i in range(n):
            c = min(gw - 1, max(0, int((px[i] - x0) / radius)))
            r = min(gh - 1, max(0, int((py[i] - y0) / radius)))
            link[i] = head[r * gw + c]
            head[r * gw + c] = i
        for i in range(n):
            if i % 256 == 0 and stop[0]:
                return n
            a, b = prv[i], nxt[i]
            ax = 0.5 * (px[a] + px[b]) - px[i]
            ay = 0.5 * (py[a] + py[b]) - py[i]
            rx = 0.0
            ry = 0.0
            near = 0
            c = min(gw - 1, max(0, int((px[i] - x0) / radius)))
            r = min(gh - 1, max(0, int((py[i] - y0) / radius)))
            for rr in range(max(0, r - 1), min(gh, r + 2)):
                for cc in range(max(0, c - 1), min(gw, c + 2)):
                    j = head[rr * gw + cc]
                    while j >= 0:
                        if j != i and j != a and j != b:
                            dx = px[i] - px[j]
                            dy = py[i] - py[j]
                            d = math.sqrt(dx * dx + dy * dy)
                            if 1e-9 < d < radius:
                                near += 1
                                k = (radius - d) / (radius * d)
                                rx += dx * k
                                ry += dy * k
                        j = link[j]
            crowd[i] = near
            fx[i] = attraction * ax + repulsion * rx
            fy[i] = attraction * ay + repulsion * ry
        limit = 0.25 * radius
        for i in range(n):
            d = math.sqrt(fx[i] * fx[i] + fy[i] * fy[i])
            if d > limit:
                fx[i] *= limit / d
                fy[i] *= limit / d
            px[i] = min(x1, max(x0, px[i] + fx[i]))
            py[i] = min(y1, max(y0, py[i] + fy[i]))
        count = n
        for i in range(count):
            if n >= cap:
                break
            b = nxt[i]
            dx = px[b] - px[i]
            dy = py[b] - py[i]
            # long edges split, and a few at random: the growth itself
            free = crowd[i] < 8 and np.random.random() < rate
            if dx * dx + dy * dy > max_edge * max_edge or free:
                px[n] = 0.5 * (px[i] + px[b])
                py[n] = 0.5 * (py[i] + py[b])
                nxt[i] = n
                prv[n] = i
                nxt[n] = b
                prv[b] = n
                crowd[n] = crowd[i]
                n += 1
    return n


@njit(cache=True, inline="always")
def _gumowski(x: float, mu: float) -> float:
    return mu * x + 2.0 * (1.0 - mu) * x * x / (1.0 + x * x)


@njit(cache=True, inline="always")
def _map(kind: int, coefs: np.ndarray, x: float, y: float) -> tuple[float, float]:
    """One step of a strange attractor: 1 Clifford, 2 De Jong, 3 Svensson, 4 Hopalong,
    5 Gumowski-Mira, 6 symmetric icon (Field and Golubitsky), 7 Tinkerbell, 8 Ikeda."""
    a, b, c, d = coefs[0], coefs[1], coefs[2], coefs[3]
    if kind == 1:
        return math.sin(a * y) + c * math.cos(a * x), math.sin(b * x) + d * math.cos(b * y)
    if kind == 2:
        return math.sin(a * y) - math.cos(b * x), math.sin(c * x) - math.cos(d * y)
    if kind == 3:
        return d * math.sin(a * x) - math.sin(b * y), c * math.cos(a * x) + math.cos(b * y)
    if kind == 4:
        sign = 1.0 if x > 0 else -1.0 if x < 0 else 0.0
        return y - sign * math.sqrt(abs(b * x - c)), a - x
    if kind == 5:
        nx = y + a * (1.0 - b * y * y) * y + _gumowski(x, c)
        return nx, -x + _gumowski(nx, c)
    if kind == 6:  # symmetric icon: (l + a|z|^2 + b Re(z^n) + i w) z + g conj(z)^(n-1)
        n = int(coefs[5])
        px, py = x, y  # z^(n-1)
        for _ in range(n - 2):
            px, py = px * x - py * y, px * y + py * x
        rn = px * x - py * y  # Re(z^n)
        k = a + b * (x * x + y * y) + c * rn
        w = coefs[4]
        return k * x - w * y + d * px, k * y + w * x - d * py
    if kind == 7:
        return x * x - y * y + a * x + b * y, 2.0 * x * y + c * x + d * y
    t = 0.4 - 6.0 / (1.0 + x * x + y * y)
    ct, st = math.cos(t), math.sin(t)
    return 1.0 + a * (x * ct - y * st), a * (x * st + y * ct)


@njit(cache=True)
def orbit(
    kind: int, coefs: np.ndarray, count: int, start: np.ndarray
) -> tuple[np.ndarray, np.ndarray]:
    """`count` points of a strange attractor (see `_map`) from `start`, after 100 steps."""
    xs = np.empty(count)
    ys = np.empty(count)
    x, y = start[0], start[1]
    for i in range(count + 100):
        x, y = _map(kind, coefs, x, y)
        if i >= 100:
            xs[i - 100] = x
            ys[i - 100] = y
    return xs, ys


@njit(cache=True)
def orbit_density(
    kind: int, coefs: np.ndarray, count: int, frame: np.ndarray, hist: np.ndarray, at: np.ndarray
) -> None:
    """Add `count` points of the attractor to `hist`, the grid over frame (x0, y0, x1, y1),
    going on from the point `at`, where it leaves the orbit: each call draws new points."""
    h, w = hist.shape
    sx = w / (frame[2] - frame[0])
    sy = h / (frame[3] - frame[1])
    x, y = at[0], at[1]
    for _ in range(count):
        x, y = _map(kind, coefs, x, y)
        col = int((x - frame[0]) * sx)
        row = int((y - frame[1]) * sy)
        if 0 <= col < w and 0 <= row < h:
            hist[row, col] += 1.0
    at[0], at[1] = x, y


@njit(cache=True)
def pack_circles(
    xs: np.ndarray,
    ys: np.ndarray,
    rmax: np.ndarray,
    rmin: float,
    gap: float,
    bounds: np.ndarray,
    cell: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Circles at the candidate points, in order, each as large as its room allows up to its
    `rmax` and kept if at least `rmin`; none overlap, `gap` apart, inside bounds."""
    x0, y0, x1, y1 = bounds[0], bounds[1], bounds[2], bounds[3]
    gw = int((x1 - x0) / cell) + 1
    gh = int((y1 - y0) / cell) + 1
    head = np.full(gw * gh, -1, dtype=np.int64)
    cap = 4_000_000
    entry_circle = np.empty(cap, dtype=np.int64)
    entry_next = np.empty(cap, dtype=np.int64)
    entries = 0
    cx = np.empty(len(xs))
    cy = np.empty(len(xs))
    cr = np.empty(len(xs))
    count = 0
    for i in range(len(xs)):
        x, y = xs[i], ys[i]
        r = min(rmax[i], x - x0, x1 - x, y - y0, y1 - y)
        if r < rmin:
            continue
        reach = math.ceil(rmax[i] / cell)
        c = int((x - x0) / cell)
        row = int((y - y0) / cell)
        for rr in range(max(0, row - reach), min(gh, row + reach + 1)):
            for cc in range(max(0, c - reach), min(gw, c + reach + 1)):
                e = head[rr * gw + cc]
                while e >= 0 and r >= rmin:
                    k = entry_circle[e]
                    d = math.sqrt((x - cx[k]) ** 2 + (y - cy[k]) ** 2) - cr[k] - gap
                    if d < r:
                        r = d
                    e = entry_next[e]
        if r < rmin:
            continue
        cx[count], cy[count], cr[count] = x, y, r
        for rr in range(max(0, int((y - r - y0) / cell)), min(gh, int((y + r - y0) / cell) + 1)):
            for cc in range(
                max(0, int((x - r - x0) / cell)), min(gw, int((x + r - x0) / cell) + 1)
            ):
                if entries < cap:
                    entry_circle[entries] = count
                    entry_next[entries] = head[rr * gw + cc]
                    head[rr * gw + cc] = entries
                    entries += 1
        count += 1
    return cx[:count], cy[:count], cr[:count]
