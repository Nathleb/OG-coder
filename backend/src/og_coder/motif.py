"""The pattern composer (CMP-12): a tile made of elements the user sets one by one (bands,
shapes, each with its ink, its place, its fill and the tiles it is on), repeated over the
sheet. A tartan or a patchwork is a list of elements to start from, not an effect of its own."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
import shapely
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from shapely.geometry.base import BaseGeometry

from .effect_kit import Effect, Frame, P, clip_box, frame_of, margin_param
from .model import Line
from .sketch import Sheet, param
from .textiles import _threads

MAX_ELEMENTS = 60
MAX_COPIES = 40_000  # of all the elements together: a tile of 2 mm on a whole sheet
INKS = 24  # an ink is an output layer: as many as a sheet has pens (compose.MAX_PEN)

Shape = Literal[
    "band_v",
    "band_h",
    "rect",
    "round",
    "ellipse",
    "diamond",
    "triangle",
    "hexagon",
    "star",
    "flower",
    "cross",
    "heart",
]
Fill = Literal["none", "hatch", "cross", "weave", "nested", "thread"]
On = Literal["all", "even", "odd", "random"]


class Element(BaseModel):
    """One element of a tile. Places and sizes are in % of the tile, so that they follow it."""

    model_config = ConfigDict(allow_inf_nan=False)
    shape: Shape = "round"
    ink: int = Field(1, ge=1, le=INKS)
    x: float = Field(50, ge=-100, le=200)
    y: float = Field(50, ge=-100, le=200)
    w: float = Field(50, ge=0.5, le=300)
    h: float = Field(50, ge=0.5, le=300)
    angle: float = Field(0, ge=-360, le=360)
    fill: Fill = "none"
    pitch: float = Field(1.0, ge=0.2, le=50, description="mm between two lines of the fill")
    fill_angle: float = Field(0, ge=-360, le=360)
    outline: bool = True
    on: On = "all"
    covers: bool = Field(False, description="hides the elements drawn before it")


_ELEMENTS = TypeAdapter(list[Element])


def elements_of(text: str) -> list[Element]:
    try:
        found = _ELEMENTS.validate_json(text or "[]")
    except ValueError as exc:
        raise ValueError("motif illisible") from exc
    return found[:MAX_ELEMENTS]


def _unit(shape: Shape) -> Line:
    """The outline of a shape in a square of side 2 about 0, closed."""
    t = np.linspace(0, 2 * math.pi, 73)
    if shape == "ellipse":
        return np.asarray(np.exp(1j * t))
    if shape == "round":  # a squircle: soft corners whatever the proportions
        c, s = np.cos(t), np.sin(t)
        return np.asarray(np.sign(c) * np.abs(c) ** 0.45 + 1j * np.sign(s) * np.abs(s) ** 0.45)
    if shape == "diamond":
        pts = [-1j, 1, 1j, -1]
    elif shape == "triangle":
        pts = [-1j, 1 + 1j, -1 + 1j]
    elif shape == "hexagon":
        pts = [-1 + 0j, -0.5 - 1j, 0.5 - 1j, 1 + 0j, 0.5 + 1j, -0.5 + 1j]
    elif shape == "star":
        pts = [
            (1 if k % 2 == 0 else 0.4) * np.exp(1j * (math.pi * k / 5 - math.pi / 2))
            for k in range(10)
        ]
    elif shape == "cross":
        a = 0.34
        quarter = [-a - 1j, a - 1j, a - a * 1j]
        pts = [q * 1j**k for k in range(4) for q in quarter]
    elif shape == "flower":
        side = np.linspace(0, 1, 13)
        petal = side + 1j * 0.27 * np.sin(math.pi * side**0.8)
        petal = np.concatenate([petal.conj(), petal[::-1]])
        return np.concatenate([petal * 1j**k for k in range(4)])
    elif shape == "heart":
        x = 16 * np.sin(t) ** 3
        y = -(13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t))
        return np.asarray(x / 16 + 1j * (y - 2.5) / 14.5)
    else:
        pts = [-1 - 1j, 1 - 1j, 1 + 1j, -1 + 1j]
    ring = np.array(pts, dtype=np.complex128)
    return np.append(ring, ring[:1])


def _xy(z: np.ndarray) -> np.ndarray:
    return np.column_stack([z.real, z.imag])


def _polygon(ring: Line) -> BaseGeometry:
    poly: BaseGeometry = shapely.Polygon(_xy(ring))
    return poly if poly.is_valid else shapely.make_valid(poly)


def _rows(poly: BaseGeometry, pitch: float, angle: float, woven: bool) -> list[Line]:
    """Rows across a shape, back and forth in one stroke as far as the shape lets them be
    joined inside it. `woven`: each row waves against the next, the eyes of a canvas."""
    turn = np.exp(1j * math.radians(angle))
    flat = shapely.transform(poly, lambda q: _xy((q @ np.array([1, 1j])) / turn))
    x0, y0, x1, y1 = flat.bounds
    count = max(1, round((y1 - y0) / pitch))
    step = (y1 - y0) / count
    room = shapely.buffer(flat, 0.02 * pitch)
    shapely.prepare(room)
    out: list[Line] = []
    last: Line | None = None
    for k in range(count):
        y = y0 + (k + 0.5) * step
        if woven:
            x = np.linspace(x0, x1, max(3, int((x1 - x0) / (step * 0.25))))
            # only where the shape is at this height: a slanted band is far wider than its rows
            near = shapely.clip_by_rect(flat, x0, y - step, x1, y + step).bounds
            x = x[(x >= near[0] - step) & (x <= near[2] + step)]
            row = x + 1j * (y + 0.42 * step * np.cos(math.pi * x / step) * (-1) ** k)
        else:
            row = np.array([x0 + 1j * y, x1 + 1j * y])
        cut = shapely.intersection(shapely.LineString(_xy(row)), flat)
        parts = [
            shapely.get_coordinates(g) @ np.array([1, 1j])
            for g in shapely.get_parts(cut)
            if isinstance(g, shapely.LineString) and g.length > 1e-6
        ]
        for part in parts:
            part = part if part[0].real <= part[-1].real else part[::-1]
            if len(parts) == 1 and last is not None:
                back = part[::-1] if last[-1].real > last[0].real else part
                link = shapely.LineString(_xy(np.array([last[-1], back[0]])))
                if shapely.covers(room, link):
                    out[-1] = np.concatenate([out[-1], back])
                    last = back
                    continue
            out.append(part)
            last = part if len(parts) == 1 else None
        if len(parts) != 1:
            last = None
    return [ln * turn for ln in out]


def _filled(ring: Line, e: Element) -> list[Line]:
    """The lines of one element about its own centre, mm."""
    out = [ring] if e.outline else []
    if e.fill == "none":
        return out
    poly = _polygon(ring)
    inner = shapely.buffer(poly, -0.5 * e.pitch) if e.outline else poly
    if inner.is_empty:
        return out
    if e.fill == "nested":
        while not inner.is_empty and len(out) < 500:
            inner = shapely.buffer(poly, -e.pitch * (len(out) if e.outline else len(out) + 0.5))
            for g in shapely.get_parts(inner):
                if isinstance(g, shapely.Polygon) and not g.is_empty:
                    out.append(shapely.get_coordinates(g.exterior) @ np.array([1, 1j]))
        return out
    angle = e.fill_angle + (45 if e.fill == "thread" else 0)
    out += _rows(inner, e.pitch, angle, e.fill == "weave")
    if e.fill == "cross":
        out += _rows(inner, e.pitch, angle + 90, False)
    return out


def _band(e: Element, area: Frame, origin: complex, tile: complex, k: int) -> list[Line]:
    """One band across the whole area, in its k-th column or row of tiles."""
    x0, y0, x1, y1 = area
    upright = e.shape == "band_v"
    size, at, wide = (
        (tile.real, origin.real, e.w * tile.real / 100)
        if upright
        else (tile.imag, origin.imag, e.h * tile.imag / 100)
    )
    middle = at + (k + (e.x if upright else e.y) / 100) * size
    low = max(middle - wide / 2, x0 if upright else y0)
    high = min(middle + wide / 2, x1 if upright else y1)
    if high - low < 1e-6:
        return []
    box = (low, y0, high, y1) if upright else (x0, low, x1, high)
    if e.fill == "thread":
        # warp and weft take turns along the same diagonals: two inks mix where they cross
        thread = _threads(box, 2 * e.pitch * math.sqrt(2), 0.0 if upright else 0.5)
        out = [] if thread is None else [thread]
        if e.outline:
            out.append(_box_ring(box))
        return out
    ring = _box_ring(box)
    centre = complex((box[0] + box[2]) / 2, (box[1] + box[3]) / 2)
    return [ln + centre for ln in _filled(ring - centre, e)]


def _box_ring(box: Frame) -> Line:
    x0, y0, x1, y1 = box
    return np.array([x0 + 1j * y0, x1 + 1j * y0, x1 + 1j * y1, x0 + 1j * y1, x0 + 1j * y0])


LATTICES = ["Grille", "Briques", "Colonnes décalées", "En miroir", "Quarts de tour"]


@dataclass(frozen=True)
class _Place:
    """Where one copy of an element goes: its place in the tile, mirrored or turned with it."""

    lattice: int
    i: int
    j: int
    centre: complex
    at: complex

    def __call__(self, z: np.ndarray) -> Line:
        z = z + self.at
        if self.lattice == 4:
            z = z.real * (-1) ** (self.i % 2) + 1j * z.imag * (-1) ** (self.j % 2)
        if self.lattice == 5:
            z = z * 1j ** ((self.i + 2 * (self.j % 2)) % 4)
        return np.asarray(z + self.centre)


def _hide(lines: list[Line], covers: list[BaseGeometry]) -> list[Line]:
    """The lines outside the covers. Each is cut by the covers it meets only: by all of them
    together, a sheet of small copies took ten seconds."""
    if not lines:
        return lines
    geoms = np.array([shapely.LineString(_xy(ln)) for ln in lines])
    met: dict[int, list[int]] = {}
    pairs = shapely.STRtree(covers).query(geoms, predicate="intersects")
    for line, cover in pairs.T.tolist():
        met.setdefault(line, []).append(cover)
    out = [ln for k, ln in enumerate(lines) if k not in met]
    unions: dict[tuple[int, ...], BaseGeometry] = {}  # the lines of one copy meet the same ones
    over = []
    for found in met.values():
        key = tuple(sorted(found))
        if key not in unions:
            unions[key] = shapely.union_all([covers[c] for c in key])
        over.append(unions[key])
    cut = shapely.difference(geoms[list(met)], np.array(over))
    for part in shapely.get_parts(shapely.get_parts(cut)):
        if isinstance(part, shapely.LineString) and part.length > 1e-6:
            out.append(shapely.get_coordinates(part) @ np.array([1, 1j]))
    return out


def _motif(sheet: Sheet, p: P, rng: np.random.Generator) -> None:
    frame = frame_of(sheet, float(p["margin"]))
    x0, y0, x1, y1 = frame
    elements = elements_of(str(p["elements"]))
    tile = complex(float(p["tile_w"]), float(p["tile_h"]))
    turn = np.exp(1j * math.radians(float(p["rotation"])))
    middle = complex((x0 + x1) / 2, (y0 + y1) / 2)
    # the pattern is laid about the middle, on what the sheet can show once it is turned
    w, h = x1 - x0, y1 - y0
    c, s = abs(turn.real), abs(turn.imag)
    half = complex(w * c + h * s, w * s + h * c) / 2
    area = (-half.real, -half.imag, half.real, half.imag)
    cols, rows = math.ceil(half.real / tile.real) + 1, math.ceil(half.imag / tile.imag) + 1
    copies = 4 * cols * rows * len(elements)
    if copies > MAX_COPIES:
        raise ValueError(f"{copies} éléments à tracer : agrandissez la tuile")
    origin = -tile / 2  # a tile in the middle
    lattice = int(p["lattice"])
    drawn: list[tuple[int, list[Line]]] = []
    for e in elements:
        lines: list[Line] = []
        cover: list[BaseGeometry] = []
        if e.shape in ("band_v", "band_h"):
            n = cols if e.shape == "band_v" else rows
            for k in range(-n, n + 1):
                if not _is_on(e, k, rng):
                    continue
                mine = _band(e, area, origin, tile, k)
                lines += mine
                if e.covers and mine:
                    pts = np.concatenate(mine)
                    box = (pts.real.min(), pts.imag.min(), pts.real.max(), pts.imag.max())
                    cover.append(shapely.box(*box))
        else:
            unit = _unit(e.shape)
            scale = complex(e.w * tile.real, e.h * tile.imag) / 200
            ring = (unit.real * scale.real + 1j * unit.imag * scale.imag) * np.exp(
                1j * math.radians(e.angle)
            )
            template = _filled(ring, e)
            at = complex((e.x / 100 - 0.5) * tile.real, (e.y / 100 - 0.5) * tile.imag)
            for j in range(-rows, rows + 1):
                for i in range(-cols, cols + 1):
                    if not _is_on(e, i + j, rng):
                        continue
                    centre = complex(i * tile.real, j * tile.imag)
                    if lattice == 2 and j % 2:
                        centre += tile.real / 2
                    if lattice == 3 and i % 2:
                        centre += 1j * tile.imag / 2

                    put = _Place(lattice, i, j, centre, at)
                    lines += [put(ln) for ln in template]
                    if e.covers:
                        cover.append(_polygon(put(ring)))
        if cover:
            drawn = [(ink, _hide(below, cover)) for ink, below in drawn]
        drawn.append((e.ink, lines))
    for ink, lines in drawn:
        sheet.layer(ink, name=f"Encre {ink}")
        sheet.lines(clip_box([ln * turn + middle for ln in lines], frame))


def _is_on(e: Element, k: int, rng: np.random.Generator) -> bool:
    if e.on == "random":
        return bool(rng.random() < 0.5)
    return e.on == "all" or (k % 2 == 0) == (e.on == "even")


def _starting() -> str:
    """What a new composed pattern shows: two patches in a checkerboard and a flower."""
    tile = [
        Element(shape="round", ink=1, w=94, h=94, fill="weave", pitch=1.2, on="even"),
        Element(shape="round", ink=2, w=94, h=94, fill="weave", pitch=1.2, on="odd", fill_angle=90),
        Element(shape="flower", ink=3, x=100, y=100, w=56, h=56, fill="nested", covers=True),
    ]
    return json.dumps([e.model_dump() for e in tile])


MOTIF = Effect(
    "motif",
    "Motif composé",
    "Textile",
    "Votre propre motif : une tuile faite de bandes et de formes, chacune avec son encre, sa "
    "place et son remplissage, répétée sur la feuille.",
    [
        param("elements", "Éléments", _starting(), editor="motif"),
        param("tile_w", "Largeur de la tuile", 20.0, 2, 300, 0.5, "mm"),
        param("tile_h", "Hauteur de la tuile", 20.0, 2, 300, 0.5, "mm"),
        param(
            "lattice",
            "Répétition",
            1,
            choices=LATTICES,
            help="Pour les formes ; une bande traverse toujours toute la feuille.",
        ),
        param("rotation", "Rotation du motif", 0.0, -180, 180, 1, "°"),
        margin_param(),
    ],
    _motif,
    inks=True,
)
