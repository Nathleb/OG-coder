"""Generative sketches (GNR-1 to GNR-5, ENT-4).

A sketch is a Python file, after vsketch: `PARAMS`, a list of `param(...)`
declared like the generator parameters, and `draw(sheet, p, rng)`, which draws
on the sheet in mm. `p` holds the parameter values, `rng` a numpy generator
seeded by the seed of the interface (GEN-2). `sheet.gray(x, y)` reads the image
given to the sketch, if any (GNR-4). `sheet.render(shade, technique, **params)` is the
shader mode: `shade(x, y)` gives a grey for every point of a grid on the sheet, and a
technique of the image steps (hatching, flow lines, stippling, ...) draws it.

    from og_coder.sketch import noise, param

    PARAMS = [param("count", "Nombre", 20, 1, 200)]

    def draw(sheet, p, rng):
        for i in range(p["count"]):
            sheet.circle(sheet.width / 2, sheet.height / 2, 5 + 4 * i)

The files live in `Sketches/` next to the projects; the shipped gallery is
copied there and kept up to date until the user edits a copy, which is then theirs.
"""

from __future__ import annotations

import ast
import hashlib
import json
import math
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
from .model import Drawing, Layer, LayerPen, Line
from .progress import INTERRUPTIONS
from .techniques import GENERATORS

SKETCH_DIR = "Sketches"
MAX_SHADER_PIXELS = 4_000_000  # grid of sheet.render: 0.15 mm steps on an A4 sheet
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
SHADER_TEMPLATE = '''"""Shader : une fonction donne le gris de chaque point, une technique le trace.

shade(x, y) reçoit des tableaux de positions en mm et rend un gris : 0 noir, 1 blanc.
sheet.render(shade, "technique", réglages...) le trace avec une technique de l'étape
Tracés : "hatching", "flow", "stipple", "tsp", "levels", "halftone", "relief", ...
"""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet, fbm, param

PARAMS = [
    param("scale", "Échelle", 60.0, 5, 400, 5, "mm", "Taille des motifs du bruit."),
    param("rings", "Anneaux", 8.0, 0, 40, 0.5, help="Nombre d'anneaux du centre au bord."),
    param("levels", "Niveaux", 12, 1, 50, help="Nombre de courbes de niveau."),
]


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    seed = int(rng.integers(1 << 30))
    cx, cy = sheet.width / 2, sheet.height / 2

    def shade(x: np.ndarray, y: np.ndarray) -> Any:
        r = np.hypot(x - cx, y - cy) / min(cx, cy)
        warp = fbm(x / p["scale"], y / p["scale"], octaves=4, seed=seed)
        return 0.5 + 0.5 * np.sin(2 * np.pi * (p["rings"] * r + warp))

    # les courbes de niveau tracent les lignes d'égal gris, comme une carte
    sheet.render(shade, "levels", step=0.5, levels=p["levels"], low=2, high=98)
'''

COMPOSITION_TEMPLATE = '''"""Composition : ce sketch ne trace rien, les couches font le dessin.

Ajoutez des couches (effets, autres sketches) dans le panneau Sketch ; ce fichier peut
aussi dessiner, il est alors une couche comme les autres.
"""

from typing import Any

import numpy as np

from og_coder.sketch import Sheet

PARAMS: list[Any] = []


def draw(sheet: Sheet, p: dict[str, Any], rng: np.random.Generator) -> None:
    pass
'''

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


def sketch_label(file: str) -> str:
    """File name to a readable title: champ_de_flux.py becomes Champ de flux."""
    words = file.removesuffix(".py").replace("_", " ")
    return words[:1].upper() + words[1:]


