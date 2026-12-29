"""Thread effects of the composition (CMP-2): threads stretched across a silhouette, and one
thread that follows a picture."""

from __future__ import annotations

import math

import numba
import numpy as np
import shapely
from scipy import ndimage

from .effect_kit import Effect, P, frame_of, margin_param, seed_of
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


WIRES = [WEB, THREAD_PICTURE]
QUICK: dict[str, dict[str, ParamValue]] = {"thread_picture": {"threads": 100, "nails": 100}}
