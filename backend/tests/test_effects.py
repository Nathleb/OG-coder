"""CMP-2: the built-in effects draw on the sheet and repeat with a seed; CMP-1: the masks
of a composition keep what they should, so that nothing lands where it was masked."""

import numpy as np
import pytest

from og_coder.compose import Couche, Drawn, Parts, compose
from og_coder.effects import EFFECTS, values
from og_coder.effects import QUICK as EFFECTS_QUICK
from og_coder.glyphs import fold, text_line
from og_coder.lineops import flatten, solid_fill
from og_coder.modifiers import MODIFIERS, ModContext
from og_coder.progress import no_tick
from og_coder.sketch import Sheet

SHEET = (300.0, 210.0)
# the heavy simulations, shortened: the test is about where they draw, not how long
QUICK = {
    **EFFECTS_QUICK,
    "reaction": {"iterations": 600},
    "growth": {"iterations": 200},
    "attractor": {"points": 0.4},
    "packing": {"tries": 3000},
}


def _draw(effect_id: str, seed: int) -> list[np.ndarray]:
    effect = EFFECTS[effect_id]
    sheet = Sheet(*SHEET)
    effect.draw(sheet, values(effect, QUICK.get(effect_id, {})), np.random.default_rng(seed))
    return sheet.drawing().all_lines()


@pytest.mark.parametrize("effect_id", sorted(EFFECTS))
def test_effect_draws_on_the_sheet_and_repeats(effect_id: str) -> None:
    lines = _draw(effect_id, 3)
    assert lines
    pts = np.concatenate(lines)
    assert np.isfinite(pts).all()
    assert pts.real.min() >= 0 and pts.real.max() <= SHEET[0]
    assert pts.imag.min() >= 0 and pts.imag.max() <= SHEET[1]
    again = _draw(effect_id, 3)
    assert all(np.array_equal(a, b) for a, b in zip(lines, again, strict=True))


@pytest.mark.parametrize("modifier_id", sorted(MODIFIERS))
def test_modifier_keeps_lines_finite(modifier_id: str) -> None:
    mod = MODIFIERS[modifier_id]
    lines = _draw("shape", 1) + _draw("pattern", 1)
    out = mod.apply(lines, values(mod, {}), ModContext(*SHEET, np.random.default_rng(1)))
    assert out
    assert all(np.isfinite(ln).all() and len(ln) >= 2 for ln in out)


CENTRE = complex(SHEET[0] / 2, SHEET[1] / 2)


def _compose(
    mode: str, gap: float = 0.0, dx: float = 0.0, dy: float = 0.0, parts: Parts | None = None
) -> list[np.ndarray]:
    """A disc of radius 50 mm at the centre (moved by dx, dy), over parallel lines on the
    whole sheet."""
    disc = Couche.model_validate(
        {
            "uid": "d",
            "effect": {"id": "shape", "params": {"size": 100}},
            "mode": mode,
            "gap": gap,
            "dx": dx,
            "dy": dy,
        }
    )
    lines = Couche.model_validate(
        {"uid": "l", "effect": {"id": "pattern", "params": {"spacing": 2, "margin": 0}}}
    )

    def draw(couche: Couche, index: int) -> Drawn:
        sheet = Sheet(*SHEET)
        effect = EFFECTS[couche.effect.id]
        effect.draw(sheet, values(effect, couche.effect.params), np.random.default_rng(1))
        return Drawn(dict(sheet._layers), {}, sheet.region, sheet.solid)

    return compose([disc, lines], SHEET, draw, no_tick, parts).all_lines()


def _radii(lines: list[np.ndarray], centre: complex = CENTRE) -> np.ndarray:
    """Distance to the centre of every point along the lines, not only their vertices."""
    pts = flatten(lines, 0.1)
    assert pts is not None
    return np.abs(pts.z - centre)


def test_clip_keeps_the_lines_below_inside_the_mask_only() -> None:
    radii = _radii(_compose("clip"))
    assert radii.max() <= 50.5


def test_cut_and_cover_keep_the_lines_below_out_of_the_mask() -> None:
    assert _radii(_compose("cut", gap=3)).min() >= 52.5
    covered = _compose("cover", gap=3)
    radii = _radii(covered)
    # the disc itself is drawn at 50 mm; the lines below stay 3 mm away from it
    assert not ((radii > 50.5) & (radii < 52.5)).any()
    assert ((radii > 49.5) & (radii < 50.5)).any()


