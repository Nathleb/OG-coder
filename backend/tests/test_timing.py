"""TST-5: computation time on heavy reference drawings. Each stays under a time limit about
four times what it takes on the development machine: room for a slower CI runner, while a
tenfold slowdown fails. The kernels are compiled first, as the server does at start and on
a small sheet, out of the timing."""

import time
from importlib import resources

import pytest

from og_coder.assets import AssetStore
from og_coder.cleanup import CleanupParams, run_cleanup
from og_coder.compose import Couche
from og_coder.documents import Document
from og_coder.gcode import validate_gcode, write_gcode
from og_coder.model import line_length
from og_coder.profiles import DEFAULT_PROFILE as PROFILE
from og_coder.techniques import warm_up

# the dense composition of #33: a grid in disorder repeated 8 times, covering a pattern in
# negative ink, repeated too
DENSE = [
    {
        "uid": "h1",
        "effect": {"id": "grid", "params": {"kind": 5, "chaos": 0.8}},
        "mode": "cover",
        "modifiers": [
            {
                "id": "repeat",
                "params": {"copies": 8, "scale": 150, "angle": 4, "dx": 35.5, "dy": 21.9, "cx": 46},
            }
        ],
    },
    {
        "uid": "h2",
        "effect": {
            "id": "pattern",
            "params": {"angle": 17, "cx": 50, "cy": 38, "amplitude": 3.5, "period": 9.5},
        },
        "gap": 0.0,
        "modifiers": [
            {
                "id": "negative",
                "params": {"width": 3.2, "style": 2, "dot": 0.9, "spacing": 1, "chaos": 0.55},
            },
            {"id": "repeat", "params": {"angle": 3.5, "dx": -28.6, "dy": 48.2, "cx": 31, "cy": 39}},
        ],
    },
]
DENSE_CLEANUP = CleanupParams(
    scale=56,
    group_tolerance=0.05,
    overlap_tolerance=0.05,
    min_length=1.7,
    merge_tolerance=0.1,
)
# the harmonograph project of #39: an attractor cloud of 16 200 short segments, which once
# kept the merge (OPT-1) busy for ever
CLOUD = [
    {
        "uid": "a",
        "effect": {
            "id": "attractor",
            "params": {"kind": 3, "gamma": 1.25, "density": 1.8, "shape": 25},
        },
        "gap": 0.0,
    }
]
CLOUD_CLEANUP = CleanupParams(min_length=1.0, merge_tolerance=0.05, overlap_tolerance=0.05)


def compute(couches: list[dict], params: CleanupParams, sheet: tuple[float, float]):
    code = (resources.files("og_coder") / "sketches" / "truchet.py").read_bytes()
    # a fresh document: nothing cached
    doc = Document("truchet.py", "sketch", AssetStore(), data=code)
    composition = [Couche.model_validate(c) for c in couches]
    src = doc.source(sheet, sketch={"seed": 1}, composition=composition)
    return src, run_cleanup(src.drawing, params, sheet, src.frame)


@pytest.mark.parametrize(
    ("couches", "params", "lines", "limit"),
    [(DENSE, DENSE_CLEANUP, 10_000, 14.0), (CLOUD, CLOUD_CLEANUP, 16_000, 6.0)],
    ids=["dense_composition", "attractor_cloud"],
)
def test_heavy_drawing_computes_in_time(couches, params, lines, limit):
    warm_up()  # the server's own, at start
    compute(couches, params, (40.0, 30.0))  # the effects' kernels
    sheet = (PROFILE.width, PROFILE.height)
    start = time.perf_counter()
    src, result = compute(couches, params, sheet)
    took = time.perf_counter() - start
    print(f"{took:.1f} s")
    assert len(src.drawing.all_lines()) > lines, "the reference drawing is still heavy"
    assert took < limit, f"{took:.1f} s, limit {limit:.0f} s"
    assert result.skipped == []  # no step gave up: the time is the whole computation's
    out = result.drawing.all_lines()
    assert out and all(line_length(ln) >= params.min_length for ln in out)  # TST-3
    assert validate_gcode(write_gcode(result.drawing.layers, PROFILE), PROFILE) == []
