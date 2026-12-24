"""CMP-9, CMP-10: merged couches draw what they drew, and what the eraser rubs out never
reaches the paper."""

import io

import numpy as np
import pytest
from PIL import Image

from og_coder.assets import AssetStore
from og_coder.cleanup import CleanupParams
from og_coder.compose import Couche, SheetImage
from og_coder.documents import Document, drawing_couche
from og_coder.edits import Edit, apply_edits
from og_coder.lineops import flatten
from og_coder.model import line_lengths

SHEET = (300.0, 210.0)
CENTRE = complex(150, 105)


def couche(uid: str, effect: str, **settings) -> Couche:
    params = settings.pop("params", {})
    return Couche.model_validate(
        {"uid": uid, "effect": {"id": effect, "params": params}, **settings}
    )


def points(lines: list[np.ndarray]) -> np.ndarray:
    """Points all along the lines, not only their vertices."""
    pts = flatten(lines, 0.1)
    return np.zeros(0, complex) if pts is None else pts.z


@pytest.fixture
def sheet_doc(tmp_path) -> tuple[Document, dict[str, SheetImage]]:
    ramp = np.tile(np.linspace(0, 255, 240).astype(np.uint8), (160, 1))
    png = io.BytesIO()
    Image.fromarray(ramp).save(png, "PNG")
    store = AssetStore(tmp_path)
    asset = store.add("degrade.png", png.getvalue(), SHEET[1])
    image = SheetImage.model_validate({"asset": asset.id, "params": {"resolution": 300}})
    return Document("test", "sheet", store), {"photo": image}


# an image, a computed pattern and a mask on the same sheet: what the two old flows kept apart
STACK = [
    couche("disc", "shape", params={"size": 80}, mode="cover", gap=2, dx=30, dy=10, pen=2),
    couche("waves", "pattern", params={"spacing": 6, "margin": 0}, rotation=20, scale=95, pen=3),
    couche(
        "photo",
        "field",
        params={"field": 1, "margin": 0},
        image="photo",
        trace={"generators": [{"id": "hatching", "params": {"spacing": 8}}]},
        scale=70,
        pen=1,
    ),
]


def test_an_image_and_computed_couches_share_a_sheet(sheet_doc):
    doc, images = sheet_doc
    src = doc.source(SHEET, images=images, composition=STACK)
    assert [la.id for la in src.drawing.layers] == [1, 2, 3]
    photo, _, waves = (points(la.lines) for la in src.drawing.layers)
    # the image keeps to its own size; the pattern draws past it
    assert np.abs(photo.real - 150).max() <= 0.7 * 150 + 0.1
    assert np.abs(waves - CENTRE).max() > np.abs(photo - CENTRE).max()
    assert src.images[0].couche == "photo"


def test_merged_couches_draw_what_they_drew(sheet_doc):
    doc, images = sheet_doc
    before = doc.source(SHEET, images=images, composition=STACK).drawing
    merged = doc.merged({c.uid for c in STACK}, SHEET, images=images, composition=STACK)
    asset = doc.assets.add_drawing("Fusion", merged)
    after = doc.source(SHEET, composition=[drawing_couche("f", "Fusion", asset.id)]).drawing
    assert [(la.id, la.name) for la in after.layers] == [(la.id, la.name) for la in before.layers]
    for a, b in zip(after.all_lines(), before.all_lines(), strict=True):
        assert np.allclose(a, b, atol=1e-4)


def test_the_eraser_follows_its_couche(sheet_doc):
    """What the brush covers is gone, there and only there, once the couche is moved, turned
    and resized; the couches below keep their lines."""
    doc, _ = sheet_doc
    brush = Edit(tool="erase", size=20, points=[120, 105, 180, 105])
    grid = couche("g", "pattern", params={"spacing": 3}, scale=50, rotation=90, dx=20, pen=2)
    below = couche("b", "pattern", params={"spacing": 5}, pen=1)
    plain = doc.source(SHEET, composition=[grid, below]).drawing
    rubbed = doc.source(
        SHEET, composition=[grid.model_copy(update={"edits": [brush]}), below]
    ).drawing
    # the brush, 60 x 20 mm across the centre, lies upright and half as large, 20 mm to the right
    z = points(rubbed.layers[1].lines) - (CENTRE + 20)
    was = points(plain.layers[1].lines) - (CENTRE + 20)
    under = (np.abs(was.real) < 4.8) & (np.abs(was.imag) < 14.8)
    assert under.any() and not ((np.abs(z.real) < 4.8) & (np.abs(z.imag) < 14.8)).any()
    clear = (np.abs(was.real) > 5.2) | (np.abs(was.imag) > 20.2)
    left = (np.abs(z.real) > 5.2) | (np.abs(z.imag) > 20.2)
    assert left.sum() == pytest.approx(clear.sum(), rel=0.01)
    for a, b in zip(plain.layers[0].lines, rubbed.layers[0].lines, strict=True):
        assert np.array_equal(a, b)


def test_each_tool_does_its_own_thing():
    lines = {1: [np.array([0j, 100 + 0j]), np.array([20j, 100 + 20j])]}

    def left(*edits: dict) -> list[float]:
        out = apply_edits(lines, [Edit.model_validate(e) for e in edits])
        return sorted(line_lengths(out[1]).round(3).tolist())

    dot = {"size": 10, "points": [50, 0]}
    assert left({"tool": "erase", **dot}) == [45, 45, 100]
    assert left({"tool": "strokes", **dot}) == [100]
    square = [40, -5, 60, -5, 60, 5, 40, 5]
    assert left({"tool": "lasso", "points": square}) == [40, 40, 100]
    pencil = {"tool": "draw", "points": [0, 0, 0, 30]}
    # in the order they were done: a line drawn after the eraser is whole
    assert left({"tool": "erase", **dot}, pencil) == [30, 45, 45, 100]
    assert left(pencil, {"tool": "erase", "size": 10, "points": [0, 30]}) == [25, 100, 100]
    assert len(lines[1]) == 2  # the couche's own lines are left as they are


