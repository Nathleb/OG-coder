"""Render the static thumbnails of the interface into frontend/public/thumbs/.

    uv run python scripts/thumbnails.py                 # everything (from backend/)
    uv run python scripts/thumbnails.py effects/maze    # one category, or one picture
    uv run python scripts/thumbnails.py --contact /tmp/contact.png

- techniques/<id>.png: each image technique at its default settings on a reference
  portrait (skimage's astronaut, a public-domain NASA photo), through the image document
  of the app: preprocessing, technique, pixels to mm;
- effects/<id>.png: each built-in effect of the workshop at its defaults on a smaller sheet;
  the effects that follow a grey use their computed pattern;
- modifiers/<id>.png: each modifier at its defaults on a reference drawing;
index.json lists the ids of each category.

`OVERRIDES` holds the few settings changed so that a picture stays readable at its size.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
from PIL import Image
from skimage import data

from og_coder.assets import AssetStore
from og_coder.compose import SheetImage, image_couche
from og_coder.documents import Document, GeneratorChoice
from og_coder.effects import EFFECTS
from og_coder.generators import ParamValue, clamp_values
from og_coder.image import ImageParams
from og_coder.model import Line
from og_coder.modifiers import FOLLOW, MODIFIERS, ModContext
from og_coder.progress import time_limit
from og_coder.sketch import Sheet
from og_coder.surfaces import SOLID, SURFACES
from og_coder.techniques import GENERATORS
from og_coder.thumbs import SIZE, STROKE, Frame, drawing_lines, render_lines, to_png
from og_coder.traces import Trace

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "thumbs"
SHEET = (300.0, 210.0)  # the default machine profile
SMALL_SHEET = (150.0, 105.0)  # effects and modifiers: their settings in mm read larger
LIMIT_S = 90.0  # per picture
SLOW_S = 20.0
SIZE_2X = (SIZE[0] * 2, SIZE[1] * 2)  # <id>@2x.png: screens at 2x, and the enlarged card
STROKE_2X = STROKE * 1.5  # a finer line than twice the 1x one: the details show

# the portrait: face and shoulders, in the aspect of the thumbnails
PORTRAIT_CROP = (70, 0, 390, 226)  # left, top, right, bottom, px of the 512 px photo
PORTRAIT = ImageParams(resolution=400, contrast=15, brightness=8)

# settings changed so that the picture reads at 240 x 170 px
MOTIF_TILE = [
    {"shape": "band_h", "y": 0, "h": 14, "fill": "hatch", "fill_angle": 60, "pitch": 2.5},
    {"shape": "star", "w": 62, "h": 70, "fill": "nested", "pitch": 2.2},
    {
        "shape": "round",
        "x": 0,
        "y": 0,
        "w": 32,
        "h": 36,
        "fill": "cross",
        "pitch": 2.5,
        "covers": True,
    },
]
OVERRIDES: dict[str, dict[str, dict[str, ParamValue]]] = {
    "techniques": {
        "hatching": {"spacing": 4},
        "flow": {"spacing_min": 2, "spacing_max": 8},
        "waves": {"amplitude": 5},
        "spiral": {"amplitude": 3.5},
        "cross_stitch": {"mesh": 8},
        "marker": {"threshold": 62, "pen": 2.5},
    },
    "effects": {
        "shape": {"kind": 3, "size": 85, "rings": 5},
        "spirograph": {"size": 90},
        "text": {"size": 22},
        "ascii": {"cell": 6, "field": 5},
        "pattern": {"kind": 8},
        "zones": {"rings": 4, "field_scale": 50, "field_contrast": 2.5},
        "solid": {"across": 48, "along": 12},
        "motif": {"margin": 0, "tile_w": 40, "tile_h": 35, "elements": json.dumps(MOTIF_TILE)},
        "thread_picture": {"margin": 0, "threads": 1200},
        "buddhabrot": {"style": 5},
    },
    "modifiers": {
        "transform": {"angle": 15, "scale": 80},
        "bold": {"spacing": 0.7},
        "hand": {"amplitude": 1.2},
        "interlace": {"ribbon": 3.5, "gap": 1},
        "coil": {"size": 6, "period": 4.5},
        "frame": {"shape": 2, "margin": 5, "draw": True},
    },
}

# image settings changed for one technique, over PORTRAIT: a whiter background, say
IMAGE_OVERRIDES: dict[str, dict[str, float]] = {"hatching": {"brightness": 20, "contrast": 30}}

# effects whose picture is the image they follow
ON_PORTRAIT = ("thread_picture",)

Job = Callable[[], tuple[list[Line], Frame]]


def portrait() -> bytes:
    out = io.BytesIO()
    Image.fromarray(data.astronaut()).crop(PORTRAIT_CROP).save(out, "PNG")
    return out.getvalue()


STORE = AssetStore(Path(tempfile.mkdtemp(prefix="og-coder-")))
PORTRAIT_FILE = STORE.add("portrait.png", portrait(), SHEET[1])


def technique_job(tid: str) -> Job:
    def run() -> tuple[list[Line], Frame]:
        choice = GeneratorChoice(id=tid, params=OVERRIDES["techniques"].get(tid, {}))
        couche = image_couche("t", "", 1, Trace(generators=[choice]))
        image_params = PORTRAIT.model_copy(update=IMAGE_OVERRIDES.get(tid, {}))
        images = {"image": SheetImage(asset=PORTRAIT_FILE.id, params=image_params)}
        doc = Document("portrait.png", "sheet", STORE)
        src = doc.source(SHEET, images=images, composition=[couche])
        return drawing_lines(src.drawing), src.images[0].rect

    return run


def small_sheet() -> Sheet:
    """The small sheet with the portrait over all of it."""
    gray = np.asarray(Image.open(io.BytesIO(portrait())).convert("L"), dtype=np.float32) / 255
    return Sheet(*SMALL_SHEET, gray, (0.0, 0.0, *SMALL_SHEET))


def effect_job(eid: str) -> Job:
    def run() -> tuple[list[Line], Frame]:
        effect = EFFECTS[eid]
        sheet = small_sheet() if eid in ON_PORTRAIT else Sheet(*SMALL_SHEET)
        values = clamp_values(effect.params, OVERRIDES["effects"].get(eid, {}))
        effect.draw(sheet, values, np.random.default_rng(1))
        return drawing_lines(sheet.drawing()), (0.0, 0.0, *SMALL_SHEET)

    return run


def surface_job(kind: int) -> Job:
    def run() -> tuple[list[Line], Frame]:
        sheet = Sheet(*SMALL_SHEET)
        given = {"kind": kind, "across": 48, "along": 12, "margin": 5}
        SOLID.draw(sheet, clamp_values(SOLID.params, given), np.random.default_rng(1))
        return drawing_lines(sheet.drawing()), (0.0, 0.0, *SMALL_SHEET)

    return run


def reference_drawing() -> list[Line]:
    """A grid of lines, a circle and a star: shapes that show what a modifier does."""
    w, h = SMALL_SHEET
    m = 12.0
    lines: list[Line] = []
    for x in np.linspace(m, w - m, 9):
        lines.append(np.array([complex(x, m), complex(x, h - m)]))
    for y in np.linspace(m, h - m, 7):
        lines.append(np.array([complex(m, y), complex(w - m, y)]))
    t = np.linspace(0, 2 * np.pi, 181)
    lines.append(complex(w * 0.3, h / 2) + 26 * np.exp(1j * t))
    k = np.arange(11)
    radius = np.where(k % 2 == 0, 30.0, 13.0)
    star = complex(w * 0.7, h / 2) + radius * np.exp(1j * (np.pi * k / 5 - np.pi / 2))
    lines.append(star)
    return lines


def modifier_job(mid: str) -> Job:
    def run() -> tuple[list[Line], Frame]:
        mod = MODIFIERS[mid]
        values = clamp_values(mod.params, OVERRIDES["modifiers"].get(mid, {}))
        ctx = ModContext(*SMALL_SHEET, np.random.default_rng(1))
        lines = reference_drawing()
        if mid == FOLLOW:  # plain lines that show the portrait
            ctx.gray = small_sheet().gray
            ys = np.arange(2.0, SMALL_SHEET[1], 2.2)
            lines = [np.array([1j * y, SMALL_SHEET[0] + 1j * y]) for y in ys]
        if mod.split is not None:  # one ink here: a pen shows as a wider stroke than the last
            pens = mod.split(lines, values, ctx).values()
            thick = MODIFIERS["bold"]
            out: list[Line] = []
            for k, mine in enumerate(pens):
                bold = clamp_values(thick.params, {"spacing": 0.6, "passes": 1 + 3 * k})
                out += thick.apply(mine, bold, ctx)
            return out, (0.0, 0.0, *SMALL_SHEET)
        return mod.apply(lines, values, ctx), (0.0, 0.0, *SMALL_SHEET)

    return run


def jobs() -> dict[str, Job]:
    out: dict[str, Job] = {}
    for tid in GENERATORS:
        out[f"techniques/{tid}"] = technique_job(tid)
    for eid in EFFECTS:
        out[f"effects/{eid}"] = effect_job(eid)
    for mid in MODIFIERS:
        out[f"modifiers/{mid}"] = modifier_job(mid)
    for kind in range(1, len(SURFACES) + 1):
        out[f"surfaces/{kind}"] = surface_job(kind)
    return out


def write_index() -> None:
    index = {
        "size": list(SIZE),  # <id>.png, and <id>@2x.png twice as large
        "techniques": list(GENERATORS),
        "effects": list(EFFECTS),
        "modifiers": list(MODIFIERS),
        "surfaces": [str(k + 1) for k in range(len(SURFACES))],  # of the 3-D surface effect
    }
    (OUT / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=1) + "\n")


def contact_sheet(path: Path, names: list[str], columns: int = 8) -> None:
    """The thumbnails on white with their names, to look at them all at once."""
    from PIL import ImageDraw

    files = [OUT / f"{name}.png" for name in names]
    cell = (SIZE[0] + 8, SIZE[1] + 22)
    rows = (len(files) + columns - 1) // columns
    sheet = Image.new("RGB", (columns * cell[0], rows * cell[1]), "white")
    pen = ImageDraw.Draw(sheet)
    for i, f in enumerate(files):
        x, y = (i % columns) * cell[0] + 4, (i // columns) * cell[1] + 4
        thumb = Image.open(f).convert("RGBA")
        pen.rectangle((x - 1, y - 1, x + SIZE[0], y + SIZE[1]), outline="#ccc")
        sheet.paste(thumb, (x, y), thumb)
        pen.text((x, y + SIZE[1] + 4), f"{f.parent.name}/{f.stem}", fill="black")
    sheet.save(path)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("only", nargs="*", help="category or category/id")
    parser.add_argument("--contact", type=Path, help="also write a contact sheet here")
    parser.add_argument("--columns", type=int, default=8, help="of the contact sheet")
    args = parser.parse_args()
    failed: list[str] = []
    slow: list[str] = []
    done: list[str] = []
    for name, job in jobs().items():
        if args.only and not any(name == o or name.startswith(o + "/") for o in args.only):
            continue
        start = time.perf_counter()
        try:
            with time_limit(LIMIT_S):
                lines, frame = job()
            png = to_png(render_lines(lines, frame))
            png_2x = to_png(render_lines(lines, frame, SIZE_2X, STROKE_2X))
        except Exception as exc:
            failed.append(f"{name}: {type(exc).__name__}: {exc}")
            print(f"FAIL {name}: {exc}", file=sys.stderr)
            continue
        elapsed = time.perf_counter() - start
        if elapsed > SLOW_S:
            slow.append(f"{name}: {elapsed:.0f} s")
        target = OUT / f"{name}.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(png)
        target.with_name(f"{target.stem}@2x.png").write_bytes(png_2x)
        done.append(name)
        size_kb = (len(png) + len(png_2x)) // 1024
        print(f"{name}: {len(lines)} lines, {size_kb} KB, {elapsed:.1f} s")
    write_index()
    total = sum(f.stat().st_size for f in OUT.glob("*/*.png"))
    print(f"total {total / 1e6:.2f} MB")
    if slow:
        print("slow (> 20 s): " + ", ".join(slow))
    if args.contact:
        contact_sheet(args.contact, done, args.columns)
    if failed:
        print("failed:\n  " + "\n  ".join(failed), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
