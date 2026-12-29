"""Textile effects of the composition (CMP-2): a patchwork of rounded patches with a flower
where four of them meet, and tartans woven of diagonal threads. Each ink is a layer of its
own (the pens of the effect), and each patch, flower or stripe one stroke: lifts, not
lengths, make a plot long."""

from __future__ import annotations

import math

import numpy as np

from .effect_kit import Effect, Frame, P, frame_of, margin_param
from .model import Line
from .sketch import Sheet, param

TEXTURES = ["Toile", "Rayures", "Contours emboîtés", "Aucune"]
FLOWERS = ["En diagonales", "Au hasard"]


def _rounded(half: float, radius: float) -> Line:
    """A closed square of half side `half` about 0, its corners rounded."""
    radius = min(radius, half)
    flat = half - radius
    turn = np.linspace(0, math.pi / 2, max(3, int(radius * 1.6 / 0.4)))
    corner = flat * (1 + 1j) + radius * np.exp(1j * turn)
    ring = np.concatenate([corner * 1j**k for k in range(4)])
    return np.append(ring, ring[:1])


def _rows(half: float, radius: float, spacing: float, woven: bool) -> Line:
    """The inside of that square in one stroke, row after row, back and forth. `woven`: each
    row waves against the next, and the two make the eyes of a canvas."""
    radius = min(radius, half)
    flat = half - radius
    count = max(2, round(2 * half / spacing))
    pitch = 2 * half / count
    parts = []
    for k in range(count):
        y = -half + (k + 0.5) * pitch
        over = max(abs(y) - flat, 0.0)
        reach = flat + math.sqrt(max(radius**2 - over**2, 0.0))
        if woven:
            x = np.linspace(-reach, reach, max(3, int(2 * reach / (pitch * 0.25))))
            wave = 0.42 * pitch * np.cos(math.pi * x / pitch) * (-1) ** k
            limit = half - np.abs(y)  # the first and last rows stay in the patch
            row = x + 1j * (y + np.clip(wave, -limit, limit))
        else:
            row = np.array([-reach + 1j * y, reach + 1j * y])
        parts.append(row if k % 2 == 0 else row[::-1])
    return np.concatenate(parts)


def _flower(reach: float, width: float, rings: int) -> Line:
    """Four pointed petals about 0, `rings` outlines in each, all from the centre: one stroke."""
    t = np.linspace(0, 1, 12)
    side = t + 1j * width / reach * np.sin(math.pi * t**0.8)
    petal = np.concatenate([side, side.conj()[::-1]])
    parts = [
        petal * reach * (1 - k / (rings + 0.5)) * 1j**quarter
        for quarter in range(4)
        for k in range(rings)
    ]
    return np.concatenate(parts)


