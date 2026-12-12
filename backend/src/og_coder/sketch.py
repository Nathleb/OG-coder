"""Generative sketches (GNR-1 to GNR-5, ENT-4).

A sketch is a Python file, after vsketch: `PARAMS`, a list of `param(...)`
declared like the generator parameters, and `draw(sheet, p, rng)`, which draws
on the sheet in mm. `p` holds the parameter values, `rng` a numpy generator
seeded by the seed of the interface (GEN-2). `sheet.gray(x, y)` reads the image
given to the sketch, if any (GNR-4).

    from og_coder.sketch import noise, param

    PARAMS = [param("count", "Nombre", 20, 1, 200)]

    def draw(sheet, p, rng):
        for i in range(p["count"]):
            sheet.circle(sheet.width / 2, sheet.height / 2, 5 + 4 * i)

The files live in `Sketches/` next to the projects; the shipped gallery is
copied there and kept up to date until the user edits a copy, which is then theirs.
"""

from __future__ import annotations

import hashlib
import json
import traceback
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel

from .folders import projects_dir, slugify
from .generators import ParamSpec, ParamValue, clamp_values
from .model import Drawing, Layer, Line

SKETCH_DIR = "Sketches"
GALLERY_MANIFEST = ".galerie.json"  # sha1 of the gallery version last copied, per file
# the gallery as shipped before the manifest existed: a copy still equal to it was never edited
FIRST_GALLERY = {
    "cercles_perturbes.py": "7a8581a334d5e0d6838506da7e1d183ba8c0dcc2",
    "champ_de_flux.py": "f28f5b0701b99a336f92b6a34d469dc3b8ec20cd",
    "grille_deformee.py": "19752fab84ecaa6c9c099f0bb1ce2424315b7e64",
    "spirales.py": "a5c020aea08734623afa1e1cf342dc684f73da82",
    "trame_image.py": "d8adab7ce0f71e8df3094a0b33008a4284c3b71a",
}
SEED_PARAM = "seed"
TEMPLATE = '''"""Feuille vide (ENT-4) : dessinez ici, en mm, origine en haut à gauche."""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet, noise, param

PARAMS = [
    param("count", "Nombre", 12, 1, 200, help="Nombre de cercles."),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    cx, cy = sheet.width / 2, sheet.height / 2
    for i in range(p["count"]):
        sheet.circle(cx, cy, 4 + 4 * i)
'''


def param(
    name: str,
    label: str,
    default: ParamValue,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
    unit: str = "",
    help: str = "",
) -> ParamSpec:
    """A sketch parameter (GNR-1); its type follows the default value."""
    kind = "bool" if isinstance(default, bool) else "int" if isinstance(default, int) else "float"
    return ParamSpec(
        name=name,
        label=label,
        type=kind,
        default=default,
        min=min,
        max=max,
        step=step if step is not None else (1 if kind == "int" else None),
        unit=unit,
        help=help,
    )


# --- noise -----------------------------------------------------------------------------------


def _gradients(seed: int) -> tuple[np.ndarray, np.ndarray]:
    rng = np.random.default_rng(seed)
    angles = rng.random(256) * 2 * np.pi
    return np.cos(angles), np.sin(angles)


