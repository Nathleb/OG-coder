"""Edge cases that guard the machine and the paper (#40): the G-code holds only plain words
the validator and Grbl read (TST-1), and odd inputs and settings still give a drawing on the
sheet, without lines shorter than the minimum, the same for the same input (TST-3).

A test marked xfail pins a finding of the audit that is not fixed yet: it fails today, and
`strict` makes the suite say so once it passes."""

import io

import numpy as np
import pytest
from PIL import Image

from og_coder import cleanup
from og_coder.assets import AssetStore
from og_coder.cleanup import CleanupParams, run_cleanup
from og_coder.documents import Document, start_with
from og_coder.gcode import validate_gcode, write_gcode
from og_coder.image import load_image
from og_coder.model import Drawing, Layer, line_lengths
from og_coder.profiles import DEFAULT_PROFILE as PROFILE

SHEET = (PROFILE.width, PROFILE.height)
EPS = 1e-3  # mm, as the validator and the sheet cut
SQUARE = np.array([10 + 10j, 50 + 10j, 50 + 50j, 10 + 50j, 10 + 10j])


def assert_on_paper(drawing: Drawing, min_length: float) -> None:
    """TST-1 and TST-3 on a result: finite, on the sheet, no line under the minimum length,
    and G-code the validator passes."""
    lines = drawing.all_lines()
    if lines:
        pts = np.concatenate(lines)
        assert np.isfinite(pts).all()
        assert pts.real.min() >= -EPS and pts.real.max() <= SHEET[0] + EPS
        assert pts.imag.min() >= -EPS and pts.imag.max() <= SHEET[1] + EPS
        if min_length > 0:
            assert line_lengths(lines).min() >= min_length - 1e-9
    assert validate_gcode(write_gcode(drawing.layers, PROFILE), PROFILE) == []


def test_validator_refuses_non_finite_coordinates():
    """TST-1: a NaN or an infinite point is written as a word Grbl cannot read; the
    validator stops the file."""
    for bad in (complex(np.nan, 20), complex(20, np.inf)):
        line = np.array([10 + 10j, bad, 30 + 30j])
        issues = validate_gcode(write_gcode([Layer(1, "a", [line])], PROFILE), PROFILE)
        assert issues and {i.rule for i in issues} == {"TST-1"}


def test_validator_refuses_numbers_in_exponent_notation():
    """TST-1: Grbl reads no exponent; a word like X1e2 is refused, never read as X1."""
    issues = validate_gcode("G21\nG90\nM3 S500\nG1 X1e2 Y1 F100\nM5\n", PROFILE)
    assert issues
    assert all("exposant" in i.message for i in issues)


def test_feed_and_dwell_are_written_without_exponent():
    """TST-1: a valid feed or dwell, however large or small, is written as a plain number."""
    profile = PROFILE.model_copy(update={"servo_dwell": 0.00001})
    layers = [Layer(1, "a", [SQUARE], feed=2_000_000), Layer(2, "b", [SQUARE], feed=0.00001)]
    text = write_gcode(layers, profile)
    assert validate_gcode(text, profile) == []


FAR = [
    SQUARE,
    np.array([-1e9 - 1e9j, 1e9 + 1e9j]),  # through the sheet, from very far
    np.array([-500 + 100j, 800 + 120j, 150 + 400j]),  # in and out of the sheet
    np.array([5000 + 5000j, 5001 + 5000j]),  # off the sheet only
    np.array([100 + 100j]),  # a dot
    np.array([120 + 120j, 120 + 120j]),  # no length
]


@pytest.mark.parametrize(
    "settings",
    [
        {"scale": 1e-6},
        {"scale": 1e6},
        {"rotation": 1e6},
        {"rotation": 45, "fit": True, "align": "br"},
        {"offset_x": 1e6, "offset_y": -1e6},
        {"fit": True, "margin": 500},
        {"min_length": 5, "merge_tolerance": 2},
        {"min_length": 1, "group_tolerance": 1e3, "overlap_tolerance": 1e3},
        {"simplify": 1e3, "smooth": 5},
        {"simplify": 0, "merge_tolerance": 0, "sort": False, "reloop": False},
    ],
    ids=lambda s: ",".join(f"{k}={v}" for k, v in s.items()),
)
def test_extreme_placement_and_cleanup_stay_on_the_paper(settings):
    """TST-3: placement and cleanup at their bounds, on lines from far off the sheet."""
    params = CleanupParams(**settings)
    for frame in (None, (0.0, 0.0, *SHEET)):
        result = run_cleanup(Drawing([Layer(1, "a", FAR), Layer(2, "b", [])]), params, SHEET, frame)
        assert_on_paper(result.drawing, params.min_length)


@pytest.mark.xfail(
    strict=True,
    reason="#40: the sheet cut (cleanup._outside) sees a NaN point as inside the sheet: it "
    "passes the cut, crashes the simplification or the merge, or reaches the output",
)
@pytest.mark.parametrize(
    "settings",
    [{}, {"simplify": 0, "merge_tolerance": 0, "sort": False}],
    ids=["defaults", "no_optimisation"],
)
def test_a_nan_point_is_cut_away(settings):
    """TST-3: a point that is nowhere is not on the sheet: its line is cut there, never
    drawn and never a crash."""
    lines = [np.array([10 + 10j, complex(np.nan, 20), 50 + 50j]), np.array([60 + 60j, 80 + 60j])]
    result = run_cleanup(Drawing([Layer(1, "a", lines)]), CleanupParams(**settings), SHEET)
    assert_on_paper(result.drawing, 0.0)


