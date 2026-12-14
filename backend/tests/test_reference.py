"""TST-4 reference file, with the TST-3 properties checked on the same output.

Regenerate the expected file on purpose with: OG_CODER_UPDATE_REFERENCE=1 uv run pytest
"""

import os
from pathlib import Path

import numpy as np

from og_coder.cleanup import CleanupParams, clean_lines, run_cleanup
from og_coder.gcode import validate_gcode, write_gcode
from og_coder.importers import import_svg
from og_coder.model import line_length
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


def test_merge_leaves_no_line_shorter_than_the_minimum():
    """TST-3: the merge (OPT-1) cuts a line where another one's end lands in its middle;
    no piece drawn alone may be shorter than the minimum length (NET-2)."""
    ends = [
        (8.4 + 15.6j, 3.6 + 9.3j),
        (18.5 + 10.8j, 27.5 + 5.7j),
        (5.5 + 6.2j, 16.5 + 9.7j),
        (1.2 + 18.3j, 10 + 23.9j),
        (6.2 + 18.6j, 6.8 + 10.4j),
        (14.4 + 8.7j, 6.3 + 10.8j),
    ]
    lines = [np.array(pair) for pair in ends]
    params = CleanupParams(simplify=0, min_length=1.7, merge_tolerance=0.3)
    kept, _ = clean_lines(lines, params)
    assert kept and all(line_length(ln) >= params.min_length for ln in kept)