def noise(x: Any, y: Any, seed: int = 0) -> np.ndarray:
    """2-D gradient noise in about [-1, 1], smooth at the scale of 1; vectorised."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    gx, gy = _gradients(seed)
    perm = np.random.default_rng(seed + 1).permutation(256)
    x0, y0 = np.floor(x).astype(np.int64), np.floor(y).astype(np.int64)
    fx, fy = x - x0, y - y0

    def corner(ix: np.ndarray, iy: np.ndarray, dx: np.ndarray, dy: np.ndarray) -> np.ndarray:
        h = perm[(perm[ix & 255] + iy) & 255]
        return np.asarray(gx[h] * dx + gy[h] * dy)

    def fade(t: np.ndarray) -> np.ndarray:
        return np.asarray(t * t * t * (t * (t * 6 - 15) + 10))

    u, v = fade(fx), fade(fy)
    n00 = corner(x0, y0, fx, fy)
    n10 = corner(x0 + 1, y0, fx - 1, fy)
    n01 = corner(x0, y0 + 1, fx, fy - 1)
    n11 = corner(x0 + 1, y0 + 1, fx - 1, fy - 1)
    top = n00 + u * (n10 - n00)
    bottom = n01 + u * (n11 - n01)
    return np.asarray((top + v * (bottom - top)) * np.sqrt(2))


# --- the sheet -------------------------------------------------------------------------------


def _as_line(points: Any) -> Line:
    arr = np.asarray(points)
    if np.iscomplexobj(arr):
        return arr.astype(np.complex128).ravel()
    arr = arr.astype(np.float64).reshape(-1, 2)
    return arr[:, 0] + 1j * arr[:, 1]


@dataclass
class Sheet:
    """What a sketch draws on: mm, origin top-left, Y down."""

    width: float
    height: float
    _gray: np.ndarray | None = None  # GNR-4: grey image, 0 is black
    _image_rect: tuple[float, float, float, float] | None = None  # where it lies, mm
    _layers: dict[int, list[Line]] = field(default_factory=dict)
    _current: int = 1

    @property
    def has_image(self) -> bool:
        return self._gray is not None

    def layer(self, index: int) -> None:
        """Lines drawn from now on go to this layer (1, 2, ...)."""
        self._current = int(index)

    def line(self, points: Any) -> None:
        """A polyline: complex array, (N, 2) array or list of (x, y), in mm."""
        ln = _as_line(points)
        if len(ln) >= 2 and np.isfinite(ln).all():
            self._layers.setdefault(self._current, []).append(ln)

    def lines(self, many: Iterable[Any]) -> None:
        for points in many:
            self.line(points)

    def polygon(self, points: Any) -> None:
        ln = _as_line(points)
        self.line(np.append(ln, ln[:1]))

    def circle(self, cx: float, cy: float, r: float, segments: int | None = None) -> None:
        n = segments or max(16, int(2 * np.pi * abs(r) / 0.5))  # about 0.5 mm per segment
        t = np.linspace(0, 2 * np.pi, n + 1)
        self.line(cx + r * np.cos(t) + 1j * (cy + r * np.sin(t)))

    def rect(self, x: float, y: float, w: float, h: float) -> None:
        self.polygon([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])

    def gray(self, x: Any, y: Any) -> np.ndarray:
        """GNR-4: grey of the image at (x, y) mm, 0 black to 1 white; 1 outside or without."""
        x = np.asarray(x, dtype=np.float64)
        y = np.asarray(y, dtype=np.float64)
        if self._gray is None or self._image_rect is None:
            return np.ones(np.broadcast(x, y).shape)
        x0, y0, x1, y1 = self._image_rect
        h, w = self._gray.shape
        col = np.floor((x - x0) / (x1 - x0) * w).astype(np.int64)
        row = np.floor((y - y0) / (y1 - y0) * h).astype(np.int64)
        inside = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        out = np.ones(np.broadcast(col, row).shape)
        out[inside] = self._gray[row[inside], col[inside]]
        return out

    def drawing(self) -> Drawing:
        return Drawing(
            [Layer(i, f"Calque {i}", lines) for i, lines in sorted(self._layers.items()) if lines]
        )


# --- loading and running ---------------------------------------------------------------------


class SketchError(Exception):
    """A sketch that does not load or fails while drawing; the message names the line."""


@dataclass(frozen=True)
class LoadedSketch:
    params: list[ParamSpec]
    draw: Callable[[Sheet, dict[str, ParamValue], np.random.Generator], object]


def _error(exc: BaseException, filename: str) -> SketchError:
    frames = [f for f in traceback.extract_tb(exc.__traceback__) if f.filename == filename]
    where = f"ligne {frames[-1].lineno} : " if frames else ""
    if isinstance(exc, SyntaxError) and exc.lineno:
        where = f"ligne {exc.lineno} : "
    return SketchError(f"{where}{type(exc).__name__}: {exc}")


def load_sketch(code: str, filename: str) -> LoadedSketch:
    namespace: dict[str, Any] = {"__name__": "og_sketch", "__file__": filename}
    try:
        # the user's own file, run like any script they start themselves
        exec(compile(code, filename, "exec"), namespace)
    except Exception as exc:
        raise _error(exc, filename) from exc
    draw = namespace.get("draw")
    if not callable(draw):
        raise SketchError("Le sketch doit définir une fonction draw(sheet, p, rng).")
    params = list(namespace.get("PARAMS", []))
    if not all(isinstance(p, ParamSpec) for p in params):
        raise SketchError("PARAMS doit être une liste de param(...).")
    return LoadedSketch(params, draw)


def sketch_values(sketch: LoadedSketch, given: dict[str, ParamValue]) -> dict[str, ParamValue]:
    return clamp_values(sketch.params, given)


def run_sketch(
    sketch: LoadedSketch, given: dict[str, ParamValue], sheet: Sheet, filename: str
) -> Drawing:
    values = sketch_values(sketch, given)
    rng = np.random.default_rng(int(given.get(SEED_PARAM, 1)))
    try:
        sketch.draw(sheet, values, rng)
    except Exception as exc:
        raise _error(exc, filename) from exc
    return sheet.drawing()


def _digest(code: bytes) -> str:
    return hashlib.sha1(code).hexdigest()


def code_version(code: bytes) -> str:
    return hashlib.sha1(code).hexdigest()[:12]


# --- the folder of sketches ------------------------------------------------------------------


class SketchFile(BaseModel):
    name: str  # file name, .py
    updated: float  # mtime, s


class SketchStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or projects_dir() / SKETCH_DIR

    def _ensure(self) -> None:
        """The folder gets the shipped gallery (GNR-5) and keeps up with it: a new sketch of
        the gallery is copied, and a copy the user never edited takes the new version. An
        edited copy stays as it is, and a sketch the user deleted does not come back."""
        self.root.mkdir(parents=True, exist_ok=True)
        manifest = self.root / GALLERY_MANIFEST
        shipped: dict[str, str] = (
            json.loads(manifest.read_text("utf-8")) if manifest.exists() else {}
        )
        before = dict(shipped)
        for item in (resources.files("og_coder") / "sketches").iterdir():
            if not item.name.endswith(".py") or item.name.startswith("_"):
                continue
            code = item.read_bytes()
            digest = _digest(code)
            target = self.root / item.name
            if target.exists():
                mine = _digest(target.read_bytes())
                if mine != digest:
                    if mine != shipped.get(item.name, FIRST_GALLERY.get(item.name)):
                        continue  # edited by the user: theirs now
                    target.write_bytes(code)
            elif item.name in shipped:
                continue  # deleted by the user
            else:
                target.write_bytes(code)
            shipped[item.name] = digest
        if shipped != before:
            manifest.write_text(json.dumps(shipped, indent=1, sort_keys=True), "utf-8")

    def all(self) -> list[SketchFile]:
        self._ensure()
        files = [SketchFile(name=p.name, updated=p.stat().st_mtime) for p in self.root.glob("*.py")]
        return sorted(files, key=lambda f: f.name)

    def path(self, name: str) -> Path:
        self._ensure()
        path = (self.root / Path(name).name).resolve()
        if path.parent != self.root.resolve() or path.suffix != ".py" or not path.is_file():
            raise KeyError(name)
        return path

    def create(self, name: str, code: str = TEMPLATE) -> Path:
        """A new sketch file, its name made unique; a blank sheet by default (ENT-4)."""
        self._ensure()
        stem = slugify(Path(name).stem).replace("-", "_") or "sketch"
        path = self.root / f"{stem}.py"
        n = 1
        while path.exists():
            n += 1
            path = self.root / f"{stem}_{n}.py"
        path.write_text(code, encoding="utf-8")
        return path