def sketch_title(code: str | bytes, file: str) -> str:
    """The title of a sketch: its `TITLE = "..."` constant, read from the source without
    running it (names keep their accents), else the label of its file name."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError):
        return sketch_label(file)
    for node in tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "TITLE" for t in node.targets)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
            and node.value.value.strip()
        ):
            return node.value.value.strip()
    return sketch_label(file)


def param(
    name: str,
    label: str,
    default: ParamValue,
    min: float | None = None,
    max: float | None = None,
    step: float | None = None,
    unit: str = "",
    help: str = "",
    choices: list[str] | None = None,
) -> ParamSpec:
    """A sketch parameter (GNR-1); its type follows the default value. With `choices`, an
    int parameter shows a list of names: the first is `min` (1 by default), and so on."""
    if choices:
        lo = 1 if min is None else min
        min, max, default = lo, lo + len(choices) - 1, int(default)
    kind = (
        "bool"
        if isinstance(default, bool)
        else "int"
        if isinstance(default, int)
        else "text"
        if isinstance(default, str)
        else "float"
    )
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
        choices=choices,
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


def fbm(x: Any, y: Any, octaves: int = 4, seed: int = 0, gain: float = 0.5) -> np.ndarray:
    """Fractal noise: `octaves` layers of `noise`, each twice as fine and `gain` as strong;
    about [-1, 1]. The usual ground of shaders (clouds, marble, domain warping)."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    total, amp, norm = np.zeros(np.broadcast(x, y).shape), 1.0, 0.0
    for k in range(max(1, int(octaves))):
        f = 2.0**k
        total = total + amp * noise(x * f + 17.3 * k, y * f - 9.1 * k, seed + k)
        norm += amp
        amp *= gain
    return total / norm


# styles offered by the shader sketches of the gallery: technique and settings for a density
# of 1, in pixels of a 0.5 mm grid
_STYLES: tuple[tuple[str, str, dict[str, float]], ...] = (
    ("Hachures tonales", "tonal", {"spacing": 6, "lightest": 95}),
    ("Lignes de flux", "flow", {"spacing_min": 3, "spacing_max": 12, "edges": 100, "noise": 5}),
    ("Pointillisme", "stipple", {"points": 9000, "radius": 0.9}),
    ("Ligne unique", "tsp", {"points": 6000}),
    ("Courbes de niveau", "levels", {"levels": 14, "low": 3, "high": 97}),
    ("Relief", "relief", {"spacing": 10, "amplitude": 30}),
    ("Trame de cercles", "halftone", {"cell": 14, "spiral": True}),
    ("Gribouillis", "scribble", {"points": 2500, "loop": 8, "period": 6}),
)
# how each setting follows the density: more points, or closer lines
_DENSER = {
    "points": 1,
    "levels": 1,
    "spacing": -1,
    "spacing_min": -1,
    "spacing_max": -1,
    "cell": -1,
}
STYLES = [name for name, _, _ in _STYLES]  # for param(..., choices=STYLES)
STYLE_HELP = " · ".join(f"{i} {name.lower()}" for i, name in enumerate(STYLES, start=1))


