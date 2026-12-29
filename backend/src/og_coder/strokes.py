"""What modifiers make of whole strokes (CMP-3): echoes of the shapes, strokes that pass over
and under each other, strokes wound into coils, faded out, or shared out between pens."""

from __future__ import annotations

from collections import deque

import numpy as np
import shapely

from .lineops import Points, flatten, is_closed, offset, shapes, unflatten
from .model import Line
from .sketch import SketchError

TAU = 2 * np.pi


def _along(pts: Points) -> tuple[np.ndarray, np.ndarray]:
    """How far each point is along its line, mm, and the length of its line."""
    new = np.r_[True, pts.line[1:] != pts.line[:-1]]
    seg = np.abs(np.diff(pts.z, prepend=pts.z[:1]))
    seg[new] = 0
    s = np.cumsum(seg)
    count = np.bincount(pts.line)
    s -= np.repeat(s[new], count)
    ends = np.cumsum(count) - 1
    return s, np.repeat(s[ends], count)


# --- echoes ----------------------------------------------------------------------------------

ECHOES = ["Vers l'extérieur", "Vers l'intérieur", "Les deux"]


def echoes(
    lines: list[Line], way: int, count: int, spacing: float, grow: float, rounded: bool
) -> list[Line]:
    """The outline of the drawing again and again, further out or further in. Its closed
    shapes are full; an open line has echoes on the outside only."""
    region = shapes(lines)
    opened = [
        shapely.LineString(np.column_stack([ln.real, ln.imag]))
        for ln in lines
        if len(ln) >= 2 and not is_closed(ln)
    ]
    join = "round" if rounded else "mitre"
    out: list[Line] = []

    def outline(geom: shapely.Geometry) -> None:
        for part in shapely.get_parts(shapely.simplify(geom, 0.02)):
            if isinstance(part, shapely.Polygon) and not part.is_empty:
                for ring in (part.exterior, *part.interiors):
                    out.append(shapely.get_coordinates(ring) @ np.array([1, 1j]))

    for sign in [1] if way == 1 else [-1] if way == 2 else [1, -1]:
        now, gap = region, spacing
        for k in range(count):
            # each from the one before: once merged, a dense drawing is one simple shape
            grown = shapely.buffer(now, sign * gap, quad_segs=12, join_style=join)
            if sign > 0 and k == 0 and opened:
                thin = shapely.simplify(np.array(opened), 0.03)
                around = shapely.buffer(thin, gap, quad_segs=12, join_style=join)
                grown = shapely.union(grown, shapely.union_all(around))
            if grown.is_empty:
                break
            outline(grown)
            now, gap = grown, gap * grow
    return out


# --- over and under --------------------------------------------------------------------------

MAX_CROSSINGS = 150_000


