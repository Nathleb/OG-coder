"""TST-4 reference file, with the TST-3 properties checked on the same output.

Regenerate the expected file on purpose with: OG_CODER_UPDATE_REFERENCE=1 uv run pytest
"""

import os
from pathlib import Path

import numpy as np

from og_coder.cleanup import CleanupParams, run_cleanup
from og_coder.gcode import validate_gcode, write_gcode
from og_coder.importers import import_svg
from og_coder.model import Drawing, Layer, line_length
from og_coder.profiles import DEFAULT_PROFILE as PROFILE

DATA = Path(__file__).parent / "data"
PRESET = CleanupParams(
    fit=True, margin=15, group_tolerance=0.2, min_length=1.0, overlap_tolerance=0.3
)


def produce() -> tuple[str, list]:
    drawing = import_svg((DATA / "reference.svg").read_text())
    result = run_cleanup(drawing, PRESET, (PROFILE.width, PROFILE.height))
    return write_gcode(result.drawing.layers, PROFILE), result.drawing.all_lines()


def test_reference_gcode():
    text, _ = produce()
    expected = DATA / "reference.gcode"
    if os.environ.get("OG_CODER_UPDATE_REFERENCE"):
        expected.write_text(text)
    assert text == expected.read_text()


def test_output_properties():
    text, lines = produce()
    assert validate_gcode(text, PROFILE) == []  # inside the sheet, profile respected
    assert all(line_length(ln) >= PRESET.min_length for ln in lines)
    assert produce()[0] == text  # same input, same output


def test_rotated_fit_stays_inside_the_sheet_and_validates():
    """PLA-1: a turned drawing, fitted at a corner, still fits the margins and passes."""
    drawing = import_svg((DATA / "reference.svg").read_text())
    margin = 15
    for rotation, align in ((30, "tl"), (-90, "br"), (137.5, "c")):
        params = PRESET.model_copy(update={"rotation": rotation, "align": align})
        result = run_cleanup(drawing, params, (PROFILE.width, PROFILE.height))
        x0, y0, x1, y1 = result.drawing.bounds() or (0, 0, 0, 0)
        tol = 1e-6
        assert x0 >= margin - tol and y0 >= margin - tol
        assert x1 <= PROFILE.width - margin + tol and y1 <= PROFILE.height - margin + tol
        assert validate_gcode(write_gcode(result.drawing.layers, PROFILE), PROFILE) == []


def test_fit_keeps_lines_past_the_frame_out_of_the_margins():
    """PLA-3, PLA-4: a sketch that draws past its own sheet is cut at that frame, so fitting
    puts every line inside the margins, and the G-code passes."""
    w, h = PROFILE.width, PROFILE.height
    lines = [
        np.array([x - 100 - 60j, x + 100 + h * 1j + 60j]) for x in np.linspace(-50, w + 50, 25)
    ]
    drawing = Drawing([Layer(1, "sketch", lines)])
    margin = 20
    for rotation in (0, 30):
        params = CleanupParams(fit=True, margin=margin, rotation=rotation)
        result = run_cleanup(drawing, params, (w, h), frame=(0.0, 0.0, w, h))
        x0, y0, x1, y1 = result.drawing.bounds() or (0, 0, 0, 0)
        tol = 1e-6
        assert x0 >= margin - tol and y0 >= margin - tol
        assert x1 <= w - margin + tol and y1 <= h - margin + tol
        assert validate_gcode(write_gcode(result.drawing.layers, PROFILE), PROFILE) == []