def shader_style(index: int, density: float = 1.0) -> tuple[str, dict[str, ParamValue]]:
    """The technique and settings of style `index` (1 to 8, see STYLE_HELP) at `density`."""
    _, technique, base = _STYLES[(int(index) - 1) % len(_STYLES)]
    out: dict[str, ParamValue] = {}
    for name, value in base.items():
        if isinstance(value, bool):
            out[name] = value
        else:
            out[name] = value * density ** _DENSER.get(name, 0)
    return technique, out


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
    _names: dict[int, str] = field(default_factory=dict)  # set by layer(name=...)
    _pens: dict[int, LayerPen] = field(default_factory=dict)  # set by layer(servo=, feed=)
    region: Callable[[np.ndarray], np.ndarray] | None = None  # see set_region
    solid: bool = True  # closed lines cover their inside in a mask; False for text

    @property
    def has_image(self) -> bool:
        return self._gray is not None

    def layer(
        self,
        index: int,
        *,
        name: str | None = None,
        servo: int | None = None,
        feed: float | None = None,
    ) -> None:
        """Lines drawn from now on go to this layer (1, 2, ...). `name` names it; `servo` is
        the S of the M3 that lowers the pen for it (the pen pressure on a servo machine) and
        `feed` its drawing speed in mm/min; without them, the machine profile's apply. A
        later call without them keeps what an earlier call set."""
        self._current = index = int(index)
        if name is not None:
            self._names[index] = str(name)
        if servo is not None and (servo < 0 or servo != int(servo)):
            raise ValueError(f"servo : un entier positif ou nul, pas {servo!r}")
        if feed is not None and not feed > 0:
            raise ValueError(f"feed : une vitesse positive en mm/min, pas {feed!r}")
        if servo is not None or feed is not None:
            pen = self._pens.get(index, LayerPen())
            self._pens[index] = LayerPen(
                pen.servo if servo is None else int(servo),
                pen.feed if feed is None else float(feed),
            )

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

    def render(
        self,
        shade: Callable[[np.ndarray, np.ndarray], Any],
        technique: str = "hatching",
        step: float = 0.5,
        frame: tuple[float, float, float, float] | None = None,
        **params: ParamValue,
    ) -> None:
        """Shader mode: `shade(x, y)` gives the grey (0 black, 1 white) at points in mm, on
        numpy arrays; `technique` (an id of the image techniques, see GENERATORS) draws that
        grey like an image, with its settings as keyword arguments. `step` is the size in
        mm of one pixel of the grid, `frame` the (x0, y0, x1, y1) part of the sheet drawn."""
        gen = GENERATORS.get(technique)
        if gen is None:
            raise ValueError(
                f"Technique inconnue : {technique!r}. Connues : {', '.join(GENERATORS)}"
            )
        known = {p.name for p in gen.spec.params}
        unknown = sorted(set(params) - known)
        if unknown:
            raise ValueError(
                f"Réglage inconnu pour {technique} : {', '.join(unknown)}. "
                f"Connus : {', '.join(sorted(known))}"
            )
        x0, y0, x1, y1 = frame or (0.0, 0.0, self.width, self.height)
        step = max(float(step), 0.1)
        cols, rows = max(2, int((x1 - x0) / step)), max(2, int((y1 - y0) / step))
        if cols * rows > MAX_SHADER_PIXELS:
            raise ValueError(
                f"Grille de {cols} sur {rows} points : trop fine. Augmentez step "
                f"(au moins {np.sqrt((x1 - x0) * (y1 - y0) / MAX_SHADER_PIXELS):.2f} mm)."
            )
        xs, ys = np.meshgrid(
            x0 + (np.arange(cols) + 0.5) * step, y0 + (np.arange(rows) + 0.5) * step
        )
        values = np.broadcast_to(np.asarray(shade(xs, ys), dtype=np.float64), xs.shape)
        self.render_gray(values, technique, step, (x0, y0), **params)

    def render_gray(
        self,
        values: np.ndarray,
        technique: str,
        step: float,
        origin: tuple[float, float] = (0.0, 0.0),
        **params: ParamValue,
    ) -> None:
        """A grid of greys (0 black, 1 white), one cell every `step` mm from `origin`, drawn
        by a technique of the image steps."""
        gen = GENERATORS[technique]
        gray = np.nan_to_num(np.clip(values, 0.0, 1.0), nan=1.0).astype(np.float32)
        x0, y0 = origin
        for ln in gen.generate(gray, params, mm_per_px=step):
            self.line(x0 + ln.real * step + 1j * (y0 + ln.imag * step))

    def set_region(self, inside: Callable[[np.ndarray], np.ndarray] | None) -> None:
        """What the drawing covers, for the masks of a composition: `inside(z)` says for
        complex points in mm whether they are inside. Without it, the closed lines and the
        strokes make the region."""
        self.region = inside

    def text(
        self,
        text: str,
        x: float,
        y: float,
        size: float = 10.0,
        font: str = "futural",
        align: str = "left",
        angle: float = 0.0,
        spacing: float = 0.0,
    ) -> float:
        """A line of single-stroke text: `size` mm high, from (x, y), y the middle of the
        letters; `font` an id of og_coder.glyphs.FONTS (a Hershey font of vpype, or an EMS
        font with accents such as "EMSReadability"); `align` left, center or right; `angle`
        in degrees. Returns its width in mm."""
        from .glyphs import text_line

        strokes, width = text_line(text, font, size, spacing)
        shift = {"left": 0.0, "center": -width / 2, "right": -width}.get(align, 0.0)
        rot = np.exp(1j * np.radians(angle))
        for s in strokes:
            self.line(complex(x, y) + rot * (s + shift))
        return width

    def effect(
        self, effect_id: str, rng: np.random.Generator | None = None, **params: ParamValue
    ) -> None:
        """Draw a built-in effect of the composition (see og_coder.effects.EFFECTS) with
        these settings, on the current layer."""
        from .effects import EFFECTS

        eff = EFFECTS.get(effect_id)
        if eff is None:
            raise ValueError(f"Effet inconnu : {effect_id!r}. Connus : {', '.join(EFFECTS)}")
        sub = Sheet(self.width, self.height, self._gray, self._image_rect)
        eff.draw(sub, clamp_values(eff.params, params), rng or np.random.default_rng(1))
        for lines in sub._layers.values():
            self.lines(lines)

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
        out = []
        for i, lines in sorted(self._layers.items()):
            if lines:
                pen = self._pens.get(i, LayerPen())
                name = self._names.get(i, f"Calque {i}")
                out.append(Layer(i, name, lines, servo=pen.servo, feed=pen.feed))
        return Drawing(out)