def _crossings(lines: list[Line]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Where the lines cross each other or themselves: the line of each of the two strands
    (2, N), how far along it (2, N), and the angle between them (N)."""
    a = np.concatenate([ln[:-1] for ln in lines])
    b = np.concatenate([ln[1:] for ln in lines])
    sizes = np.array([len(ln) - 1 for ln in lines])
    lid = np.repeat(np.arange(len(lines)), sizes)
    first = np.repeat(np.cumsum(sizes) - sizes, sizes)
    length = np.abs(b - a)
    start = np.cumsum(length) - length
    start -= start[first]
    ends = np.stack([np.column_stack([a.real, a.imag]), np.column_stack([b.real, b.imag])], axis=1)
    segs = shapely.linestrings(ends)
    i, j = shapely.STRtree(segs).query(segs, predicate="intersects")
    once = i < j
    i, j = i[once], j[once]
    d1, d2 = b[i] - a[i], b[j] - a[j]
    det = (np.conj(d1) * d2).imag
    sin = det / np.maximum(length[i] * length[j], 1e-12)
    ok = np.abs(sin) > 0.05  # nearly along each other: neither passes over the other
    i, j, d1, d2, det, sin = i[ok], j[ok], d1[ok], d2[ok], det[ok], sin[ok]
    gap = a[j] - a[i]
    t, u = (np.conj(gap) * d2).imag / det, (np.conj(gap) * d1).imag / det
    # a crossing at a vertex belongs to one of its two segments; the ends of a line that
    # only touch another are no crossing
    ok = (t >= 0) & (t < 1) & (u >= 0) & (u < 1)
    s1, s2 = start[i] + t * length[i], start[j] + u * length[j]
    whole = np.array([np.abs(np.diff(ln)).sum() for ln in lines])
    closed = np.array([is_closed(ln) for ln in lines])
    for seg, s in ((i, s1), (j, s2)):
        k = lid[seg]
        ok &= closed[k] | ((s > 1e-3) & (s < whole[k] - 1e-3))
    same = lid[i] == lid[j]
    apart = np.abs(s1 - s2)
    around = np.where(closed[lid[i]], np.minimum(apart, whole[lid[i]] - apart), apart)
    ok &= ~same | (around > 1e-3)  # two segments that follow each other
    return np.stack([lid[i], lid[j]])[:, ok], np.stack([s1, s2])[:, ok], np.abs(sin[ok])


def _over(strand: np.ndarray, at: np.ndarray, flip: bool) -> np.ndarray:
    """Whether the first strand of each crossing is the one on top, so that each line goes
    over, then under, then over. Followed from crossing to crossing; where a drawing of open
    lines cannot have it everywhere, the first answer stays."""
    n = strand.shape[1]
    visit = np.concatenate([np.arange(n), np.arange(n)])
    side = np.repeat([0, 1], n)
    order = np.lexsort((at.ravel(), strand.ravel()))
    line = strand.ravel()[order]
    near: list[list[tuple[int, bool]]] = [[] for _ in range(n)]
    for k in np.flatnonzero(line[1:] == line[:-1]).tolist():
        c, d = int(visit[order[k]]), int(visit[order[k + 1]])
        # the line is on top at one and below at the other
        turned = bool(side[order[k]] == side[order[k + 1]])
        near[c].append((d, turned))
        near[d].append((c, turned))
    first = np.zeros(n, dtype=bool)
    seen = np.zeros(n, dtype=bool)
    for root in range(n):
        if seen[root]:
            continue
        seen[root], first[root] = True, not flip
        queue = deque([root])
        while queue:
            c = queue.popleft()
            for d, turned in near[c]:
                if not seen[d]:
                    seen[d], first[d] = True, bool(first[c]) ^ turned
                    queue.append(d)
    return first


def interlace(lines: list[Line], gap: float, width: float, flip: bool) -> list[Line]:
    """Each line cut where it passes under another; with a `width`, a ribbon of two edges."""
    kept = [ln for ln in lines if len(ln) >= 2 and np.abs(np.diff(ln)).sum() > 1e-6]
    if not kept:
        return []
    strand, at, sin = _crossings(kept)
    n = len(sin)
    if n > MAX_CROSSINGS:
        raise SketchError(f"Entrelacs : {n} croisements, le dessin est trop dense")
    first = _over(strand, at, flip) if n else np.zeros(0, dtype=bool)
    under = np.where(first, 1, 0)
    pick = np.arange(n)
    # wide enough for the other strand and, for a ribbon, for its own two edges
    half = (width / 2 + gap + width / 2 * np.sqrt(1 - np.minimum(sin, 1) ** 2)) / sin
    half = np.minimum(half, 4 * (width / 2 + gap))
    cut_line, cut_at = strand[under, pick], at[under, pick]
    order = np.lexsort((cut_at, cut_line))
    cut_line, cut_at, half = cut_line[order], cut_at[order], half[order]
    bounds = np.searchsorted(cut_line, np.arange(len(kept) + 1))
    out: list[Line] = []
    for k, ln in enumerate(kept):
        mine = slice(bounds[k], bounds[k + 1])
        out += _without(ln, cut_at[mine] - half[mine], cut_at[mine] + half[mine])
    if width <= 0:
        return out
    fine = [_spaced(ln, 0.5) for ln in out]
    return [offset(ln, side * width / 2) for ln in fine for side in (1, -1)]


def _spaced(ln: Line, step: float) -> Line:
    s = np.r_[0, np.cumsum(np.abs(np.diff(ln)))]
    return _part(ln, s, np.linspace(0, s[-1], max(2, int(s[-1] / step) + 1)))


def _part(ln: Line, s: np.ndarray, at: np.ndarray) -> Line:
    return np.asarray(np.interp(at, s, ln.real) + 1j * np.interp(at, s, ln.imag))


def _without(ln: Line, low: np.ndarray, high: np.ndarray) -> list[Line]:
    """A line less these stretches of it, each from low to high mm along it, in order."""
    if not len(low):
        return [ln]
    s = np.r_[0, np.cumsum(np.abs(np.diff(ln)))]
    whole = s[-1]
    loop = is_closed(ln)
    if loop:  # a stretch over the start of a loop goes on at its other end
        before, after = low[low < 0] + whole, high[high > whole] - whole
        low = np.concatenate([low, before, np.zeros(len(after))])
        high = np.concatenate([high, np.full(len(before), whole), after])
        order = np.argsort(low)
        low, high = low[order], high[order]
    reach = np.maximum.accumulate(high)
    starts, ends = np.r_[0.0, reach], np.r_[low, whole]
    parts = []
    for a, b in zip(starts.tolist(), ends.tolist(), strict=True):
        if b - a > 0.05:
            inner = s[(s > a + 1e-9) & (s < b - 1e-9)]
            parts.append((a, b, _part(ln, s, np.r_[a, inner, b])))
    if loop and len(parts) > 1 and parts[0][0] == 0 and parts[-1][1] == whole:
        head, tail = parts.pop(0), parts.pop()
        parts.append((tail[0], head[1], np.concatenate([tail[2], head[2][1:]])))
    return [p[2] for p in parts]


# --- coils -----------------------------------------------------------------------------------

COILS = ["Boucles", "Vague", "Zigzag", "Créneaux"]


def coils(lines: list[Line], style: int, size: float, period: float, thin: bool) -> list[Line]:
    """Each line replaced by loops, a wave, a zigzag or battlements that follow it. A line
    holds a whole number of them, so that a closed one meets itself."""
    pts = flatten(lines, float(np.clip(period / 16, 0.08, 0.5)))
    if pts is None:
        return []
    s, whole = _along(pts)
    turns = np.maximum(np.round(whole / period), 1)
    t = np.where(whole > 0, s / np.maximum(whole, 1e-9), 0) * turns
    new = np.r_[True, pts.line[1:] != pts.line[:-1]]
    last = np.r_[new[1:], True]
    ahead = np.diff(pts.z, append=pts.z[-1:])
    ahead[last] = 0
    ahead[last] = np.roll(ahead, 1)[last]
    heading = ahead / np.maximum(np.abs(ahead), 1e-12)
    reach = np.full(len(t), size / 2)
    if thin:
        reach = reach * np.sin(np.pi * np.where(turns > 0, t / turns, 0)) ** 0.7
    turn = TAU * t
    if style == 1:
        move = reach * (np.sin(turn) + 1j * (1 - np.cos(turn)) - 1j)
        if not thin:  # from the line itself, not from the side of a loop
            move = move + 1j * reach
    elif style == 2:
        move = 1j * reach * np.sin(turn)
    elif style == 3:
        move = 1j * reach * (2 / np.pi) * np.arcsin(np.sin(turn))
    else:
        move = 1j * reach * np.clip(np.sin(turn) * 12, -1, 1)
    pts.z = pts.z + heading * move
    return unflatten(pts)


# --- where on the drawing --------------------------------------------------------------------


def _slope(z: np.ndarray, angle: float) -> np.ndarray:
    """How far each point is across the drawing in a direction (0 right, 90 up), 0 to 1."""
    d = (z * np.exp(1j * np.radians(angle))).real
    low, high = float(d.min()), float(d.max())
    return np.asarray((d - low) / max(high - low, 1e-9))


def _distance(z: np.ndarray, centre: complex) -> np.ndarray:
    """How far each point is from the centre, 1 for the farthest."""
    r = np.abs(z - centre)
    return np.asarray(r / max(float(r.max()), 1e-9))


# --- fading out ------------------------------------------------------------------------------

FADES = ["Vers un côté", "Loin du centre", "Près du centre"]


def faded(
    lines: list[Line],
    way: int,
    angle: float,
    centre: complex,
    begin: float,
    end: float,
    piece: float,
    rng: np.random.Generator,
) -> list[Line]:
    """Pieces of the lines taken off at random, more and more from `begin` to `end` (0 to 1
    across the drawing), where nothing is left."""
    pts = flatten(lines, 0.3)
    if pts is None:
        return []
    if way == 1:
        far = _slope(pts.z, angle)
    else:
        far = _distance(pts.z, centre)
        far = 1 - far if way == 3 else far
    gone = np.clip((far - begin) / max(end - begin, 1e-6), 0, 1)
    s, _ = _along(pts)
    shift = rng.random(int(pts.line[-1]) + 1) * piece
    number = np.floor((s + shift[pts.line]) / piece).astype(np.int64)
    new = np.r_[True, (np.diff(pts.line) != 0) | (np.diff(number) != 0)]
    which = np.cumsum(new) - 1
    chance = rng.random(int(which[-1]) + 1)
    # a stretch that is kept whole stays one stroke
    return unflatten(pts, chance[which] >= gone, thin=True)


# --- shared out between pens -------------------------------------------------------------------

SHARES = [
    "Dans une direction",
    "Depuis le centre",
    "Autour du centre",
    "À tour de rôle",
    "Selon la longueur",
    "Au hasard",
]


def pen_list(text: str) -> list[int]:
    """The output layers of the pens, as the interface writes them: « 1,2,5 »."""
    found = [int(w) for w in text.replace(" ", "").split(",") if w.isdigit()]
    return [k for k in dict.fromkeys(found) if 1 <= k <= 24] or [1]


def shared(
    lines: list[Line],
    pens: list[int],
    way: int,
    angle: float,
    centre: complex,
    blend: float,
    cut: bool,
    rng: np.random.Generator,
) -> dict[int, list[Line]]:
    """The lines given to pens by where they are, what they are, or by chance."""
    kept = [np.asarray(ln) for ln in lines if len(ln) >= 2]
    n = len(pens)
    out: dict[int, list[Line]] = {k: [] for k in pens}
    if not kept:
        return out

    def measure(z: np.ndarray) -> np.ndarray:
        if way == 1:
            return _slope(z, angle)
        if way == 2:
            return _distance(z, centre)
        return np.asarray(np.mod(-np.angle(z - centre) - np.radians(angle), TAU) / TAU)

    nudge = blend * (rng.random(len(kept)) - 0.5)
    if way <= 3 and cut:
        pts = flatten(kept, 0.3)
        assert pts is not None
        rank = np.clip((measure(pts.z) + nudge[pts.line]) * n, 0, n - 1e-6).astype(np.int64)
        follows = np.r_[False, pts.line[1:] == pts.line[:-1]]
        for i, pen in enumerate(pens):
            mine = rank == i
            # up to the first point of the next pen, so that the two strokes meet
            out[pen] += unflatten(pts, mine | (np.r_[False, mine[:-1]] & follows), thin=True)
        return out
    if way <= 3:
        place = measure(np.array([ln.mean() for ln in kept])) + nudge
    elif way == 4:
        place = (np.arange(len(kept)) % n + 0.5) / n
    elif way == 5:
        length = np.array([np.abs(np.diff(ln)).sum() for ln in kept])
        place = (np.argsort(np.argsort(length, kind="stable")) + 0.5) / len(kept) + nudge
    else:
        place = rng.random(len(kept))
    for ln, i in zip(kept, np.clip(place * n, 0, n - 1e-6).astype(int).tolist(), strict=True):
        out[pens[i]].append(ln)
    return out