def _patchwork(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = frame_of(sheet, float(p["margin"]))
    s = min(float(p["cell"]), x1 - x0, y1 - y0)
    cols, rows = int((x1 - x0) / s + 1e-6), int((y1 - y0) / s + 1e-6)
    origin = complex(x0 + (x1 - x0 - cols * s) / 2, y0 + (y1 - y0 - rows * s) / 2)
    half = s / 2 - float(p["gap"]) / 2
    half = max(half, s * 0.2)
    radius = half * float(p["round"]) / 100
    texture, spacing = int(p["texture"]), float(p["spacing"])
    patch = [_rounded(half, radius)]
    if texture in (1, 2):
        inner = max(half - spacing * 0.6, half * 0.5)
        patch.append(_rows(inner, max(radius - (half - inner), 0.0), spacing, texture == 1))
    elif texture == 3:
        inset = spacing
        while half - inset > spacing / 2:
            patch.append(_rounded(half - inset, max(radius - inset, 0.0)))
            inset += spacing
    for r in range(rows):
        for c in range(cols):
            odd = (r + c) % 2
            sheet.layer(1 + odd, name=f"Pièces {1 + odd}")
            centre = origin + s * complex(c + 0.5, r + 0.5)
            # the two inks are woven across each other: they differ with a single pen too
            sheet.lines(centre + ln * 1j**odd for ln in patch)

    rings = int(p["petals"])
    if rings == 0:
        return
    share = float(p["share"])
    order = rng.permutation(8) < round(8 * share)  # along a row, one step further each row
    # the petals fill the hollow between four patches: as long as their rounded corners
    reach = max(radius * 0.95 + float(p["gap"]) / 2, s * 0.15)
    flower = _flower(reach, reach * 0.26, rings)
    for r in range(1, rows):
        for c in range(1, cols):
            first = bool(order[(c - r) % 8]) if int(p["order"]) == 1 else rng.random() < share
            layer = 3 if first else 4
            sheet.layer(layer, name=f"Fleurs {layer - 2}")
            sheet.line(origin + s * complex(c, r) + flower)


PATCHWORK = Effect(
    "patchwork",
    "Patchwork",
    "Textile",
    "Des pièces arrondies en damier, tissées comme une toile, et une fleur à quatre pétales là "
    "où elles se rejoignent. Quatre calques : choisissez « Stylos de l'effet » pour deux "
    "encres de pièces et deux de fleurs.",
    [
        param("cell", "Pièce", 15.0, 4, 80, 0.5, "mm"),
        param("round", "Arrondi", 75.0, 0, 100, 5, "%", "100 : des disques."),
        param("gap", "Écart", 0.6, 0, 10, 0.1, "mm", "Entre deux pièces."),
        param("texture", "Texture", 1, choices=TEXTURES),
        param("spacing", "Pas de la texture", 1.2, 0.3, 10, 0.1, "mm"),
        param("petals", "Traits par pétale", 2, 0, 6, 1, help="0 : pas de fleurs."),
        param("order", "Couleurs des fleurs", 1, choices=FLOWERS),
        param("share", "Part de la première", 0.5, 0, 1, 0.05),
        margin_param(),
    ],
    _patchwork,
    inks=True,
)


# --- tartan ----------------------------------------------------------------------------------

SETTS = ["Écossais", "Vichy", "Chasse", "Fenêtres", "Au hasard"]
Sett = list[tuple[int, float]]  # stripes from one pivot to the next: ink (0: paper), width
_SETTS: list[Sett] = [
    [(3, 1), (0, 3), (2, 5), (1, 5), (2, 1), (1, 2), (2, 1), (1, 2), (2, 1), (1, 3)],
    [(1, 4), (0, 4)],
    [(1, 6), (2, 1), (1, 1), (2, 1), (1, 1), (2, 6), (3, 6), (2, 1), (3, 1), (2, 3)],
    [(0, 8), (1, 1), (0, 1), (1, 1), (0, 8), (2, 1)],
]


def _random_sett(rng: np.random.Generator) -> Sett:
    out: Sett = []
    ink = -1
    for _ in range(int(rng.integers(5, 10))):
        ink = int(rng.choice([k for k in range(4) if k != ink]))
        out.append((ink, float(rng.choice([1, 1, 2, 3, 5, 7]))))
    return out


def _stripes(
    sett: Sett, repeat: float, start: float, stop: float
) -> list[tuple[int, float, float]]:
    """The sett, then its mirror, repeated from the middle of `start`..`stop` both ways; the
    stripes of the same ink side by side are one."""
    # the two pivots are not doubled: the stripe on each is whole, its neighbours mirrored
    cycle = sett + sett[-2:0:-1]
    unit = repeat / sum(w for _, w in cycle)
    at = (start + stop) / 2 - sett[0][1] * unit / 2
    at -= math.ceil((at - start) / repeat) * repeat
    out: list[tuple[int, float, float]] = []
    k = 0
    while at < stop - 1e-9:
        ink, width = cycle[k % len(cycle)]
        a, b = max(at, start), min(at + width * unit, stop)
        if b - a > 1e-6:
            if out and out[-1][0] == ink:
                out[-1] = (ink, out[-1][1], b)
            else:
                out.append((ink, a, b))
        at += width * unit
        k += 1
    return out


def _threads(box: Frame, pitch: float, phase: float) -> Line | None:
    """The diagonals x + y = (k + phase) pitch in a box, joined along its edges: one stroke."""
    x0, y0, x1, y1 = box
    first = math.ceil((x0 + y0) / pitch - phase)
    d = (np.arange(first, math.floor((x1 + y1) / pitch - phase) + 1) + phase) * pitch
    if not len(d):
        return None
    left, right = np.maximum(x0, d - y1), np.minimum(x1, d - y0)
    low, high = left + 1j * (d - left), right + 1j * (d - right)
    ends = np.stack([low, high], axis=1)
    ends[1::2] = ends[1::2, ::-1]
    corners = [complex(x0, y0), complex(x1, y0), complex(x1, y1), complex(x0, y1)]
    out: list[complex] = []
    for pair in ends:
        if out:  # round the corner of the box, not across it
            a, b = out[-1], complex(pair[0])
            if abs(a.real - b.real) > 1e-9 and abs(a.imag - b.imag) > 1e-9:
                out.append(min(corners, key=lambda c: abs(c - a) + abs(c - b)))
        out += [complex(pair[0]), complex(pair[1])]
    return np.array(out)


def _tartan(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    x0, y0, x1, y1 = frame_of(sheet, float(p["margin"]))
    kind = int(p["sett"])
    sett = _SETTS[kind - 1] if kind <= len(_SETTS) else _random_sett(rng)
    # twill: warp and weft take turns along the diagonals, so two inks that cross mix and an
    # ink that crosses itself is twice as dense
    pitch = 2 * float(p["spacing"]) * math.sqrt(2)
    repeat = float(p["repeat"])
    warp = [(ink, (a, y0, b, y1), 0.0) for ink, a, b in _stripes(sett, repeat, x0, x1)]
    weft = [(ink, (x0, a, x1, b), 0.5) for ink, a, b in _stripes(sett, repeat, y0, y1)]
    for ink, box, phase in warp + weft:
        thread = _threads(box, pitch, phase) if ink else None
        if thread is not None:
            sheet.layer(ink, name=f"Fil {ink}")
            sheet.line(thread)


TARTAN = Effect(
    "tartan",
    "Tartan",
    "Textile",
    "Des bandes de fils en diagonale, les mêmes en long et en large : deux encres se mêlent où "
    "elles se croisent, une encre se renforce où elle se croise elle-même. Jusqu'à trois "
    "calques : choisissez « Stylos de l'effet » pour une encre par fil.",
    [
        param("sett", "Motif", 1, choices=SETTS),
        param("repeat", "Répétition", 90.0, 10, 400, 1, "mm", "Largeur d'un motif entier."),
        param("spacing", "Pas des fils", 0.8, 0.3, 6, 0.1, "mm"),
        margin_param(),
    ],
    _tartan,
    inks=True,
)

TEXTILES = [PATCHWORK, TARTAN]