# --- loading and running ---------------------------------------------------------------------


class SketchError(Exception):
    """A sketch that does not load or fails while drawing; the message names the line."""


@dataclass(frozen=True)
class LoadedSketch:
    params: list[ParamSpec]
    draw: Callable[[Sheet, dict[str, ParamValue], np.random.Generator], object]


def sketch_error(exc: BaseException, filename: str) -> SketchError:
    """The error of a sketch, naming the line of the sketch's file where it happened."""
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
    except INTERRUPTIONS:
        raise
    except BaseException as exc:  # SystemExit, KeyboardInterrupt too: the sketch's own
        raise sketch_error(exc, filename) from exc
    draw = namespace.get("draw")
    if not callable(draw):
        raise SketchError("Le sketch doit définir une fonction draw(sheet, p, rng).")
    params = list(namespace.get("PARAMS", []))
    if not all(isinstance(p, ParamSpec) for p in params):
        raise SketchError("PARAMS doit être une liste de param(...).")
    return LoadedSketch(params, draw)


def sketch_values(sketch: LoadedSketch, given: dict[str, ParamValue]) -> dict[str, ParamValue]:
    return clamp_values(sketch.params, given)


def seed_value(values: dict[str, ParamValue] | None) -> int:
    """GNR-3: the seed of the settings, a whole number from 0; a text or a value that is not
    finite gives 1."""
    seed = (values or {}).get(SEED_PARAM, 1)
    try:
        num = float(seed)
    except (TypeError, ValueError):
        num = 1.0
    return max(0, int(num)) if math.isfinite(num) else 1


def run_sketch(
    sketch: LoadedSketch, given: dict[str, ParamValue], sheet: Sheet, filename: str
) -> Drawing:
    values = sketch_values(sketch, given)
    rng = np.random.default_rng(seed_value(given))
    try:
        sketch.draw(sheet, values, rng)
    except INTERRUPTIONS:
        raise
    except BaseException as exc:  # SystemExit, KeyboardInterrupt too: the sketch's own
        raise sketch_error(exc, filename) from exc
    return sheet.drawing()


def _digest(code: bytes) -> str:
    return hashlib.sha1(code).hexdigest()


def code_version(code: bytes) -> str:
    return hashlib.sha1(code).hexdigest()[:12]


# --- the folder of sketches ------------------------------------------------------------------


class SketchFile(BaseModel):
    name: str  # file name, .py
    updated: float  # mtime, s
    title: str  # its TITLE, else made from the file name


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
        files = [
            SketchFile(
                name=p.name,
                updated=p.stat().st_mtime,
                title=sketch_title(p.read_bytes(), p.name),
            )
            for p in self.root.glob("*.py")
        ]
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
