"""Built-in effects of the composition (CMP-2): drawings with declared settings, stacked
in couches with the user's sketches.

An effect is drawn like a sketch, `draw(sheet, p, rng)` in mm on the sheet, and may say
what it covers with `sheet.set_region`, for the masks of the couches above it. Sketches
call them too: `sheet.effect("packing", r_max=12)`.
"""

from __future__ import annotations

import math
from collections.abc import Callable

import numpy as np

from .chaos import CHAOS
from .chaos import QUICK as CHAOS_QUICK
from .curves import CURVES
from .curves import QUICK as CURVES_QUICK
from .effect_kit import Effect, EffectSpec, P
from .generators import ParamSpec, ParamValue
from .glyphs import FONT_LABELS, font_name, glyph, text_line, wrap
from .grids import GRIDS, draw_grid
from .lineops import Raster, clip, contours, grid_region, hatch
from .model import Line
from .motif import MOTIF
from .nature import NATURE
from .nature import QUICK as NATURE_QUICK
from .progress import stop_flag
from .shading import field_from, field_params, sampled
from .simulations import gray_scott, grow, orbit, orbit_density, pack_circles
from .sketch import STYLES, Sheet, param, shader_style
from .slices import CUTS, draw_slices
from .surfaces import QUICK as SOLID_QUICK
from .surfaces import SOLID
from .techniques import GENERATORS
from .textiles import TEXTILES
from .traces import Trace, style_technique
from .wires import QUICK as WIRES_QUICK
from .wires import WIRES


def _margin(default: float = 10.0) -> ParamSpec:
    return param("margin", "Marge", default, 0, 80, 1, "mm")


def _centre() -> list[ParamSpec]:
    return [
        param("cx", "Centre x", 50.0, -50, 150, 1, "%", "Position du centre, en % de la largeur."),
        param("cy", "Centre y", 50.0, -50, 150, 1, "%", "En % de la hauteur."),
    ]


def _frame(sheet: Sheet, m: float) -> tuple[float, float, float, float]:
    m = min(m, sheet.width / 2 - 1, sheet.height / 2 - 1)
    return m, m, sheet.width - m, sheet.height - m


def _in_frame(frame: tuple[float, float, float, float]) -> Callable[[np.ndarray], np.ndarray]:
    x0, y0, x1, y1 = frame
    return lambda z: (z.real >= x0) & (z.real <= x1) & (z.imag >= y0) & (z.imag <= y1)


def _seed(rng: np.random.Generator) -> int:
    return int(rng.integers(1 << 30))


def _style_params(default: int, with_outline: bool = False) -> list[ParamSpec]:
    choices = (["Contour net"] if with_outline else []) + STYLES
    return [
        param("style", "Rendu", default, choices=choices, help="Ce qui trace le gris calculé."),
        param("density", "Densité", 1.0, 0.3, 3, 0.05, help="Plus haut : plus de traits."),
    ]


def _render(
    sheet: Sheet, gray: np.ndarray, step: float, origin: tuple[float, float], p: P, outline: bool
) -> None:
    """Draw a computed grey grid with the style the user chose; style 1 is a sharp outline
    at mid-grey when `outline` is offered."""
    style = int(p["style"])
    if outline:
        if style == 1:
            for ln in contours(1.0 - gray, step, 0.5):
                sheet.line(ln + complex(*origin))
            return
        style -= 1
    technique, settings = shader_style(style, float(p["density"]))
    sheet.render_gray(gray, technique, step, origin, **settings)


# --- shapes and patterns ---------------------------------------------------------------------

SHAPES = ["Cercle", "Polygone", "Étoile", "Cœur", "Rectangle", "Goutte"]


def _shape_points(p: P, sheet: Sheet) -> np.ndarray:
    kind, size, sides = int(p["kind"]), float(p["size"]) / 2, int(p["sides"])
    inner = float(p["inner"]) / 100
    t = np.linspace(0, 2 * np.pi, 721)
    if kind == 1:
        z = np.exp(1j * t)
    elif kind == 2:
        z = np.exp(1j * (np.linspace(0, 2 * np.pi, sides + 1) - np.pi / 2))
    elif kind == 3:
        k = np.arange(2 * sides + 1)
        z = np.where(k % 2 == 0, 1.0, inner) * np.exp(1j * (np.pi * k / sides - np.pi / 2))
    elif kind == 4:
        z = (
            16 * np.sin(t) ** 3
            - 1j * (13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t))
        ) / 17
    elif kind == 5:
        z = np.array(
            [-1 - inner * 1j, 1 - inner * 1j, 1 + inner * 1j, -1 + inner * 1j, -1 - inner * 1j]
        )
    else:
        z = (np.sin(t / 2) ** 2 * np.sin(t) * 1.3 - 1j * np.cos(t)) * 1.0
    centre = complex(sheet.width * float(p["cx"]) / 100, sheet.height * float(p["cy"]) / 100)
    return np.asarray(centre + size * z * np.exp(1j * np.radians(float(p["angle"]))))