def test_fitting_a_sheet_of_one_image_fills_the_margins(sheet_doc):
    doc, images = sheet_doc
    params = CleanupParams(fit=True, margin=15)
    alone = doc.source(SHEET, images=images, composition=STACK[2:], cleanup=params)
    result = doc.cleaned(alone, params, SHEET)
    x0, y0, x1, y1 = result.transform.frame(alone.content)
    assert min(x0, y0) == pytest.approx(15) or y0 == pytest.approx(15)
    assert x0 >= 15 - 1e-6 and x1 <= 285 + 1e-6 and y1 <= 195 + 1e-6


def test_an_effect_keeps_to_a_zone_of_its_image(sheet_doc):
    """CMP-11: a pattern over the sheet, kept to the dark half of a ramp (black on the left)."""
    doc, images = sheet_doc
    lines = couche("p", "pattern", params={"spacing": 3, "margin": 0}, image="photo")
    dark = Couche.model_validate({**lines.model_dump(), "zone": {"darker_than": 50}})
    whole = doc.source(SHEET, images=images, composition=[lines]).drawing.all_lines()
    kept = points(doc.source(SHEET, images=images, composition=[dark]).drawing.all_lines())
    x0, _, x1, _ = doc.source(SHEET, images=images, composition=[dark]).images[0].rect
    assert len(kept) and kept.real.min() >= x0 - 0.5 and kept.real.max() <= (x0 + x1) / 2 + 0.5
    assert points(whole).real.max() > x1 - 1  # without its zone it goes across


def test_a_colour_with_a_tolerance_keeps_what_is_near_it(tmp_path):
    """GEN-12: red within its tolerance, whatever the other couches' colours."""
    rgb = np.zeros((100, 200, 3), np.uint8)
    rgb[:, :100] = (220, 30, 30)  # red
    rgb[:, 100:] = (200, 60, 50)  # a red a little off
    png = io.BytesIO()
    Image.fromarray(rgb).save(png, "PNG")
    store = AssetStore(tmp_path)
    asset = store.add("rouges.png", png.getvalue(), SHEET[1])
    doc = Document("t", "sheet", store)
    images = {"photo": SheetImage.model_validate({"asset": asset.id})}

    def width(tolerance: float | None, other: str | None) -> float:
        zone = {"color": "#dc1e1e", "tolerance": tolerance}
        couches = [
            couche("r", "pattern", params={"spacing": 2, "margin": 0}, image="photo", zone=zone)
        ]
        if other:
            couches.append(couche("o", "pattern", image="photo", zone={"color": other}))
        z = points(doc.source(SHEET, images=images, composition=couches).drawing.layers[0].lines)
        return float(z.real.max() - z.real.min())

    narrow, wide = width(5, None), width(40, None)
    assert wide > 1.8 * narrow  # the tolerance takes the other red in
    assert width(40, "#c83c32") == pytest.approx(wide, abs=0.5)  # whatever the others share


def test_the_eraser_cuts_a_line_only_under_it():
    """CMP-10: a rub on a curve that crosses itself takes off what the brush covers and
    nothing else: no gaps where the curve crosses itself away from the gesture."""
    t = np.linspace(0, 40 * np.pi, 4000)
    curve = (100 + 50 * np.cos(t) + 30 * np.cos(7.3 * t)) + 1j * (
        100 + 50 * np.sin(t) + 30 * np.sin(7.3 * t)
    )
    rub = Edit(tool="erase", size=2, points=[curve[1000].real, curve[1000].imag])
    out = apply_edits({1: [curve]}, [rub])[1]
    left = points(out)
    assert np.abs(left - curve[1000]).min() >= 1 - 0.06  # the brush's radius, within a cut
    near = np.abs(points([curve]) - curve[1000]) < 1
    gone = line_lengths([curve]).sum() - line_lengths(out).sum()
    assert gone == pytest.approx(near.sum() * 0.1, abs=0.5)  # only what was under it
    assert all(line_lengths([ln])[0] > 1 for ln in out[1:-1])  # no crumbs


def test_a_couche_changed_alone_draws_what_the_whole_sheet_would(sheet_doc, tmp_path):
    """Each couche is shaped and laid once and kept: changing the lowest one, then one in the
    middle, gives the drawing a document computing everything again gives."""
    doc, images = sheet_doc
    doc.source(SHEET, images=images, composition=STACK)
    for k, (uid, update) in enumerate((("photo", {"dx": 12.0}), ("waves", {"rotation": 35.0}))):
        changed = [c.model_copy(update=update) if c.uid == uid else c for c in STACK]
        cached = doc.source(SHEET, images=images, composition=changed).drawing
        fresh = Document(f"fresh{k}", "sheet", doc.assets)
        whole = fresh.source(SHEET, images=images, composition=changed).drawing
        assert [la.id for la in cached.layers] == [la.id for la in whole.layers]
        for a, b in zip(cached.layers, whole.layers, strict=True):
            assert len(a.lines) == len(b.lines)
            assert all(np.array_equal(x, y) for x, y in zip(a.lines, b.lines, strict=True))