def _png(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


@pytest.mark.parametrize(
    "image",
    [
        Image.new("RGB", (1, 1), (0, 0, 0)),
        Image.new("L", (1, 400), 0),
        Image.new("L", (400, 1), 0),
        Image.new("RGBA", (60, 40), (0, 0, 0, 0)),
        Image.new("RGB", (60, 40), (0, 0, 0)),
        Image.new("RGB", (60, 40), (255, 255, 255)),
    ],
    ids=["1x1_black", "1x400", "400x1", "transparent", "black", "white"],
)
def test_tiny_and_flat_images_give_a_drawing_on_the_paper(image, tmp_path):
    """TST-3: images reduced to a pixel, a thread, all transparent, all black or white."""
    store = AssetStore(tmp_path)
    start = start_with(store.add("bord.png", _png(image), SHEET[1]), store, SHEET)
    start.images["image"].params.resolution = 200
    doc = Document("bord.png", "sheet", store, start=start)
    params = CleanupParams(fit=True, min_length=0.5)
    src = doc.source(SHEET, cleanup=params)
    assert_on_paper(doc.cleaned(src, params, SHEET).drawing, params.min_length)


def test_a_step_abandoned_once_is_not_kept_for_the_same_input(monkeypatch, tmp_path):
    """TST-3: same input, same output; a step given up for lack of time is tried again."""
    lines = [SQUARE, SQUARE + 2, np.array([60 + 60j, 80 + 60j]), np.array([80 + 60j, 90 + 70j])]
    store = AssetStore(tmp_path)
    drawing = store.add_drawing("a", Drawing([Layer(1, "a", lines)]))
    doc = Document("a", "sheet", store, start=start_with(drawing, store, SHEET))
    params = CleanupParams(overlap_tolerance=0.3, merge_tolerance=0.3)
    src = doc.source(SHEET)
    monkeypatch.setattr(cleanup, "STEP_BUDGET", 0.0)  # the first computation runs out of time
    assert doc.cleaned(src, params, SHEET).skipped
    monkeypatch.setattr(cleanup, "STEP_BUDGET", 10.0)
    assert doc.cleaned(src, params, SHEET).skipped == []


@pytest.mark.parametrize("mode, dtype", [("I;16", "<u2"), ("I;16B", ">u2")])
def test_a_16_bit_grey_image_keeps_its_greys(mode, dtype):
    """ENT-1: a 16-bit grey ramp reads as the same ramp, not clipped to nearly white."""
    ramp = np.linspace(0, 65535, 256 * 4).astype(dtype)
    data = _png(Image.frombytes(mode, (256, 4), ramp.tobytes()))
    grey = np.asarray(load_image(data).convert("L"), dtype=float) / 255
    assert abs(grey.mean() - 0.5) < 0.01
    assert grey.min() == 0 and grey.max() == 1


def test_svg_groups_become_layers_in_order_whatever_their_ids():
    """ENT-2: groups `l0` to `l29` are 30 layers; vpype would merge l0 and l1 (both 1)."""
    from og_coder.importers import import_svg

    path = '<g id="l{0}"><path d="M{0} 0 L{0} 50" stroke="black"/></g>'
    groups = "".join(path.format(i) for i in range(30))
    head = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"'
    head += ' width="100mm" height="100mm">'
    svg = f"{head}{groups}</svg>"
    layers = import_svg(svg).layers
    assert [layer.id for layer in layers] == list(range(1, 31))
    assert [round(layer.lines[0][0].real) for layer in layers] == list(range(30))


def test_a_cleanup_resumed_from_its_kept_steps_draws_what_a_whole_one_would():
    """The steps of each layer are kept between computations: a change of one setting, or of
    one layer, reruns the steps from there, and must give the same G-code as a fresh run."""
    from og_coder.cache import Lru

    rng = np.random.default_rng(5)

    def walk(n: int) -> np.ndarray:
        return np.cumsum(rng.normal(0, 1.5, n) + 1j * rng.normal(0, 1.5, n)) + 100 + 80j

    a = [walk(30) for _ in range(150)]
    b = [walk(20) for _ in range(100)]
    sheet = (PROFILE.width, PROFILE.height)
    memo = Lru(64)
    first = CleanupParams(overlap_tolerance=0.3, min_length=0.5, group_tolerance=0.2)
    variants = [
        (first, (a, b)),
        (first.model_copy(update={"min_length": 2.0}), (a, b)),  # a setting in the middle
        (first.model_copy(update={"smooth": 1}), (a, b)),  # one early
        (first, (a, b[:50])),  # one layer changed alone
        (first, (a, b)),  # back to the first
    ]
    for params, (one, two) in variants:
        drawing = Drawing([Layer(1, "a", lines=one), Layer(2, "b", lines=two)])
        keys = [f"a{len(one)}", f"b{len(two)}"]
        kept = run_cleanup(drawing, params, sheet, memo=memo, keys=keys)
        fresh = run_cleanup(drawing, params, sheet)
        assert write_gcode(kept.drawing.layers, PROFILE) == write_gcode(
            fresh.drawing.layers, PROFILE
        )
        assert [s.id for s in kept.steps] == [s.id for s in fresh.steps]
