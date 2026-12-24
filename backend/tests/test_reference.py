"""TST-4 reference files, with the TST-3 properties checked on the same output.

Regenerate the expected files on purpose with: OG_CODER_UPDATE_REFERENCE=1 uv run pytest
"""

import os
from pathlib import Path

import numpy as np
import pytest

from og_coder.assets import AssetStore
from og_coder.cleanup import CleanupParams, clean_lines, place, run_cleanup
from og_coder.documents import Document
from og_coder.gcode import validate_gcode, write_gcode
from og_coder.image import ImageParams
from og_coder.importers import import_svg
from og_coder.legacy import upgrade
from og_coder.model import Drawing, Layer, line_length
from og_coder.profiles import DEFAULT_PROFILE as PROFILE
from og_coder.projects import ProjectFile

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


# an image project saved with layers, before they were couches (CMP-7): a contour, a band of
# grey and two colours (GEN-4, GEN-12)
IMAGE_PROJECT = {
    "name": "Référence",
    "input": "reference_image.png",
    "created": "",
    "updated": "",
    "settings": {
        "cleanup": PRESET.model_dump(),
        "image": {"resolution": 240},
        "layers": [
            {"name": "Contours", "generators": [{"id": "contours", "params": {"threshold": 50}}]},
            {
                "name": "Rouge",
                "color": "#dc1e1e",
                "generators": [{"id": "hatching", "params": {"spacing": 3, "follow": False}}],
            },
            {
                "name": "Tons moyens",
                "darker_than": 70,
                "lighter_than": 30,
                "generators": [{"id": "levels", "params": {"levels": 4}}],
            },
            {
                "name": "Bleu",
                "color": "#1e28c8",
                "generators": [
                    {"id": "hatching", "params": {"spacing": 4, "angle": 0, "follow": False}}
                ],
            },
        ],
    },
}


def produce_project(project: dict, root: Path) -> str:
    """The G-code of a project saved before a document was a sheet of couches."""
    store, sheet = AssetStore(root), (PROFILE.width, PROFILE.height)
    old = ProjectFile.model_validate(project)
    settings = upgrade(old, lambda name: (DATA / name).read_bytes(), store, sheet)
    doc = Document(old.name, "sheet", store)
    src = doc.source(
        sheet,
        images=settings.images,
        composition=settings.composition,
        cleanup=settings.cleanup,
    )
    if settings.images:
        assert settings.images["image"].params == ImageParams(resolution=240)
    return write_gcode(doc.cleaned(src, settings.cleanup, sheet).drawing.layers, PROFILE)


@pytest.mark.parametrize("rotation", [0, 30])
def test_an_older_svg_project_keeps_its_lines_in_place(tmp_path, rotation):
    """An SVG project saved before CMP-7: its placement becomes its couche's, and every point
    stays where it was on the paper."""
    cleanup = PRESET.model_copy(update={"rotation": rotation, "align": "tl", "offset_x": 7})
    project = {**IMAGE_PROJECT, "input": "reference.svg"}
    project["settings"] = {"cleanup": cleanup.model_dump(), "image": {}}
    store, sheet = AssetStore(tmp_path), (PROFILE.width, PROFILE.height)
    old = ProjectFile.model_validate(project)
    settings = upgrade(old, lambda name: (DATA / name).read_bytes(), store, sheet)
    src = Document(old.name, "sheet", store).source(sheet, composition=settings.composition)
    now, _ = place(src.drawing, settings.cleanup, sheet, src.frame)
    was, _ = place(import_svg((DATA / "reference.svg").read_text()), cleanup, sheet)
    pairs = list(zip(now.all_lines(), was.all_lines(), strict=True))
    assert pairs and all(np.allclose(a, b, atol=1e-6) for a, b in pairs)


def test_image_reference_gcode(tmp_path):
    """An image whose layers became couches gives the G-code it gave as layers."""
    text = produce_project(IMAGE_PROJECT, tmp_path)
    expected = DATA / "reference_image.gcode"
    if os.environ.get("OG_CODER_UPDATE_REFERENCE"):
        expected.write_text(text)
    assert text == expected.read_text()
    assert validate_gcode(text, PROFILE) == []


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


def test_fit_frames_the_content_and_keeps_what_passes_it_on_the_paper():
    """PLA-3, PLA-4: a sketch that draws past its own sheet is not cut at that frame:
    fitting puts the frame inside the margins, what passes it stays while it is on the
    paper, the rest is cut at the sheet's edge, and the G-code passes."""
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
        assert x0 >= -tol and y0 >= -tol and x1 <= w + tol and y1 <= h + tol
        assert x0 < margin and y0 < margin  # past the frame, in the margins: kept
        fx0, fy0, fx1, fy1 = result.transform.frame((0.0, 0.0, w, h))
        assert fx0 >= margin - tol and fy0 >= margin - tol
        assert fx1 <= w - margin + tol and fy1 <= h - margin + tol
        assert validate_gcode(write_gcode(result.drawing.layers, PROFILE), PROFILE) == []


def test_a_shift_of_the_layout_keeps_what_it_brings_onto_the_paper():
    """PLA-3: a line past the document's frame that the layout's shift brings onto the
    sheet is drawn there; only what stays past the sheet's edge is cut."""
    w, h = PROFILE.width, PROFILE.height
    drawing = Drawing([Layer(1, "a", [np.array([-15 + 100j, 40 + 100j])])])
    params = CleanupParams(fit=False, offset_x=20.0)
    result = run_cleanup(drawing, params, (w, h), frame=(0.0, 0.0, w, h))
    x0, _, x1, _ = result.drawing.bounds() or (0, 0, 0, 0)
    assert x1 - x0 == pytest.approx(55, abs=0.01)  # all of it, now from 5 to 60 mm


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


def test_steps_past_their_budget_are_skipped_and_the_output_still_passes():
    """OPT-5, TST-3: overlaps, merge and ordering abandoned past their time budget let their
    input through: the result is still inside the sheet, without short lines, and says
    which steps were skipped."""
    drawing = import_svg((DATA / "reference.svg").read_text())
    params = PRESET.model_copy(update={"merge_tolerance": 0.3})
    result = run_cleanup(drawing, params, (PROFILE.width, PROFILE.height), budget=0)
    assert result.skipped == ["overlaps", "merge", "sort"]
    assert len(result.warnings) == 3 and "Fusion abandonnée" in result.warnings[1]
    skipped = {st.id for st in result.steps if st.skipped}
    assert skipped == {"overlaps", "merge"}
    lines = result.drawing.all_lines()
    assert validate_gcode(write_gcode(result.drawing.layers, PROFILE), PROFILE) == []
    assert lines and all(line_length(ln) >= params.min_length for ln in lines)
    assert run_cleanup(drawing, params, (PROFILE.width, PROFILE.height)).skipped == []
