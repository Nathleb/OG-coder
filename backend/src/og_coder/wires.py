"""Wire effects of the composition (CMP-2): threads stretched across a silhouette, one
thread that follows a picture, and surfaces in space drawn as a mesh or a cloud of points,
under one view or three."""

from __future__ import annotations

import math
from collections.abc import Callable

import numba
import numpy as np
import shapely
from scipy import ndimage

from .effect_kit import Effect, P, frame_of, margin_param, project, seed_of
from .generators import ParamValue
from .lineops import contours, shapes
from .model import Line
from .progress import stop_flag
from .shading import field_from, field_params
from .sketch import Sheet, param
from .stipple import stipple_points

TAU = 2 * math.pi

# --- threads across a silhouette ---------------------------------------------------------------

LINKS = ["Éventails", "Au hasard", "D'un bord à l'autre"]


def _chords(count: int, kind: int, total: int, rng: np.random.Generator) -> np.ndarray:
    """Pairs of nails (indices along a closed outline of `count` nails), the best first."""
    if kind == 1:  # fans: a few hubs, each to the nails across from it
        hubs = rng.permutation(count)[: max(2, round(math.sqrt(total) / 2))]
        far = np.arange(2, count - 1)
        pairs = np.array([(h, (h + k) % count) for h in hubs for k in rng.permutation(far)])
        return pairs.reshape(-1, 2)
    if kind == 2:
        return rng.integers(0, count, (total * 12, 2))
    # sweeps: the outline folded on itself about a nail drawn at random
    start = int(rng.integers(count))
    k = np.arange(1, count // 2)
    folds = [
        np.column_stack([(start + turn + k) % count, (start + turn - k) % count])
        for turn in range(0, count, max(count // 14, 1))
    ]
    return np.concatenate(folds)


def _web(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    res = 0.5
    x0, y0, x1, y1 = frame_of(sheet, float(p["margin"]))
    shade = field_from(sheet, p, seed_of(rng))
    xs, ys = np.meshgrid(np.arange(x0, x1, res) + res / 2, np.arange(y0, y1, res) + res / 2)
    gray = ndimage.gaussian_filter(shade(xs, ys), float(p["smooth"]) / res)
    dark = gray < float(p["threshold"]) / 100
    rings = [ln + complex(x0, y0) for ln in contours(dark, res)]
    region = shapes(rings)
    shapely.prepare(region)
    polys = [g for g in shapely.get_parts(region) if isinstance(g, shapely.Polygon)]
    polys = [g for g in polys if g.area > 4 * float(p["nails"]) ** 2]
    whole = sum(g.area for g in polys)
    kind = int(p["links"])
    for poly in polys:
        total = max(4, round(int(p["threads"]) * poly.area / whole))
        outline = shapely.get_coordinates(poly.exterior) @ np.array([1, 1j])
        if bool(p["border"]):
            holes = [shapely.get_coordinates(h) @ np.array([1, 1j]) for h in poly.interiors]
            sheet.lines([outline, *holes])
        count = max(8, int(poly.exterior.length / float(p["nails"])))
        nails = shapely.line_interpolate_point(
            poly.exterior, np.arange(count) / count, normalized=True
        )
        z = shapely.get_coordinates(nails) @ np.array([1, 1j])
        pairs = np.unique(np.sort(_chords(count, kind, total, rng), axis=1), axis=0)
        a, b = z[pairs[:, 0]], z[pairs[:, 1]]
        long = np.abs(a - b) > 2 * float(p["nails"])  # not along the outline itself
        pairs, a, b = pairs[long], a[long], b[long]
        ends = np.stack(
            [np.column_stack([a.real, a.imag]), np.column_stack([b.real, b.imag])], axis=1
        )
        # threads never leave the silhouette; a hair of room for the nails on its edge
        room = shapely.buffer(poly, res / 2)
        shapely.prepare(room)
        held = np.flatnonzero(shapely.covers(room, shapely.linestrings(ends)))
        if len(held) > total:
            held = np.sort(rng.choice(held, total, replace=False))
        sheet.lines(np.array([a[i], b[i]]) for i in held)
    sheet.set_region(lambda q: np.asarray(shapely.contains_xy(region, q.real, q.imag)))


WEB = Effect(
    "web",
    "Toile de fils",
    "Géométrie",
    "Des fils tendus d'un bord à l'autre d'une silhouette, sans jamais en sortir : la zone "
    "sombre de l'image, ou des taches de bruit. Sa surface sert de masque.",
    [
        *field_params(default=1),
        param("threshold", "Seuil", 45.0, 0, 100, 1, "%", "La silhouette est plus sombre."),
        param("smooth", "Adoucir", 1.0, 0, 10, 0.1, "mm"),
        param("links", "Fils", 1, choices=LINKS),
        param("threads", "Nombre de fils", 400, 10, 5000, 10),
        param("nails", "Écart entre deux clous", 3.0, 0.5, 30, 0.5, "mm", "Le long du bord."),
        param("border", "Contour", True),
        margin_param(),
    ],
    _web,
)


# --- one thread that follows a picture -----------------------------------------------------------

LOOMS = ["Cercle", "Ovale", "Rectangle", "Dans l'image"]
INSIDE = 4  # nails all over the picture, not on its edge alone


@numba.njit(cache=True, nogil=True)
def _wind(
    left: np.ndarray,
    x: np.ndarray,
    y: np.ndarray,
    first: int,
    most: int,
    ink: float,
    nearest: float,
    farthest: float,
    jumps: bool,
    stop: np.ndarray,
) -> np.ndarray:
    """The nails one thread goes through, positions in cells: from each, the chord with the
    most darkness left on average, the light it would cross counted against it. `left` is
    the darkness still to draw at each cell, `ink` what one thread adds to those it crosses.
    When no chord helps the thread ends or, with `jumps`, starts again (a -1 in the path)
    from the nail where most is left."""
    n = len(x)
    path = np.full(2 * most + 2, -1, np.int64)
    path[0] = here = first
    size = 1
    used = np.zeros((n, n), np.bool_)
    done = np.zeros(n, np.bool_)
    threads = 0
    while threads < most and not stop[0]:
        best, chosen = 0.0, -1
        for j in range(n):
            dx, dy = x[j] - x[here], y[j] - y[here]
            length = math.hypot(dx, dy)
            if length < nearest or length > farthest or used[here, j]:
                continue
            steps = int(length) + 1
            total = 0.0
            for i in range(steps + 1):
                t = i / steps
                total += left[int(y[here] + t * dy), int(x[here] + t * dx)]
            if total / (steps + 1) > best:
                best, chosen = total / (steps + 1), j
        if chosen < 0:
            done[here] = True
            most_left, start = 0.0, -1
            if jumps:
                for j in range(n):
                    if not done[j] and left[int(y[j]), int(x[j])] > most_left:
                        most_left, start = left[int(y[j]), int(x[j])], j
            if start < 0:
                break
            if path[size - 1] == here and (size == 1 or path[size - 2] == -1):
                size -= 1  # nothing was drawn from it
            else:
                size += 1
            path[size] = here = start
            size += 1
            continue
        dx, dy = x[chosen] - x[here], y[chosen] - y[here]
        steps = int(math.hypot(dx, dy)) + 1
        for i in range(steps + 1):
            t = i / steps
            left[int(y[here] + t * dy), int(x[here] + t * dx)] -= ink
        used[here, chosen] = used[chosen, here] = True
        path[size] = here = chosen
        size += 1
        threads += 1
    return path[:size]


def _loom(kind: int, box: tuple[float, float, float, float]) -> Line:
    """The closed edge the nails stand on."""
    x0, y0, x1, y1 = box
    centre, w, h = complex((x0 + x1) / 2, (y0 + y1) / 2), x1 - x0, y1 - y0
    if kind >= 3:
        return np.array([x0 + 1j * y0, x1 + 1j * y0, x1 + 1j * y1, x0 + 1j * y1, x0 + 1j * y0])
    if kind == 1:
        w = h = min(w, h)
    t = np.linspace(0, TAU, 721)
    return np.asarray(centre + w / 2 * np.cos(t) + 1j * h / 2 * np.sin(t))


def _thread_picture(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    box = frame_of(sheet, float(p["margin"]))
    if sheet.has_image and int(p["field"]) == 1 and sheet._image_rect is not None:
        # around the picture, not the blank paper beside it
        rect = sheet._image_rect
        inner = (
            max(box[0], rect[0]),
            max(box[1], rect[1]),
            min(box[2], rect[2]),
            min(box[3], rect[3]),
        )
        if inner[2] - inner[0] > 5 and inner[3] - inner[1] > 5:
            box = inner
    edge = _loom(int(p["loom"]), box)
    x0, y0 = edge.real.min(), edge.imag.min()
    w, h = edge.real.max() - x0, edge.imag.max() - y0
    res = float(p["detail"])
    xs, ys = np.meshgrid(
        x0 + (np.arange(int(w / res) + 2) + 0.5) * res,
        y0 + (np.arange(int(h / res) + 2) + 0.5) * res,
    )
    # the mean of each cell, read at 3 x 3 points
    shade = field_from(sheet, p, seed_of(rng))
    at = (-res / 3, 0.0, res / 3)
    gray = np.mean([shade(xs + a, ys + b) for a in at for b in at], axis=0)
    sharp = float(p["edges"])
    if sharp > 0:  # what differs from its surroundings stands out: features, not flat greys
        gray = gray + sharp * (gray - ndimage.gaussian_filter(gray, max(6 / res, 1)))
    low, high = np.percentile(gray, (2, 98))
    dark = np.clip((high - gray) / max(high - low, 1e-6), 0, 1)
    # threads laid at random overlap: a share d of ink on the paper takes -ln(1 - d) of thread
    dark = -np.log(1 - 0.95 * dark) * float(p["strength"])
    n = int(p["nails"])
    inside = int(p["loom"]) == INSIDE
    if inside:
        # closer together in the dark, and some everywhere, so that a thread finds its way
        spread = np.clip(dark / max(float(dark.max()), 1e-6), 0.02, 1)
        gray_of = (1 - spread).astype(np.float32)
        within = np.ones_like(gray_of, dtype=bool)
        within[-1, :] = within[:, -1] = False  # the last cells reach past the edge
        z = stipple_points(gray_of, within, n, 12, 100.0, 1.0, seed_of(rng))
        gx, gy = np.clip(z.real, 0, w / res), np.clip(z.imag, 0, h / res)
        reach = float(p["reach"]) / res
        nearest = 2.0
    else:
        along = shapely.LineString(np.column_stack([edge.real, edge.imag]))
        at_edge = shapely.line_interpolate_point(along, np.arange(n) / n, normalized=True)
        xy = shapely.get_coordinates(at_edge)
        gx, gy = (xy[:, 0] - x0) / res, (xy[:, 1] - y0) / res
        reach = math.inf
        nearest = 0.15 * min(w, h) / res
    path = np.empty(0, dtype=np.int64)
    if len(gx):
        with stop_flag() as stop:
            path = _wind(
                dark,
                gx,
                gy,
                int(rng.integers(len(gx))),
                int(p["threads"]),
                min(float(p["pen"]) / res, 1.0),
                nearest,
                reach,
                inside,
                stop,
            )
    if bool(p["border"]):
        sheet.line(edge)
    nails = x0 + gx * res + 1j * (y0 + gy * res)
    for part in np.split(path, np.flatnonzero(path < 0)):
        sheet.line(nails[part[part >= 0]])
    outline = shapely.Polygon(np.column_stack([edge.real, edge.imag]))
    shapely.prepare(outline)
    sheet.set_region(lambda q: np.asarray(shapely.contains_xy(outline, q.real, q.imag)))


THREAD_PICTURE = Effect(
    "thread_picture",
    "Fils tendus sur image",
    "Géométrie",
    "Un seul fil tendu de clou en clou, toujours à travers le plus sombre qui reste à tracer : "
    "l'image apparaît là où les fils se croisent, en un trait, sans lever le stylo.",
    [
        *field_params(default=1),
        param(
            "edges",
            "Accentuer les contrastes",
            1.0,
            0,
            5,
            0.1,
            help="Fait ressortir ce qui tranche sur ses alentours : yeux, contours.",
        ),
        param("strength", "Noirceur", 1.0, 0.1, 2, 0.05, help="Plus haut : plus de fils."),
        param("loom", "Clous", 4, choices=LOOMS),
        param("nails", "Nombre de clous", 1500, 20, 2500, 10, help="Sur un bord : 240 suffisent."),
        param(
            "threads",
            "Fils au plus",
            3000,
            50,
            10000,
            50,
            help="Le fil s'arrête avant si un de plus n'améliore plus l'image.",
        ),
        param(
            "reach",
            "Longueur des fils",
            40.0,
            3,
            400,
            1,
            "mm",
            "Au plus, pour des clous dans l'image : courts, ils suivent mieux ses détails.",
        ),
        param("detail", "Finesse", 1.0, 0.4, 5, 0.1, "mm", "Taille des détails suivis."),
        param(
            "pen",
            "Largeur du stylo",
            0.4,
            0.05,
            3,
            0.05,
            "mm",
            "Ce qu'un fil assombrit : la pointe de votre stylo.",
        ),
        param("border", "Bord", True),
        margin_param(),
    ],
    _thread_picture,
)


# --- surfaces ----------------------------------------------------------------------------------

Surface = Callable[[np.ndarray, np.ndarray, float], tuple[np.ndarray, ...]]


def _pendant(u: np.ndarray, v: np.ndarray, lobes: float) -> tuple[np.ndarray, ...]:
    """A ring that spreads into arms: a collar about the hole, a flat foot, rising arms."""
    a = TAU * u
    # the outline: arms with a flat end, deep and round between them
    wave = 0.5 + 0.5 * np.cos(round(lobes) * a)
    wave = wave * wave * (3 - 2 * wave)
    reach = 1.3 + 1.05 * wave
    r = 1 + (reach - 1) * v
    height = 0.42 * np.exp(-((v / 0.16) ** 2)) + 0.5 * wave * np.clip(v - 0.3, 0, None) ** 1.5
    return r * np.cos(a), r * np.sin(a), height


def _torus(u: np.ndarray, v: np.ndarray, lobes: float) -> tuple[np.ndarray, ...]:
    r = 1 + 0.42 * np.cos(TAU * v)
    return r * np.cos(TAU * u), r * np.sin(TAU * u), 0.42 * np.sin(TAU * v)


def _sphere(u: np.ndarray, v: np.ndarray, lobes: float) -> tuple[np.ndarray, ...]:
    lat = math.pi * (v - 0.5)
    r = np.cos(lat)
    return r * np.cos(TAU * u), r * np.sin(TAU * u), np.sin(lat)


def _vase(u: np.ndarray, v: np.ndarray, lobes: float) -> tuple[np.ndarray, ...]:
    r = 0.55 + 0.28 * np.sin(TAU * v * 0.95 + 0.3) + 0.12 * v
    r = r * (1 + 0.1 * np.cos(round(lobes) * (TAU * u + 1.2 * v)))
    return r * np.cos(TAU * u), r * np.sin(TAU * u), 2.2 * v - 1.1


def _mobius(u: np.ndarray, v: np.ndarray, lobes: float) -> tuple[np.ndarray, ...]:
    w = (v - 0.5) * 0.9
    r = 1 + w * np.cos(math.pi * u)
    return r * np.cos(TAU * u), r * np.sin(TAU * u), w * np.sin(math.pi * u)


def _shell(u: np.ndarray, v: np.ndarray, lobes: float) -> tuple[np.ndarray, ...]:
    """A horn that winds up as it grows: a sea shell."""
    turns = 3.0
    size = np.exp(-1.9 * (1 - u))
    a = TAU * turns * u
    r = size * (1 + 0.62 * np.cos(TAU * v))
    return r * np.cos(a), r * np.sin(a), -2.1 * size + 0.62 * size * np.sin(TAU * v)


SURFACES: list[tuple[str, Surface]] = [
    ("Pendentif", _pendant),
    ("Tore", _torus),
    ("Sphère", _sphere),
    ("Vase", _vase),
    ("Ruban de Möbius", _mobius),
    ("Coquillage", _shell),
]
RENDERS = ["Maillage", "Nuage de points"]
VIEWS = ["Une vue", "Trois vues"]
DEPTH_CELLS = 700  # along the larger side of the picture that says what hides what


@numba.njit(cache=True, nogil=True)
def _depth(x: np.ndarray, y: np.ndarray, d: np.ndarray, rows: int, cols: int) -> np.ndarray:
    """The nearest depth at each cell of a grid of triangles (two per face of the mesh)."""
    out = np.full((rows, cols), -np.inf)
    h, w = x.shape
    for i in range(h - 1):
        for j in range(w - 1):
            for half in range(2):
                i2, j2 = (i, j + 1) if half == 0 else (i + 1, j)
                ax, ay, ad = x[i, j], y[i, j], d[i, j]
                bx, by, bd = x[i2, j2], y[i2, j2], d[i2, j2]
                cx, cy, cd = x[i + 1, j + 1], y[i + 1, j + 1], d[i + 1, j + 1]
                area = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay)
                if abs(area) < 1e-12:
                    continue
                for r in range(
                    max(math.ceil(min(ay, by, cy)), 0),
                    min(int(max(ay, by, cy)), rows - 1) + 1,
                ):
                    for c in range(
                        max(math.ceil(min(ax, bx, cx)), 0),
                        min(int(max(ax, bx, cx)), cols - 1) + 1,
                    ):
                        s = ((c - ax) * (cy - ay) - (cx - ax) * (r - ay)) / area
                        t = ((bx - ax) * (r - ay) - (c - ax) * (by - ay)) / area
                        if s >= -1e-9 and t >= -1e-9 and s + t <= 1 + 1e-9:
                            z = ad + s * (bd - ad) + t * (cd - ad)
                            if z > out[r, c]:
                                out[r, c] = z
    return out


def _toward(xyz: np.ndarray, yaw: float, pitch: float) -> np.ndarray:
    """How near the eye each point is, for the view of `project`."""
    a, b = math.radians(yaw), math.radians(pitch)
    y = xyz[:, 0] * math.sin(a) + xyz[:, 1] * math.cos(a)
    return np.asarray(xyz[:, 2] * math.sin(b) - y * math.cos(b))


class _View:
    """A surface seen under one angle: what of it is hidden by the rest."""

    def __init__(self, surface: Surface, lobes: float, yaw: float, pitch: float) -> None:
        self.surface, self.lobes, self.yaw, self.pitch = surface, lobes, yaw, pitch
        u, v = np.meshgrid(np.linspace(0, 1, 481), np.linspace(0, 1, 161))
        z, d = self.at(u, v)
        self.low = complex(z.real.min(), z.imag.min())
        self.span = complex(z.real.max(), z.imag.max()) - self.low
        self.scale = (DEPTH_CELLS - 1) / max(self.span.real, self.span.imag, 1e-9)
        g = (z - self.low) * self.scale
        rows, cols = int(self.span.imag * self.scale) + 2, int(self.span.real * self.scale) + 2
        near = _depth(g.real.copy(), g.imag.copy(), d, rows, cols)
        # the farthest of the neighbours: on a slope, a line is not hidden by its own surface
        self.near = ndimage.minimum_filter(near, 3)
        self.slack = 0.012 * float(d.max() - d.min() + abs(self.span))

    def at(self, u: np.ndarray, v: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """The points of the surface on the page, and how near the eye they are."""
        xyz = np.column_stack([np.ravel(c) for c in self.surface(u, v, self.lobes)])
        z = project(xyz, self.yaw, self.pitch)
        return z.reshape(u.shape), _toward(xyz, self.yaw, self.pitch).reshape(u.shape)

    def seen(self, z: np.ndarray, d: np.ndarray) -> np.ndarray:
        g = (z - self.low) * self.scale
        row = np.clip(np.rint(g.imag).astype(np.int64), 0, self.near.shape[0] - 1)
        col = np.clip(np.rint(g.real).astype(np.int64), 0, self.near.shape[1] - 1)
        return np.asarray(d >= self.near[row, col] - self.slack)

    def mesh(self, across: int, along: int, hidden: bool) -> list[Line]:
        fine = np.linspace(0, 1, 721)
        out: list[Line] = []
        curves = [(np.full_like(fine, k / across), fine) for k in range(across + 1)]
        curves += [(fine, np.full_like(fine, k / along)) for k in range(along + 1)]
        for u, v in curves:
            z, d = self.at(u, v)
            if np.abs(np.diff(z)).sum() < 1e-6:
                continue  # a pole
            if not hidden:
                out.append(z)
                continue
            edges = np.flatnonzero(np.diff(self.seen(z, d).astype(np.int8), prepend=0, append=0))
            out += [z[a:b] for a, b in zip(edges[::2], edges[1::2], strict=True) if b - a > 2]
        return out

    def points(self, count: int, hidden: bool, rng: np.random.Generator) -> np.ndarray:
        """Points spread evenly over the surface itself: seen edge on, they gather, and the
        outline shows without a line."""
        u, v = rng.random((2, count * 12))
        e = 1e-4
        here = np.stack(self.surface(u, v, self.lobes))
        du = np.stack(self.surface(u + e, v, self.lobes)) - here
        dv = np.stack(self.surface(u, v + e, self.lobes)) - here
        area = np.linalg.norm(np.cross(du, dv, axis=0), axis=0)
        kept = rng.random(len(u)) * np.percentile(area, 99) < area
        z, d = self.at(u[kept], v[kept])
        return (z[self.seen(z, d)] if hidden else z)[:count]


def _axes(sheet: Sheet, at: complex, size: float, yaw: float, pitch: float) -> None:
    """The three axes as this view shows them, a named disc at the end of each."""
    ends = project(np.eye(3), yaw, pitch) * size
    r = size * 0.24
    for name, end in zip("XYZ", ends, strict=True):
        if abs(end) > r:  # an axis along the sight is a disc alone, at the middle
            start = end / abs(end) * (r if min(abs(ends)) <= r else 0)
            sheet.line(np.array([at + start, at + end - end / abs(end) * r]))
        else:
            end = 0j
        sheet.circle((at + end).real, (at + end).imag, r)
        sheet.text(name, (at + end).real, (at + end).imag, size=r * 1.1, align="center")


def _solid(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = frame_of(sheet, float(p["margin"]))
    w, h = x1 - x0, y1 - y0
    surface = SURFACES[int(p["kind"]) - 1][1]
    angles = [(float(p["yaw"]), float(p["pitch"]))]
    if int(p["views"]) == 2:
        angles += [(0.0, 0.0), (0.0, 90.0)]  # from the front, from above
    n = len(angles)
    wide = w >= h
    views = [_View(surface, float(p["lobes"]), *a) for a in angles]
    axes = min(w, h) * 0.07 if bool(p["axes"]) else 0.0
    # each view its share of the frame, its axes under it or at its right; one scale for all
    cell = (w / n, h - 3.2 * axes) if wide else (w - 3.2 * axes, h / n)
    air = 0.9 if n > 1 else 0.999  # a finer curve than the grid measured may bulge
    k = min(
        min(cell[0] * air / max(v.span.real, 1e-9), cell[1] * air / max(v.span.imag, 1e-9))
        for v in views
    )
    for i, view in enumerate(views):
        corner = complex(x0 + i * cell[0], y0) if wide else complex(x0, y0 + i * cell[1])
        centre = corner + complex(*cell) / 2
        shift = centre - k * (view.low + view.span / 2)
        if int(p["render"]) == 1:
            lines = view.mesh(int(p["across"]), int(p["along"]), bool(p["hidden"]))
            sheet.lines(ln * k + shift for ln in lines)
        else:
            dot = float(p["dot"]) / 2 * np.exp(1j * np.linspace(0, TAU, 9))
            r = float(p["dot"]) / 2
            z = view.points(int(p["points"]) // n, bool(p["hidden"]), rng) * k + shift
            on = (z.real >= x0 + r) & (z.real <= x1 - r) & (z.imag >= y0 + r) & (z.imag <= y1 - r)
            sheet.lines(q + dot for q in z[on])
        if axes:
            at = (
                complex(centre.real, y1 - 1.5 * axes)
                if wide
                else complex(x1 - 1.5 * axes, centre.imag)
            )
            _axes(sheet, at, axes * 1.15, *angles[i])


SOLID = Effect(
    "solid",
    "Surface 3D",
    "Géométrie",
    "Une surface dans l'espace en maillage ou en nuage de points, sous l'angle choisi ou en "
    "trois vues, de biais, de face et de dessus, avec leurs axes.",
    [
        param("kind", "Surface", 1, choices=[name for name, _ in SURFACES]),
        param("render", "Rendu", 1, choices=RENDERS),
        param("views", "Vues", 1, choices=VIEWS),
        param("yaw", "Rotation", 30.0, -180, 180, 1, "°"),
        param("pitch", "Inclinaison", 40.0, -90, 90, 1, "°", "0 : de face, 90 : de dessus."),
        param("lobes", "Lobes", 4, 1, 12, 1, help="Pendentif, vase."),
        param("across", "Lignes en travers", 96, 4, 300, 1, help="Maillage."),
        param("along", "Lignes en long", 20, 2, 150, 1, help="Maillage."),
        param("points", "Points", 3000, 100, 20000, 100, help="Nuage : au plus, vues comprises."),
        param("dot", "Taille des points", 0.6, 0.2, 5, 0.1, "mm", "Nuage."),
        param("hidden", "Cacher l'arrière", True),
        param("axes", "Axes", False),
        margin_param(),
    ],
    _solid,
)

WIRES = [WEB, THREAD_PICTURE, SOLID]
QUICK: dict[str, dict[str, ParamValue]] = {
    "solid": {"across": 8, "along": 4},
    "thread_picture": {"threads": 100},
}