def test_a_moved_couche_moves_its_lines_and_its_mask_only() -> None:
    """CMP-8: dx rightwards, dy upwards; the couche below stays where it was."""
    centre = CENTRE + complex(40, -20)
    parts: Parts = {}
    clipped = _compose("clip", dx=40, dy=20, parts=parts)
    assert _radii(clipped, centre).max() <= 50.5
    disc = next(iter(parts["d"].layers.values()))
    assert np.allclose(_radii(disc, centre), 50, atol=0.5)

    def below(lines: list[np.ndarray], c: complex) -> list[np.ndarray]:
        return [ln for ln in lines if not np.allclose(np.abs(ln - c), 50, atol=0.5)]

    moved = below(_compose("draw", dx=40, dy=20), centre)
    still = below(_compose("draw"), CENTRE)
    assert len(moved) == len(still) > 10
    assert all(np.array_equal(a, b) for a, b in zip(moved, still, strict=True))


def test_the_open_sketch_as_a_couche_draws_as_the_sketch_alone() -> None:
    from importlib import resources

    from og_coder.assets import AssetStore
    from og_coder.documents import Document

    code = (resources.files("og_coder") / "sketches" / "truchet.py").read_bytes()
    doc = Document("truchet.py", "sketch", AssetStore(), data=code)
    values = {"seed": 4}
    alone = doc.source(SHEET, sketch=values).drawing.all_lines()
    couche = Couche.model_validate({"uid": "s", "effect": {"id": "self"}})
    stacked = doc.source(SHEET, sketch=values, composition=[couche])
    lines = stacked.drawing.all_lines()
    assert len(lines) == len(alone)
    assert all(np.array_equal(a, b) for a, b in zip(alone, lines, strict=True))


def test_svg_font_draws_the_accents_a_hershey_font_drops() -> None:
    """CMP-2: an EMS font draws é, à, ë, ç; the Hershey fonts fall back to e, a, e, c."""
    text = "Été à Noël, ça"
    accented, width = text_line(text, "EMSReadability", 10)
    folded, _ = text_line(fold(text), "EMSReadability", 10)
    assert len(accented) > len(folded)
    pts = np.concatenate(accented)
    assert pts.imag.min() < -0.375 * 10  # the accent of É rises above the capitals
    hershey, _ = text_line(text, "futural", 10)
    assert len(hershey) == len(text_line(fold(text), "futural", 10)[0])
    assert 50 < width < 100


def test_marker_fill_keeps_the_ink_inside_with_few_lifts() -> None:
    import shapely

    for outline in (False, True):
        for angle in (0.0, 30.0):
            lines = solid_fill(shapely.box(0, 0, 50, 50), 4.0, 0.15, angle, outline)
            pts = np.concatenate(lines)
            # the pen's centre stays half its width inside: the ink never leaves the square
            assert pts.real.min() >= 2 - 0.05 and pts.real.max() <= 48 + 0.05
            assert pts.imag.min() >= 2 - 0.05 and pts.imag.max() <= 48 + 0.05
            assert len(lines) <= 2


def test_interlaced_loop_goes_over_then_under() -> None:
    """Two rings that cross twice: each is on top once, so each is cut once."""
    t = np.linspace(0, 2 * np.pi, 400)
    rings = [complex(x, 100) + 40 * np.exp(1j * t) for x in (130, 170)]
    mod = MODIFIERS["interlace"]
    out = mod.apply(rings, values(mod, {}), ModContext(*SHEET, np.random.default_rng(1)))
    assert len(out) == 2
    # one opening of the gap on each side of the other ring, seen at the angle they cross
    for ln in out:
        length = np.abs(np.diff(ln)).sum()
        assert 2 * np.pi * 40 - 4 < length < 2 * np.pi * 40 - 1.5


def test_shared_couche_draws_with_the_pens_of_the_modifier() -> None:
    couche = Couche.model_validate(
        {
            "uid": "l",
            "pen": 9,
            "effect": {"id": "pattern", "params": {"spacing": 5, "margin": 0}},
            "modifiers": [{"id": "pens", "params": {"pens": "4,2"}}, {"id": "hand"}],
        }
    )

    def draw(c: Couche, index: int) -> Drawn:
        effect = EFFECTS[c.effect.id]
        sheet = Sheet(*SHEET)
        effect.draw(sheet, values(effect, c.effect.params), np.random.default_rng(0))
        d = sheet.drawing()
        return Drawn({la.id: la.lines for la in d.layers}, {}, None)

    drawing = compose([couche], SHEET, draw, no_tick)
    assert sorted(la.id for la in drawing.layers) == [2, 4]