def _shape(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    import shapely

    outline = _shape_points(p, sheet)
    rings = max(1, int(p["rings"]))
    centre = complex(sheet.width * float(p["cx"]) / 100, sheet.height * float(p["cy"]) / 100)
    for k in range(rings):
        sheet.line(centre + (outline - centre) * (1 - k / rings))
    poly = shapely.Polygon(np.column_stack([outline.real, outline.imag]))
    sheet.set_region(lambda z: shapely.contains_xy(poly, z.real, z.imag))


def _zones(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    from scipy import ndimage

    res = 0.5
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    shade = field_from(sheet, p, _seed(rng))
    xs, ys = np.meshgrid(np.arange(x0, x1, res) + res / 2, np.arange(y0, y1, res) + res / 2)
    g = ndimage.gaussian_filter(shade(xs, ys), float(p["smooth"]) / res)
    mask = g < float(p["threshold"]) / 100
    rings = int(p["rings"])
    for k in range(rings):
        level = float(p["threshold"]) / 100 * (1 - k / max(rings, 1))
        for ln in contours(g < level, res):
            sheet.line(ln + complex(x0, y0))
    full = np.zeros((int(np.ceil(sheet.height / res)), int(np.ceil(sheet.width / res))), bool)
    r0, c0 = round(y0 / res), round(x0 / res)
    full[r0 : r0 + mask.shape[0], c0 : c0 + mask.shape[1]] = mask[
        : full.shape[0] - r0, : full.shape[1] - c0
    ]
    sheet.set_region(Raster(full, res))


PATTERNS = [
    "Lignes",
    "Grille",
    "Cercles",
    "Spirale",
    "Rayons",
    "Zigzag",
    "Vagues",
    "Hexagones",
    "Damier",
]


def _pattern(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    kind, s, angle = int(p["kind"]), float(p["spacing"]), float(p["angle"])
    amp, period = float(p["amplitude"]), max(float(p["period"]), 0.5)
    frame = _frame(sheet, float(p["margin"]))
    centre = complex(sheet.width * float(p["cx"]) / 100, sheet.height * float(p["cy"]) / 100)
    reach = float(np.hypot(sheet.width, sheet.height))
    rot = np.exp(1j * np.radians(angle))
    lines: list[Line] = []
    if kind in (1, 2, 6, 7):
        base = hatch(sheet.width, sheet.height, s, angle, centre)
        if kind in (6, 7):
            u = np.arange(-reach / 2, reach / 2, min(0.5, period / 8))
            wave = (
                amp * (2 / np.pi) * np.arcsin(np.sin(2 * np.pi * u / period))
                if kind == 6
                else amp * np.sin(2 * np.pi * u / period)
            )
            base = [ln[0] + rot * (u + reach / 2 + 1j * wave) for ln in base]
        lines += base
        if kind == 2:
            lines += hatch(sheet.width, sheet.height, s, angle + 90, centre)
    elif kind == 3:
        for r in np.arange(s, reach, s):
            t = np.linspace(0, 2 * np.pi, max(32, int(2 * np.pi * r / 0.5)))
            lines.append(centre + r * np.exp(1j * t))
    elif kind == 4:
        t = np.arange(0, 2 * np.pi * reach / s, 0.5 / max(reach, 1) * 4)
        r = s * t / (2 * np.pi)
        lines.append(centre + r * np.exp(1j * (t + np.radians(angle))))
    elif kind == 5:
        count = max(3, int(2 * np.pi * 100 / s))
        for k in range(count):
            a = np.exp(1j * (2 * np.pi * k / count + np.radians(angle)))
            lines.append(np.array([centre + a * 2, centre + a * reach]))
    elif kind == 8:
        h = s * math.sqrt(3) / 2
        hexagon = (
            s / 2 / math.cos(math.pi / 6) * np.exp(1j * (np.pi / 3 * np.arange(7) + np.pi / 6))
        )
        for row in range(-int(reach / h), int(reach / h) + 1):
            for col in range(-int(reach / s), int(reach / s) + 1):
                c = complex(col * s + (s / 2 if row % 2 else 0), row * h * 1.0)
                if abs(c) < reach / 1.4:
                    lines.append(centre + rot * (c + hexagon))
    else:
        for row in range(-int(reach / s), int(reach / s) + 1):
            for col in range(-int(reach / s), int(reach / s) + 1):
                if (row + col) % 2 == 0:
                    c = complex(col, row) * s
                    if abs(c) < reach / 1.4:
                        sq = c + s * np.array([0, 1, 1 + 1j, 1j, 0])
                        lines.append(centre + rot * sq)
    sheet.lines(clip(lines, _in_frame(frame)))


SPIRO = ["Hypotrochoïde (dedans)", "Épitrochoïde (dehors)"]


def _spirograph(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    big, small = int(p["ring"]), int(p["wheel"])
    d = float(p["pen"])
    period = small // math.gcd(big, small)
    t = np.linspace(0, 2 * np.pi * period, max(2000, period * 720))
    if int(p["kind"]) == 1:
        k = big - small
        z = k * np.exp(1j * t) + d * small * np.exp(-1j * k / small * t)
    else:
        k = big + small
        z = k * np.exp(1j * t) - d * small * np.exp(1j * k / small * t)
    z = z / np.abs(z).max() * float(p["size"]) / 2
    centre = complex(sheet.width * float(p["cx"]) / 100, sheet.height * float(p["cy"]) / 100)
    copies = max(1, int(p["copies"]))
    for c in range(copies):
        sheet.line(
            centre
            + z * np.exp(1j * (2 * np.pi * c / copies / period + np.radians(float(p["angle"]))))
        )


def _maze(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    s = float(p["cell"])
    cols, rows = max(2, int((x1 - x0) / s)), max(2, int((y1 - y0) / s))
    ox, oy = x0 + ((x1 - x0) - cols * s) / 2, y0 + ((y1 - y0) - rows * s) / 2
    east = np.ones((rows, cols), bool)  # wall on the east side of each cell
    south = np.ones((rows, cols), bool)
    seen = np.zeros((rows, cols), bool)
    stack = [(int(rng.integers(rows)), int(rng.integers(cols)))]
    seen[stack[0]] = True
    straight = float(p["straight"])
    last = (0, 1)
    while stack:
        r, c = stack[-1]
        options = [
            (dr, dc)
            for dr, dc in ((0, 1), (1, 0), (0, -1), (-1, 0))
            if 0 <= r + dr < rows and 0 <= c + dc < cols and not seen[r + dr, c + dc]
        ]
        if not options:
            stack.pop()
            continue
        if last in options and rng.random() < straight:
            dr, dc = last
        else:
            dr, dc = options[int(rng.integers(len(options)))]
        last = (dr, dc)
        if dc == 1:
            east[r, c] = False
        elif dc == -1:
            east[r, c - 1] = False
        elif dr == 1:
            south[r, c] = False
        else:
            south[r - 1, c] = False
        seen[r + dr, c + dc] = True
        stack.append((r + dr, c + dc))
    east[rows - 1, cols - 1] = False  # the exit

    # walls as long runs: horizontal along each row edge, vertical along each column edge
    def runs(flags: np.ndarray) -> list[tuple[int, int]]:
        out, start = [], None
        for i, f in enumerate([*list(flags), False]):
            if f and start is None:
                start = i
            elif not f and start is not None:
                out.append((start, i))
                start = None
        return out

    sheet.line([(ox, oy), (ox + cols * s, oy)])
    sheet.line([(ox, oy + s), (ox, oy + rows * s)])
    for r in range(rows):
        y = oy + (r + 1) * s
        for a, b in runs(south[r]):
            sheet.line([(ox + a * s, y), (ox + b * s, y)])
    for c in range(cols):
        x = ox + (c + 1) * s
        for a, b in runs(east[:, c]):
            sheet.line([(x, oy + a * s), (x, oy + b * s)])


# --- text ------------------------------------------------------------------------------------

ALIGN = ["Gauche", "Centre", "Droite"]


def _text(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    sheet.solid = False  # a letter masks with its strokes, an O is not a disc
    font, size = font_name(p["font"]), float(p["size"])
    rows = wrap(str(p["text"]), font, size, float(p["width"]))
    lead = size * float(p["leading"])
    x = sheet.width * float(p["cx"]) / 100
    y = sheet.height * float(p["cy"]) / 100
    rot = np.exp(1j * np.radians(float(p["angle"])))
    align = int(p["align"])
    for i, row in enumerate(rows):
        strokes, width = text_line(row, font, size, float(p["tracking"]))
        shift = {1: 0.0, 2: -width / 2, 3: -width}[align]
        dy = (i - (len(rows) - 1) / 2) * lead
        for st in strokes:
            sheet.line(complex(x, y) + rot * (st + shift + 1j * dy))


def _place(
    sheet: Sheet,
    font: str,
    ch: str,
    centre: complex,
    size: float,
    angle: float,
    fit: bool = False,
) -> float:
    """One glyph centred on `centre`, `size` mm, turned by `angle` radians; its advance.
    With `fit`, the glyph is stretched to fill a square of `size`."""
    strokes, advance = glyph(font, ch)
    rot = np.exp(1j * angle) * size
    if fit and strokes:
        z = np.concatenate(strokes)
        lo, hi = complex(z.real.min(), z.imag.min()), complex(z.real.max(), z.imag.max())
        mid = (lo + hi) / 2
        sx = 1 / max(hi.real - lo.real, 1e-3)
        sy = 1 / max(hi.imag - lo.imag, 1e-3)
        for st in strokes:
            d = st - mid
            sheet.line(centre + rot * (d.real * sx + 1j * d.imag * sy))
        return advance * size
    mid = complex(advance / 2, -0.05)
    for st in strokes:
        sheet.line(centre + rot * (st - mid))
    return advance * size


PATHS = ["Spirale", "Cercles", "Vagues", "Lignes", "Cercle unique"]


def _paths(sheet: Sheet, p: P) -> list[Line]:
    kind, s = int(p["path"]), float(p["spacing"])
    centre = complex(sheet.width * float(p["cx"]) / 100, sheet.height * float(p["cy"]) / 100)
    reach = float(p["reach"]) or float(np.hypot(sheet.width, sheet.height)) / 2
    if kind == 1:
        turns = reach / s
        t = np.linspace(2 * np.pi, 2 * np.pi * turns, max(200, int(turns * 400)))
        return [centre + s * t / (2 * np.pi) * np.exp(1j * t)]
    if kind in (2, 5):
        radii = [reach] if kind == 5 else list(np.arange(s, reach + 1e-9, s))
        out = []
        for r in radii:
            t = np.linspace(-np.pi, np.pi, max(64, int(2 * np.pi * r / 0.3)))
            out.append(centre + r * np.exp(1j * t))
        return out
    amp = s * 0.35 if kind == 3 else 0.0
    xs = np.arange(0, sheet.width, 0.3)
    return [
        xs + 1j * (y + amp * np.sin(xs / (3 * s) * 2 * np.pi))
        for y in np.arange(s / 2, sheet.height, s)
    ]


# a negative spacing can cancel a letter's width: the text still moves on by a tenth of its
# size, and an effect places at most this many letters
MIN_ADVANCE = 0.1
MAX_GLYPHS = 50_000


def _text_path(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    sheet.solid = False  # a letter masks with its strokes, an O is not a disc
    from .glyphs import clean

    font, size = font_name(p["font"]), float(p["size"])
    text = clean(str(p["text"])).replace("\n", " ") or " "
    gap = float(p["tracking"])
    frame = _frame(sheet, float(p["margin"]))
    limit = MAX_GLYPHS if p["repeat"] else min(len(text), MAX_GLYPHS)
    i = 0
    for path in _paths(sheet, p):
        seg = np.abs(np.diff(path))
        s_at = np.concatenate([[0.0], np.cumsum(seg)])
        s = 0.0
        while i < limit:
            ch = text[i % len(text)]
            advance = glyph(font, ch)[1] * size
            mid = s + advance / 2
            if mid > s_at[-1]:
                break
            k = min(int(np.searchsorted(s_at, mid)), len(path) - 1)
            a = max(k - 1, 0)
            tangent = path[k] - path[a] if k != a else path[1] - path[0]
            _place(sheet, font, ch, complex(path[k]), size, float(np.angle(tangent)))
            s += max(advance + gap, MIN_ADVANCE * size)
            i += 1
    sheet._layers = {k: clip(v, _in_frame(frame)) for k, v in sheet._layers.items()}


TILINGS = ["Carrée", "Briques", "Hexagonale", "Cercles concentriques"]
PICKS = ["Au hasard", "Dans l'ordre", "Selon le gris (rampe)", "Plus dense dans les sombres"]
TURNS = ["Aucune", "Quarts de tour au hasard", "Au hasard", "Selon le gris", "Vers le centre"]


def _cells(sheet: Sheet, p: P) -> tuple[np.ndarray, np.ndarray]:
    """Centres of the tiles, complex, and the base angle of each (radians)."""
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    s = float(p["cell"])
    tiling = int(p["tiling"])
    if tiling == 4:
        centre = complex((x0 + x1) / 2, (y0 + y1) / 2)
        reach = float(np.hypot(x1 - x0, y1 - y0)) / 2
        pts, angles = [centre], [0.0]
        for r in np.arange(s, reach, s):
            n = max(1, int(2 * np.pi * r / s))
            t = 2 * np.pi * np.arange(n) / n
            pts += list(centre + r * np.exp(1j * t))
            angles += list(t + np.pi / 2)
        z, a = np.array(pts), np.array(angles)
    else:
        dy = s * (math.sqrt(3) / 2 if tiling == 3 else 1.0)
        rows = np.arange(y0 + dy / 2, y1, dy)
        zs = []
        for r, y in enumerate(rows):
            shift = s / 2 if tiling in (2, 3) and r % 2 else 0.0
            xs = np.arange(x0 + s / 2 + shift, x1 - s / 2 + 1e-9, s)
            zs.append(xs + 1j * y)
        z = np.concatenate(zs) if zs else np.zeros(0, complex)
        a = np.zeros(len(z))
    inside = (z.real >= x0) & (z.real <= x1) & (z.imag >= y0) & (z.imag <= y1)
    return z[inside], a[inside]


def _glyphs(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    sheet.solid = False  # a letter masks with its strokes, an O is not a disc
    from .glyphs import clean

    font = font_name(p["font"])
    chars = clean(str(p["chars"])).replace("\n", "") or "/\\"
    z, base = _cells(sheet, p)
    if not len(z):
        return
    shade = field_from(sheet, p, _seed(rng))
    g = shade(z.real, z.imag)
    s = float(p["cell"]) * float(p["scale"]) / 100
    pick, turn = int(p["pick"]), int(p["turn"])
    grow_by = float(p["size_by_gray"])
    fit = bool(p["fit"])
    n = len(chars)
    if pick == 1:
        idx = rng.integers(n, size=len(z))
    elif pick == 2:
        idx = np.arange(len(z)) % n
    elif pick == 3:
        idx = np.clip(((1 - g) * n).astype(int), 0, n - 1)
    else:
        idx = rng.integers(n, size=len(z))
        idx[rng.random(len(z)) > (1 - g) ** 1.5] = -1
    if turn == 2:
        angles = base + np.pi / 2 * rng.integers(4, size=len(z))
    elif turn == 3:
        angles = base + rng.uniform(0, 2 * np.pi, len(z))
    elif turn == 4:
        angles = base + 2 * np.pi * g
    elif turn == 5:
        c = complex(sheet.width / 2, sheet.height / 2)
        angles = np.angle(c - z) - np.pi / 2
    else:
        angles = base
    sizes = s * (1 - grow_by * g)
    for zi, k, a, size in zip(z, idx, angles, sizes, strict=True):
        if k >= 0 and size > 0.2:
            _place(sheet, font, chars[k], complex(zi), float(size), float(a), fit)


def _text_wall(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    """Text in rows over the sheet, its letters larger and bolder where the grey is dark."""
    sheet.solid = False
    from .glyphs import clean
    from .lineops import offset

    font, size = font_name(p["font"]), float(p["size"])
    text = clean(str(p["text"])).replace("\n", " ") or " "
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    shade = sampled(field_from(sheet, p, _seed(rng)), sheet.width, sheet.height, 0.5)
    amount, bold = float(p["size_by_gray"]), int(p["bold"])
    lead = size * float(p["leading"])
    i = 0
    for y in np.arange(y0 + lead / 2, y1, lead):
        x = x0
        while x < x1 and i < MAX_GLYPHS:
            ch = text[i % len(text)]
            i += 1
            g = float(shade(np.array([x + size / 3]), np.array([y]))[0])
            local = size * max(0.15, 1 - amount * g)
            strokes, advance = glyph(font, ch)
            if x + advance * local > x1:
                break
            passes = 1 + round(bold * (1 - g) ** 2)
            for st in strokes:
                ln = complex(x, y) + st * local
                sheet.line(ln)
                for k in range(1, passes):
                    sheet.line(offset(ln, 0.25 * k * (1 if k % 2 else -1)))
            x += max(advance * local + float(p["tracking"]), MIN_ADVANCE * local)


# --- simulations -----------------------------------------------------------------------------

REACTIONS = ["Corail", "Labyrinthe", "Taches", "Mitose", "Vers", "Bulles"]
_FEED_KILL = [
    (0.0545, 0.062),
    (0.029, 0.057),
    (0.03, 0.062),
    (0.0367, 0.0649),
    (0.078, 0.061),
    (0.039, 0.058),
]
STARTS = ["Graines au hasard", "Centre", "Selon le gris"]


def _reaction(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    step = float(p["cell"])
    cols, rows = max(8, int((x1 - x0) / step)), max(8, int((y1 - y0) / step))
    a = np.ones((rows, cols))
    b = np.zeros((rows, cols))
    start = int(p["start"])
    if start == 1:
        for _ in range(max(3, int(cols * rows / 900))):
            r, c = int(rng.integers(rows - 6)), int(rng.integers(cols - 6))
            b[r : r + 6, c : c + 6] = 1.0
    elif start == 2:
        r, c, k = rows // 2, cols // 2, max(3, min(rows, cols) // 20)
        b[r - k : r + k, c - k : c + k] = 1.0
    else:
        shade = field_from(sheet, p, _seed(rng))
        xs, ys = np.meshgrid(
            x0 + (np.arange(cols) + 0.5) * step, y0 + (np.arange(rows) + 0.5) * step
        )
        seeds = (shade(xs, ys) < 0.5) & (rng.random((rows, cols)) < 0.3)
        b[seeds] = 1.0
    b += rng.random((rows, cols)) * 0.01
    light_feed, light_kill = _FEED_KILL[(int(p["kind"]) - 1) % len(_FEED_KILL)]
    feed: float | np.ndarray = light_feed
    kill: float | np.ndarray = light_kill
    dark = int(p["dark_kind"])
    if dark > 1:  # the pattern of the darks takes over as the grey darkens
        shade = field_from(sheet, p, _seed(rng) + 1)
        xs, ys = np.meshgrid(
            x0 + (np.arange(cols) + 0.5) * step, y0 + (np.arange(rows) + 0.5) * step
        )
        t = 1.0 - np.clip(shade(xs, ys), 0.0, 1.0)
        feed2, kill2 = _FEED_KILL[(dark - 2) % len(_FEED_KILL)]
        feed = light_feed + (feed2 - light_feed) * t
        kill = light_kill + (kill2 - light_kill) * t
    left = int(p["iterations"])
    while left > 0:  # chunks: a cancel stops between two
        n = min(500, left)
        a, b = gray_scott(a, b, feed, kill, n)
        left -= n
    top = max(float(b.max()), 1e-6)
    gray = 1.0 - np.clip(b / top, 0, 1)
    _render(sheet, gray, step, (x0, y0), p, outline=True)
    mask = gray < 0.5
    origin = complex(x0, y0)

    def inside(z: np.ndarray) -> np.ndarray:
        col = np.floor((z.real - origin.real) / step).astype(np.int64)
        row = np.floor((z.imag - origin.imag) / step).astype(np.int64)
        ok = (col >= 0) & (col < cols) & (row >= 0) & (row < rows)
        out = np.zeros(z.shape, bool)
        out[ok] = mask[row[ok], col[ok]]
        return out

    sheet.set_region(inside)


GROWTH_STARTS = ["Un cercle", "Plusieurs cercles", "Une ligne fermée sur le bord"]


def _growth(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    radius = float(p["spacing"])
    cap = int(p["nodes"])
    px, py = np.zeros(cap), np.zeros(cap)
    nxt, prv = np.zeros(cap, np.int64), np.zeros(cap, np.int64)
    n = 0
    start = int(p["start"])
    if start == 3:
        centres = [complex((x0 + x1) / 2, (y0 + y1) / 2)]
        size = [min(x1 - x0, y1 - y0) / 2 - radius]
    elif start == 2:
        count = int(p["count"])
        centres = list(
            rng.uniform(x0 + 20, x1 - 20, count) + 1j * rng.uniform(y0 + 20, y1 - 20, count)
        )
        size = [float(p["start_size"])] * count
    else:
        centres = [complex(sheet.width * float(p["cx"]) / 100, sheet.height * float(p["cy"]) / 100)]
        size = [float(p["start_size"])]
    for c, r in zip(centres, size, strict=True):
        k = max(8, int(2 * np.pi * r / (radius * 0.5)))
        if n + k > cap:
            break
        t = np.linspace(0, 2 * np.pi, k, endpoint=False)
        jitter = 1 + 0.02 * rng.standard_normal(k)
        px[n : n + k] = c.real + r * jitter * np.cos(t)
        py[n : n + k] = c.imag + r * jitter * np.sin(t)
        idx = np.arange(n, n + k)
        nxt[idx] = np.roll(idx, -1)
        prv[idx] = np.roll(idx, 1)
        n += k
    bounds = np.array([x0, y0, x1, y1], dtype=np.float64)
    rings = max(1, int(p["rings"]))
    total = int(p["iterations"])
    marks = sorted({round(total * (k + 1) / rings) for k in range(rings)})
    done = 0
    for mark in marks:
        with stop_flag() as stop:  # GEN-5: a cancel or the time limit stops the kernel
            while done < mark:
                chunk = min(25, mark - done)
                n = grow(
                    px,
                    py,
                    nxt,
                    prv,
                    n,
                    chunk,
                    radius,
                    radius * 0.5,
                    0.3,
                    0.15 * radius,
                    bounds,
                    float(p["rate"]),
                    int(rng.integers(1 << 30)),
                    stop,
                )
                done += chunk
        seen = np.zeros(n, bool)
        for s in range(n):
            if seen[s]:
                continue
            chain = [s]
            seen[s] = True
            j = nxt[s]
            while j != s and not seen[j]:
                seen[j] = True
                chain.append(j)
                j = nxt[j]
            chain.append(s)
            sheet.line(px[chain] + 1j * py[chain])


ATTRACTORS = [
    "Clifford",
    "De Jong",
    "Svensson",
    "Hopalong",
    "Gumowski-Mira",
    "Icône symétrique",
    "Tinkerbell",
    "Ikeda",
]
# where each family's orbit starts (the others at 0.1, 0.1)
_STARTS = {4: (0.0, 0.0), 5: (0.1, 1.0), 6: (0.01, 0.003), 7: (-0.72, -0.64)}
# symmetric icons of "Symmetry in Chaos" (Field and Golubitsky): lambda, alpha, beta, gamma,
# omega and the order of the symmetry; a shape picks one, past the list one nudged
_ICONS = (
    (-2.7, 5.0, 1.5, 1.0, 0.0, 6),
    (-2.08, 1.0, -0.1, 0.167, 0.0, 7),
    (-1.86, 2.0, 0.0, 1.0, 0.1, 4),
    (-2.34, 2.0, 0.2, 0.1, 0.0, 5),
    (2.6, -2.0, 0.0, -0.5, 0.0, 5),
    (-2.5, 5.0, -1.9, 1.0, 0.188, 5),
    (2.409, -2.5, 0.0, 0.9, 0.0, 23),
    (-2.05, 3.0, -16.79, 1.0, 0.0, 9),
    (-2.32, 2.32, 0.0, 0.75, 0.0, 5),
    (2.5, -2.5, 0.0, 0.9, 0.0, 3),
    (1.56, -1.0, 0.1, -0.82, 0.0, 3),
)
# the least share of a 32 x 32 grid an orbit must cover: the first three families fill the
# plane, the others draw finer threads
_SPREAD = {1: 0.2, 2: 0.2, 3: 0.2}
# coefficients known to draw, when no draw of the shape's spreads (a family's classic values)
_FALLBACK = {
    4: (-11.0, 0.05, 0.5, 0.0, 0.0, 0.0),
    5: (0.008, 0.05, -0.496, 0.0, 0.0, 0.0),
    6: _ICONS[0],
    7: (0.9, -0.6013, 2.0, 0.5, 0.0, 0.0),
    8: (0.9, 0.0, 0.0, 0.0, 0.0, 0.0),
}


def _attractor_coefs(kind: int, shape: int, pick: np.random.Generator) -> np.ndarray:
    """A set of coefficients of the family, drawn around the range where it draws."""
    if kind <= 3:  # the first families, drawn as they always were: a shape keeps its look
        coefs = pick.uniform(-2.4, 2.4, 4)
        if kind == 1:
            coefs[2:] = pick.uniform(-1.6, 1.6, 2)
        return np.append(coefs, [0.0, 0.0])
    if kind == 4:
        return np.array([*pick.uniform(-12, 12, 3), 0.0, 0.0, 0.0])
    if kind == 5:
        return np.array([0.008, 0.05, pick.uniform(-0.8, 0.4), 0.0, 0.0, 0.0])
    if kind == 6:
        return np.array(_ICONS[(shape - 1) % len(_ICONS)], dtype=float) * (
            1.0 if shape <= len(_ICONS) else [1 + pick.uniform(-0.01, 0.01), 1, 1, 1, 1, 1]
        )
    if kind == 7:
        return np.array(_FALLBACK[7]) + pick.uniform(-1, 1, 6) * [0.03, 0.03, 0.1, 0.05, 0, 0]
    return np.array([pick.uniform(0.8, 0.93), 0.0, 0.0, 0.0, 0.0, 0.0])


def _attractor(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    kind = int(p["kind"])
    pick = np.random.default_rng([int(p["shape"]), kind, _seed(rng)])
    start = np.array(_STARTS.get(kind, (0.1, 0.1)))
    coefs = np.zeros(6)
    for _ in range(80):  # a set of coefficients whose orbit spreads, not a cycle
        coefs = _attractor_coefs(kind, int(p["shape"]), pick)
        xs, ys = orbit(kind, coefs, 20_000, start)
        if not (np.isfinite(xs).all() and np.isfinite(ys).all()):
            continue
        if kind > 3:  # past the way in: an orbit may wander first, then fall into a cycle
            xs, ys = xs[10_000:], ys[10_000:]
        hist, _, _ = np.histogram2d(xs, ys, bins=32)
        if (hist > 0).mean() > _SPREAD.get(kind, 0.08):
            break
    else:
        if kind in _FALLBACK:
            coefs = np.array(_FALLBACK[kind])
    xs, ys = orbit(kind, coefs, 50_000, start)
    lo_x, hi_x = np.percentile(xs, [0.1, 99.9])
    lo_y, hi_y = np.percentile(ys, [0.1, 99.9])
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    k = min((x1 - x0) / max(hi_x - lo_x, 1e-9), (y1 - y0) / max(hi_y - lo_y, 1e-9))
    step = 0.4
    cols, rows = int((x1 - x0) / step), int((y1 - y0) / step)
    # the attractor's frame, centred in the sheet's frame
    cx, cy = (lo_x + hi_x) / 2, (lo_y + hi_y) / 2
    half_w, half_h = (x1 - x0) / 2 / k, (y1 - y0) / 2 / k
    frame = np.array([cx - half_w, cy - half_h, cx + half_w, cy + half_h])
    hist = np.zeros((rows, cols))
    left = int(float(p["points"]) * 1e6)
    at = np.array([xs[-1], ys[-1]])  # on the attractor: each batch goes on from there
    while left > 0:
        n = min(2_000_000, left)
        orbit_density(kind, coefs, n, frame, hist, at)
        left -= n
    t = np.log1p(hist) / max(float(np.log1p(hist.max())), 1e-9)
    gray = 1.0 - t ** float(p["gamma"])
    _render(sheet, gray, step, (x0, y0), p, outline=False)


ROOTS = ["En bas", "Au centre", "Sur le bord", "Au hasard"]
SPREADS = ["Partout", "Dans un disque", "Selon le gris"]


def _veins(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    """Space colonisation (after A. Runions): branches grow towards scattered sources and
    eat those they reach, like veins, roots or lightning."""
    from scipy.spatial import cKDTree

    from .lineops import offset

    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    w, h = x1 - x0, y1 - y0
    count = int(p["sources"])
    spread = int(p["spread"])
    src = rng.uniform((x0, y0), (x1, y1), (count * (4 if spread != 1 else 1), 2))
    if spread == 2:
        c = np.array([(x0 + x1) / 2, (y0 + y1) / 2])
        src = src[np.hypot(*(src - c).T) < min(w, h) / 2][:count]
    elif spread == 3:
        shade = field_from(sheet, p, _seed(rng))
        g = shade(src[:, 0], src[:, 1])
        src = src[rng.random(len(src)) > g][:count]
    roots_kind, nroots = int(p["roots"]), int(p["root_count"])
    if roots_kind == 1:
        roots = np.column_stack([np.linspace(x0, x1, nroots + 2)[1:-1], np.full(nroots, y1)])
    elif roots_kind == 2:
        roots = np.array([[(x0 + x1) / 2, (y0 + y1) / 2]] * 1)
    elif roots_kind == 3:
        t = np.linspace(0, 2 * np.pi, nroots, endpoint=False)
        r = min(w, h) / 2
        roots = np.column_stack([(x0 + x1) / 2 + r * np.cos(t), (y0 + y1) / 2 + r * np.sin(t)])
    else:
        roots = rng.uniform((x0, y0), (x1, y1), (nroots, 2))
    step, reach, kill = float(p["step"]), float(p["influence"]), float(p["kill"])
    nodes = [tuple(r) for r in roots]
    parent = [-1] * len(nodes)
    pos = np.array(nodes, dtype=np.float64)
    for _ in range(int(p["iterations"])):
        if not len(src):
            break
        tree = cKDTree(pos)
        d, idx = tree.query(src, distance_upper_bound=reach)
        ok = np.isfinite(d) & (d > 1e-9)
        if not ok.any():
            break
        pull = np.zeros_like(pos)
        np.add.at(pull, idx[ok], (src[ok] - pos[idx[ok]]) / d[ok, None])
        norm = np.hypot(pull[:, 0], pull[:, 1])
        growing = np.flatnonzero(norm > 1e-6)
        new = pos[growing] + step * pull[growing] / norm[growing, None]
        # a node that would land on an existing one is stuck between sources: skip it
        dn, _ = tree.query(new)
        fresh = dn > step * 0.3
        if not fresh.any():
            break
        new, growing = new[fresh], growing[fresh]
        parent += list(growing)
        pos = np.vstack([pos, new])
        dk, _ = cKDTree(new).query(src, distance_upper_bound=kill)
        src = src[~np.isfinite(dk)]
    parents = np.array(parent)
    n = len(pos)
    children = np.bincount(parents[parents >= 0], minlength=n)
    weight = np.ones(n)
    for i in range(n - 1, -1, -1):  # children come after their parent
        if parents[i] >= 0:
            weight[parents[i]] += weight[i]
    thick = bool(p["thick"])
    # chains: from a root or a fork down to a leaf or the next fork
    kids: list[list[int]] = [[] for _ in range(n)]
    for i, par in enumerate(parents):
        if par >= 0:
            kids[par].append(i)
    starts = [(i, -1) for i in range(n) if parents[i] < 0]
    while starts:
        node, before = starts.pop()
        chain = ([before] if before >= 0 else []) + [node]
        while children[node] == 1:
            node = kids[node][0]
            chain.append(node)
        for k in kids[node]:
            starts.append((k, node))
        if len(chain) < 2:
            continue
        ln = pos[chain, 0] + 1j * pos[chain, 1]
        sheet.line(ln)
        if thick:
            passes = int(min(4, np.log2(weight[chain[0]]) / 2))
            for k in range(1, passes + 1):
                sheet.line(offset(ln, 0.3 * ((k + 1) // 2) * (1 if k % 2 else -1)))


FILLS = ["Cercle seul", "Anneaux", "Spirale", "Hachures", "Mélange"]


def _circle_fill(
    sheet: Sheet, c: complex, r: float, kind: int, s: float, rng: np.random.Generator
) -> None:
    if kind == 5:
        kind = int(rng.integers(1, 5))
    sheet.circle(c.real, c.imag, r)
    if kind == 2:
        for rr in np.arange(r - s, s * 0.5, -s):
            sheet.circle(c.real, c.imag, rr)
    elif kind == 3 and r > s:
        t = np.arange(0, 2 * np.pi * r / s, 0.3 / max(r, 1) * 3)
        a0 = rng.uniform(0, 2 * np.pi)
        sheet.line(c + s * t / (2 * np.pi) * np.exp(1j * (t + a0)))
    elif kind == 4:
        rot = np.exp(1j * rng.uniform(0, np.pi))
        for k in np.arange(-r + s / 2, r, s):
            half = math.sqrt(max(r * r - k * k, 0))
            sheet.line(c + rot * np.array([complex(-half, k), complex(half, k)]))


def _packing(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    rmin, rmax = float(p["r_min"]), max(float(p["r_max"]), float(p["r_min"]))
    count = int(p["tries"])
    xs, ys = rng.uniform(x0, x1, count), rng.uniform(y0, y1, count)
    shade = field_from(sheet, p, _seed(rng))
    g = shade(xs, ys)
    amount = float(p["size_by_gray"])
    local = rmax * (1 - amount * (1 - g)) + rmin * amount * (1 - g)
    cx, cy, cr = pack_circles(
        xs,
        ys,
        local,
        rmin,
        float(p["gap"]),
        np.array([x0, y0, x1, y1]),
        max(rmax / 3, rmin * 2, 0.5),
    )
    for x, y, r in zip(cx, cy, cr, strict=True):
        _circle_fill(sheet, complex(x, y), float(r), int(p["fill"]), float(p["fill_spacing"]), rng)


SUB_FILLS = [
    "Hachures au hasard",
    "Carrés concentriques",
    "Mélange",
    "Contour seul",
    "Hachures selon le gris",
]


def _subdivision(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    shade = sampled(field_from(sheet, p, _seed(rng)), sheet.width, sheet.height, 0.5)
    gap, smallest = float(p["gap"]), float(p["min_size"])
    jitter, chance = float(p["jitter"]), float(p["chance"])
    by_gray = bool(p["by_gray"])
    leaves: list[tuple[float, float, float, float, int]] = []

    def split(a: float, b: float, c: float, d: float, depth: int) -> None:
        w, h = c - a, d - b
        g = float(shade(np.array([(a + c) / 2]), np.array([(b + d) / 2]))[0])
        odds = chance * ((1.6 - g) if by_gray else 1.0)
        if (
            depth >= int(p["depth"])
            or max(w, h) < 2 * smallest
            or (depth > 1 and rng.random() > odds)
        ):
            leaves.append((a, b, c, d, depth))
            return
        cut = 0.5 + rng.uniform(-jitter, jitter)
        if w >= h:
            m = a + w * cut
            split(a, b, m, d, depth + 1)
            split(m, b, c, d, depth + 1)
        else:
            m = b + h * cut
            split(a, b, c, m, depth + 1)
            split(a, m, c, d, depth + 1)

    split(x0, y0, x1, y1, 0)
    s = float(p["fill_spacing"])
    kind = int(p["fill"])
    for a, b, c, d, _ in leaves:
        a, b, c, d = a + gap / 2, b + gap / 2, c - gap / 2, d - gap / 2
        if c - a < 0.5 or d - b < 0.5:
            continue
        sheet.rect(a, b, c - a, d - b)
        k = kind if kind != 3 else int(rng.integers(1, 5))
        inside = _in_frame((a, b, c, d))
        if k in (1, 5):
            spacing = s
            if k == 5:
                g = float(shade(np.array([(a + c) / 2]), np.array([(b + d) / 2]))[0])
                if g > 0.9:
                    continue
                spacing = s * (0.6 + 3 * g)
            angle = float(rng.choice([0, 45, 90, 135])) if k == 1 else 45.0
            sheet.lines(
                clip(hatch(sheet.width, sheet.height, spacing, angle, complex(a, b)), inside)
            )
        elif k == 2:
            inset = s
            while c - a > 2 * inset and d - b > 2 * inset:
                sheet.rect(a + inset, b + inset, c - a - 2 * inset, d - b - 2 * inset)
                inset += s


Keep = Callable[[np.ndarray, np.ndarray], np.ndarray]  # points in mm -> kept, bool
FIELD_STEP = 0.5  # mm, the cell of the grid a computed grey is drawn on


def draw_field(
    sheet: Sheet,
    p: P,
    rng: np.random.Generator,
    trace: Trace,
    keep: Keep | None = None,
    paper: float = 1.0,
) -> None:
    """CMP-6: a grey sampled on a grid of the sheet, inside its margin, drawn in the zone of
    `trace` by its techniques; that zone is the couche's region for the masks. `keep(x, y)`
    says which points the image keeps (a colour of it, its opaque part); `paper` is the size
    on paper of one mm of the sheet, for the techniques with settings in mm."""
    x0, y0, x1, y1 = _frame(sheet, float(p["margin"]))
    shade = field_from(sheet, p, _seed(rng))
    step = FIELD_STEP
    xs, ys = np.meshgrid(np.arange(x0, x1, step) + step / 2, np.arange(y0, y1, step) + step / 2)
    values = np.asarray(shade(xs, ys), dtype=np.float64)
    gray = np.nan_to_num(np.clip(values, 0.0, 1.0), nan=1.0).astype(np.float32)
    mask = trace.zone(gray)
    if keep is not None:
        mask &= keep(xs, ys)
    for choice in trace.generators:
        gen = GENERATORS.get(choice.id)
        if gen is None:
            raise ValueError(f"Technique inconnue : {choice.id}")
        for ln in gen.run(gray, mask, gen.values(choice.params, step * paper)):
            sheet.line(x0 + ln.real * step + 1j * (y0 + ln.imag * step))
    sheet.set_region(grid_region(mask, step, (x0, y0)))


# what the Gris tracé effect draws when nothing says otherwise (sheet.effect, thumbnails)
FIELD_TRACE = Trace(generators=[style_technique(6, 1.0)])


def _field(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    draw_field(sheet, p, rng, FIELD_TRACE)


# --- the catalogue ---------------------------------------------------------------------------

_TEXT = "OG-coder trace des lettres d'un seul trait"
FIELD = field_params()
FIELD_IMAGE = field_params(default=1)

EFFECTS: dict[str, Effect] = {
    e.id: e
    for e in [
        Effect(
            "shape",
            "Forme",
            "Formes",
            "Une forme simple, et des copies réduites vers son centre. Sa surface sert de masque.",
            [
                param("kind", "Forme", 1, choices=SHAPES),
                *_centre(),
                param("size", "Taille", 120.0, 2, 600, 1, "mm"),
                param("sides", "Côtés", 6, 3, 24, help="Polygone et étoile."),
                param(
                    "inner",
                    "Creux",
                    45.0,
                    5,
                    100,
                    1,
                    "%",
                    "Étoile : rayon des creux ; rectangle : hauteur.",
                ),
                param("angle", "Rotation", 0.0, -180, 180, 1, "°"),
                param("rings", "Copies vers le centre", 1, 1, 200),
            ],
            _shape,
        ),
        Effect(
            "zones",
            "Zones d'un gris",
            "Formes",
            "Les contours des zones plus sombres qu'un seuil : taches de bruit, zones de l'image. "
            "Leur surface sert de masque.",
            [
                *FIELD,
                param("threshold", "Seuil", 45.0, 1, 99, 1, "%"),
                param("smooth", "Lissage", 1.0, 0, 10, 0.5, "mm"),
                param(
                    "rings",
                    "Contours",
                    1,
                    0,
                    40,
                    help="Plusieurs contours emboîtés ; 0 : aucun trait.",
                ),
                _margin(),
            ],
            _zones,
        ),
        Effect(
            "pattern",
            "Trame",
            "Formes",
            "Un motif régulier sur toute la feuille : lignes, grille, cercles, spirale, rayons, "
            "zigzags, vagues, hexagones, damier. Deux trames superposées font un moiré.",
            [
                param("kind", "Motif", 1, choices=PATTERNS),
                param("spacing", "Pas", 4.0, 0.3, 50, 0.1, "mm"),
                param("angle", "Angle", 0.0, -180, 180, 1, "°"),
                *_centre(),
                param("amplitude", "Amplitude", 2.0, 0, 30, 0.1, "mm", "Zigzag et vagues."),
                param("period", "Période", 10.0, 0.5, 100, 0.5, "mm", "Zigzag et vagues."),
                _margin(),
            ],
            _pattern,
        ),
        Effect(
            "spirograph",
            "Spirographe",
            "Formes",
            "La courbe d'une roue dentée qui roule dans un anneau ou autour.",
            [
                param("kind", "Roue", 1, choices=SPIRO),
                param("ring", "Dents de l'anneau", 96, 10, 200),
                param("wheel", "Dents de la roue", 41, 2, 199),
                param(
                    "pen",
                    "Position du stylo",
                    0.8,
                    0,
                    2,
                    0.01,
                    help="Distance du trou au centre de la roue.",
                ),
                param("size", "Taille", 170.0, 10, 600, 1, "mm"),
                *_centre(),
                param("copies", "Copies tournées", 1, 1, 24),
                param("angle", "Rotation", 0.0, -180, 180, 1, "°"),
            ],
            _spirograph,
        ),
        Effect(
            "maze",
            "Labyrinthe",
            "Formes",
            "Un labyrinthe parfait : un seul chemin entre deux cases.",
            [
                param("cell", "Case", 6.0, 1, 40, 0.5, "mm"),
                param(
                    "straight",
                    "Couloirs droits",
                    0.3,
                    0,
                    0.95,
                    0.05,
                    help="Plus haut : de longs couloirs.",
                ),
                _margin(),
            ],
            _maze,
        ),
        Effect(
            "text",
            "Texte",
            "Texte",
            "Un texte en polices d'un seul trait. Les polices marquées « accents » les dessinent ; "
            "les autres les omettent.",
            [
                param("text", "Texte", "OG-coder", help="Plusieurs lignes possibles."),
                param("font", "Police", 1, choices=FONT_LABELS),
                param("size", "Taille", 30.0, 1, 400, 0.5, "mm"),
                *_centre(),
                param("align", "Alignement", 2, choices=ALIGN),
                param(
                    "width",
                    "Largeur",
                    0.0,
                    0,
                    600,
                    1,
                    "mm",
                    "Coupe les lignes à cette largeur ; 0 : jamais.",
                ),
                param("leading", "Interligne", 1.2, 0.5, 4, 0.05),
                param("tracking", "Espacement", 0.0, -5, 30, 0.1, "mm"),
                param("angle", "Rotation", 0.0, -180, 180, 1, "°"),
            ],
            _text,
        ),
        Effect(
            "text_path",
            "Texte sur un chemin",
            "Texte",
            "Un texte qui suit une spirale, des cercles ou des vagues, répété pour remplir.",
            [
                param("text", "Texte", _TEXT + " · "),
                param("font", "Police", 1, choices=FONT_LABELS),
                param("size", "Taille", 5.0, 0.5, 100, 0.5, "mm"),
                param("path", "Chemin", 1, choices=PATHS),
                param("spacing", "Écart des tours", 7.0, 1, 100, 0.5, "mm"),
                param(
                    "reach",
                    "Étendue",
                    0.0,
                    0,
                    600,
                    1,
                    "mm",
                    "Rayon de la spirale ou des cercles ; 0 : la feuille.",
                ),
                *_centre(),
                param("tracking", "Espacement", 0.3, -5, 30, 0.1, "mm"),
                param("repeat", "Répéter le texte", True),
                _margin(),
            ],
            _text_path,
        ),
        Effect(
            "glyphs",
            "Mosaïque de caractères",
            "Texte",
            "Une case, un caractère : pavage carré, en briques, hexagonal ou en cercles ; "
            "caractères au hasard, dans l'ordre ou selon le gris, tournés ou non. "
            "« /\\ » donne un labyrinthe.",
            [
                param("chars", "Caractères", "/\\"),
                param("font", "Police", 1, choices=FONT_LABELS),
                param("cell", "Case", 6.0, 1, 60, 0.5, "mm"),
                param("scale", "Taille du caractère", 100.0, 10, 400, 5, "%"),
                param(
                    "fit",
                    "Étirer à la case",
                    True,
                    help="Chaque caractère remplit sa case : « /\\ » se touchent.",
                ),
                param("tiling", "Pavage", 1, choices=TILINGS),
                param("pick", "Choix du caractère", 1, choices=PICKS),
                param("turn", "Rotation", 1, choices=TURNS),
                param(
                    "size_by_gray",
                    "Taille selon le gris",
                    0.0,
                    0,
                    1,
                    0.05,
                    help="1 : rien dans les blancs.",
                ),
                *FIELD,
                _margin(),
            ],
            _glyphs,
        ),
        Effect(
            "ascii",
            "Art ASCII",
            "Texte",
            "L'image (ou un gris calculé) en caractères : chaque case prend le caractère "
            "de la rampe "
            "qui a son gris, du plus clair au plus sombre.",
            [
                param("chars", "Rampe", " .:-=+*#%@", help="Du plus clair au plus sombre."),
                param("font", "Police", 1, choices=FONT_LABELS),
                param("cell", "Case", 3.0, 1, 30, 0.25, "mm"),
                param("scale", "Taille du caractère", 130.0, 10, 400, 5, "%"),
                param("fit", "Étirer à la case", False),
                param("tiling", "Pavage", 1, choices=TILINGS),
                param("pick", "Choix du caractère", 3, choices=PICKS),
                param("turn", "Rotation", 1, choices=TURNS),
                param("size_by_gray", "Taille selon le gris", 0.0, 0, 1, 0.05),
                *FIELD_IMAGE,
                _margin(),
            ],
            _glyphs,
        ),
        Effect(
            "text_wall",
            "Portrait typographique",
            "Texte",
            "Un texte en lignes sur toute la feuille, ses lettres plus grandes et plus grasses "
            "dans "
            "les sombres de l'image (ou d'un gris calculé).",
            [
                param("text", "Texte", _TEXT + " · "),
                param("font", "Police", 1, choices=FONT_LABELS),
                param("size", "Taille", 5.0, 0.5, 60, 0.25, "mm"),
                param("leading", "Interligne", 1.0, 0.5, 3, 0.05),
                param("tracking", "Espacement", 0.2, -3, 20, 0.1, "mm"),
                param("size_by_gray", "Taille selon le gris", 0.7, 0, 0.95, 0.05),
                param(
                    "bold",
                    "Gras dans les sombres",
                    2,
                    0,
                    6,
                    help="Traits doublés dans les sombres.",
                ),
                *FIELD_IMAGE,
                _margin(),
            ],
            _text_wall,
        ),
        Effect(
            "reaction",
            "Réaction-diffusion",
            "Simulations",
            "Deux produits qui diffusent et réagissent (Gray-Scott) : corail, labyrinthe, taches, "
            "comme sur un pelage. Sa surface sert de masque.",
            [
                param("kind", "Motif", 1, choices=REACTIONS),
                param(
                    "cell",
                    "Échelle",
                    1.0,
                    0.4,
                    4,
                    0.05,
                    "mm",
                    "Taille d'une case de la simulation.",
                ),
                param("iterations", "Itérations", 6000, 200, 40000, 100),
                param("start", "Départ", 1, choices=STARTS),
                param(
                    "dark_kind",
                    "Motif des sombres",
                    1,
                    choices=["Le même", *REACTIONS],
                    help="Un autre motif là où le gris suivi est sombre, mêlé au premier "
                    "dans les gris moyens : un visage en labyrinthe aux yeux en taches.",
                ),
                *_style_params(1, with_outline=True),
                *FIELD_IMAGE,
                _margin(),
            ],
            _reaction,
        ),
        Effect(
            "growth",
            "Croissance différentielle",
            "Simulations",
            "Une courbe fermée qui pousse et se plisse sans jamais se croiser, comme un chou ou "
            "un corail. Les anneaux montrent les étapes de la croissance.",
            [
                param("start", "Départ", 1, choices=GROWTH_STARTS),
                param("count", "Cercles", 5, 1, 40, help="Départ « plusieurs cercles »."),
                param("start_size", "Rayon de départ", 10.0, 1, 100, 0.5, "mm"),
                *_centre(),
                param("spacing", "Écart", 2.0, 0.5, 10, 0.1, "mm", "Distance entre deux plis."),
                param("iterations", "Itérations", 1500, 10, 10000, 10),
                param("rate", "Vitesse de pousse", 0.01, 0.001, 0.05, 0.001),
                param(
                    "nodes",
                    "Points max",
                    30000,
                    500,
                    200000,
                    500,
                    help="La croissance s'arrête à ce nombre de points.",
                ),
                param(
                    "rings",
                    "Étapes tracées",
                    1,
                    1,
                    60,
                    help="Plusieurs étapes de la croissance, superposées.",
                ),
                _margin(),
            ],
            _growth,
        ),
        Effect(
            "attractor",
            "Attracteur étrange",
            "Chaos",
            "Des millions de points d'une orbite chaotique, leur densité tracée par une technique.",
            [
                param("kind", "Famille", 1, choices=ATTRACTORS),
                param(
                    "shape", "Forme", 1, 1, 999, help="Change les coefficients, comme la graine."
                ),
                param("points", "Points", 4.0, 0.2, 40, 0.2, "M"),
                param(
                    "gamma",
                    "Gamma",
                    0.8,
                    0.1,
                    3,
                    0.05,
                    help="Plus bas : les traînées faibles ressortent.",
                ),
                *_style_params(3),
                _margin(),
            ],
            _attractor,
        ),
        Effect(
            "veins",
            "Ramifications",
            "Simulations",
            "Des branches qui poussent vers des sources et les mangent "
            "(colonisation de l'espace) : "
            "nervures, racines, éclairs, coraux.",
            [
                param("sources", "Sources", 2500, 50, 30000, 50),
                param("spread", "Répartition", 1, choices=SPREADS),
                param("roots", "Racines", 1, choices=ROOTS),
                param("root_count", "Nombre de racines", 3, 1, 40),
                param("step", "Pas", 1.5, 0.3, 10, 0.1, "mm"),
                param("influence", "Portée", 25.0, 2, 200, 1, "mm"),
                param("kill", "Absorption", 3.0, 0.5, 30, 0.5, "mm"),
                param("iterations", "Itérations", 600, 10, 5000, 10),
                param("thick", "Troncs épais", True, help="Traits doublés près des racines."),
                *FIELD_IMAGE,
                _margin(),
            ],
            _veins,
        ),
        Effect(
            "packing",
            "Empilement de cercles",
            "Pavages",
            "Des cercles serrés qui ne se touchent pas, remplis d'anneaux, d'une spirale "
            "ou de hachures.",
            [
                param("r_min", "Rayon min", 1.0, 0.2, 50, 0.1, "mm"),
                param("r_max", "Rayon max", 25.0, 0.5, 200, 0.5, "mm"),
                param("tries", "Essais", 40000, 100, 1000000, 100),
                param("gap", "Écart", 0.8, 0, 20, 0.1, "mm"),
                param("fill", "Remplissage", 2, choices=FILLS),
                param("fill_spacing", "Pas du remplissage", 1.5, 0.3, 20, 0.1, "mm"),
                param("size_by_gray", "Petits dans les sombres", 0.0, 0, 1, 0.05),
                *FIELD,
                _margin(),
            ],
            _packing,
        ),
        Effect(
            "subdivision",
            "Subdivision",
            "Pavages",
            "Le cadre coupé en deux, et encore, en rectangles remplis de hachures ou de carrés ; "
            "plus fin dans les sombres si on le demande.",
            [
                param("depth", "Profondeur", 8, 1, 16),
                param("chance", "Chance de couper", 0.75, 0, 1, 0.05),
                param("min_size", "Taille min", 6.0, 1, 100, 0.5, "mm"),
                param("jitter", "Coupe décalée", 0.25, 0, 0.45, 0.01),
                param("gap", "Écart", 1.5, 0, 20, 0.1, "mm"),
                param("fill", "Remplissage", 3, choices=SUB_FILLS),
                param("fill_spacing", "Pas du remplissage", 1.5, 0.3, 20, 0.1, "mm"),
                param("by_gray", "Plus fin dans les sombres", False),
                *FIELD_IMAGE,
                _margin(),
            ],
            _subdivision,
        ),
        Effect(
            "grid",
            "Grilles",
            "Pavages",
            "Une grille de motifs : carrés qui se dérèglent vers le bas, arcs tournants, "
            "quarts de cercle, cubes et rubans isométriques, maillage qui pulse depuis son "
            "centre, surface en vagues. Les pleins sont hachurés.",
            [
                param("kind", "Grille", 1, choices=GRIDS),
                param("cell", "Case", 10.0, 2, 80, 0.5, "mm"),
                param(
                    "chaos",
                    "Désordre",
                    0.5,
                    0,
                    1,
                    0.05,
                    help="Carrés : dérèglement de la dernière rangée ; arcs : part tournée "
                    "au hasard ; quarts et cubes : cases vides ; rubans : triangles clairs "
                    "tracés ; maillage et surface : part de bruit.",
                ),
                param("fill", "Pas des hachures", 1.0, 0.3, 10, 0.1, "mm"),
                param(
                    "amplitude",
                    "Amplitude",
                    8.0,
                    0,
                    60,
                    0.5,
                    "mm",
                    "Maillage pulsé et surface en vagues.",
                ),
                _margin(),
            ],
            draw_grid,
        ),
        Effect(
            "slices",
            "Tranches",
            "Champs",
            "La feuille coupée en cellules, en bandes ou en rayons ; dans chaque tranche, "
            "le même gris (l'image jointe ou un motif) tracé par une autre technique tirée "
            "au hasard, et sur un autre stylo si on le demande.",
            [
                param("cut", "Découpe", 1, choices=CUTS),
                param("count", "Tranches", 9, 2, 60),
                param("angle", "Angle", 20.0, -180, 180, 1, "°", "Bandes et rayons."),
                param("density", "Densité", 1.0, 0.3, 3, 0.05, help="Plus haut : plus de traits."),
                param(
                    "pens",
                    "Stylos",
                    1,
                    1,
                    6,
                    help="Chaque tranche sur un calque tiré au hasard parmi ce nombre : "
                    "une encre au hasard par tranche.",
                ),
                param("outline", "Tracer les bords", True),
                *FIELD_IMAGE,
                _margin(),
            ],
            draw_slices,
        ),
        Effect(
            "field",
            "Gris tracé",
            "Champs",
            "Un gris (l'image, du bruit, des anneaux, des cellules...) tracé dans une zone par "
            "une ou plusieurs techniques des tracés : hachures, flux, pointillisme, courbes de "
            "niveau... Sa surface, pour les masques, est sa zone.",
            [*FIELD, _margin()],
            _field,
        ),
        *CHAOS,
        *CURVES,
        *NATURE,
        MOTIF,
        *TEXTILES,
        *WIRES,
        SOLID,
    ]
}


def effect_specs() -> list[EffectSpec]:
    return [e.spec for e in EFFECTS.values()]


def values(effect: Effect, given: dict[str, ParamValue]) -> dict[str, ParamValue]:
    from .generators import clamp_values

    return clamp_values(effect.params, given)


# the settings of a quick run of each costly effect (the warm-up, the tests): a small share
# of its work, enough to compile its kernels and show where it draws
QUICK: dict[str, dict[str, ParamValue]] = {
    "reaction": {"iterations": 10},
    "growth": {"iterations": 10},
    "attractor": {"points": 0.2},
    "packing": {"tries": 100},
    **CHAOS_QUICK,
    **CURVES_QUICK,
    **NATURE_QUICK,
    **WIRES_QUICK,
    **SOLID_QUICK,
}


def warm_up() -> None:
    """The kernels of the simulations compile on first use (seconds): run each effect once
    on a small sheet, ahead of the first composition."""
    for effect in EFFECTS.values():
        given = QUICK.get(effect.id, {})
        effect.draw(Sheet(60, 40), values(effect, given), np.random.default_rng(1))
