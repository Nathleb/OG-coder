"""TST-1: the validator refuses what could harm the machine or the sheet."""

import numpy as np
import pytest

from og_coder.gcode import validate_gcode, write_gcode
from og_coder.importers import import_gcode
from og_coder.model import Layer
from og_coder.profiles import DEFAULT_PROFILE as PROFILE

SQUARE = np.array([10 + 10j, 50 + 10j, 50 + 50j, 10 + 50j, 10 + 10j])


def rules(text: str) -> set[str]:
    return {issue.rule for issue in validate_gcode(text, PROFILE)}


def test_written_gcode_follows_the_profile_and_passes():
    text = write_gcode([Layer(1, "a", [SQUARE])], PROFILE)
    assert text.startswith("G21\nG90\nM5\nG4 P0.2\n(LAYER 1)\nG0 X10.000 Y200.000\nM3 S1000\n")
    assert text.endswith("M5\nG4 P0.2\nM5\nG4 P0.2\nG0 X0 Y0\n")
    assert validate_gcode(text, PROFILE) == []


def test_mac1_refuses_coordinates_outside_the_work_area():
    text = write_gcode([Layer(1, "a", [SQUARE - 20])], PROFILE)
    assert rules(text) == {"MAC-1"}


def test_mac2_refuses_g1_pen_up_and_g0_pen_down():
    base = "G21\nG90\nF1500\n"
    assert rules(base + "G0 X1 Y1\nG1 X2 Y2\n") == {"MAC-2"}
    assert rules(base + "M3 S1000\nG1 X2 Y2\nG0 X3 Y3\nM5\n") == {"MAC-2"}


def test_tst1_refuses_foreign_commands_missing_feed_and_pen_down_at_end():
    assert rules("G21\nG90\nG28\n") == {"TST-1"}
    assert rules("G21\nG90\nM3\nG1 X1 Y1\nM5\n") == {"TST-1"}
    assert rules("G21\nG90\nM3\nG1 X1 Y1 F1500\n") == {"TST-1"}


def test_layer_servo_and_feed_are_written_and_pass():
    layers = [Layer(1, "a", [SQUARE]), Layer(2, "b", [SQUARE + 5], servo=300, feed=800)]
    text = write_gcode(layers, PROFILE)
    first, second = text.split("(LAYER 2)")
    assert "M3 S1000" in first and "F1500" in first
    assert "M3 S300" in second and "F800" in second and "S1000" not in second
    assert validate_gcode(text, PROFILE) == []


def test_tst1_refuses_servo_beyond_its_range_and_null_feed():
    assert rules("G21\nG90\nM3 S1001\nM5\n") == {"TST-1"}
    assert rules("G21\nG90\nM3 S-1\nM5\n") == {"TST-1"}
    assert rules("G21\nG90\nM3 S500\nG1 X1 Y1 F0\nM5\n") == {"TST-1"}
    narrow = PROFILE.model_copy(update={"servo_max": 255})
    assert validate_gcode("G21\nG90\nM3 S300\nM5\n", narrow) != []


def test_pressure_test_file_passes_and_its_s_words_stay_in_range():
    from og_coder.calibration import PressureTest, pressure_test_gcode

    text = pressure_test_gcode(PressureTest(), PROFILE)
    assert " S550 F" in text  # an S on a G1, pen down (stroke A)
    assert validate_gcode(text, PROFILE) == []
    assert rules(text.replace(" S550 F", " S1200 F")) == {"TST-1"}


def test_gcode_round_trip_keeps_the_lines():
    text = write_gcode([Layer(1, "a", [SQUARE])], PROFILE)
    drawing = import_gcode(text, sheet_height=PROFILE.height)
    assert len(drawing.all_lines()) == 1
    np.testing.assert_allclose(drawing.all_lines()[0], SQUARE, atol=1e-3)


def test_stats_count_the_gcode_lines():
    from og_coder.model import Drawing
    from og_coder.stats import compute_stats

    layers = [Layer(1, "a", [SQUARE, SQUARE + 5])]
    total = compute_stats(Drawing(layers), PROFILE).total
    assert total.gcode_lines == write_gcode(layers, PROFILE).count("\n")
    assert total.segments == 8


def test_gcode_import_draws_arcs_and_reads_m3_anywhere_on_a_line():
    """ENT-3: G2/G3 arcs follow their circle (I, J or R; a full circle in one G2), M3 counts
    wherever it stands on its line, and not inside a comment."""
    text = (
        "(pen up with M3 in a comment) ; M3\n"
        "G21 G90\nG0 X10 Y20\nS1000 M3\nG2 X10 Y20 I10 J0 F500\nM5\n"
        "G0 X0 Y0\nG1 F500 M3\nG3 X20 Y0 R10\nM5\n"
    )
    circle, half = import_gcode(text, sheet_height=PROFILE.height).all_lines()
    centre = 20 + 1j * (PROFILE.height - 20)
    np.testing.assert_allclose(np.abs(circle - centre), 10, atol=1e-6)
    assert circle.real.max() > 29.99 and len(circle) > 50
    # counter-clockwise from (0, 0) to (20, 0): under the chord in machine coordinates
    assert PROFILE.height - half.imag.max() == pytest.approx(-10, abs=0.01)


@pytest.mark.parametrize(
    "text",
    [
        write_gcode([Layer(1, "a", [SQUARE])], PROFILE),
        write_gcode([Layer(1, "a", [SQUARE - 20, SQUARE * 9])], PROFILE),  # off the sheet
        "G1 X1.000 Y2.000 F1500\nG21\nG90\nG1 X1.000 Y2.000 F1500\n",  # before G21, pen up
        "G21\nG90\nM3 S1000\nG1 X1.000 Y2.000 F0\nG1 X-0.002 Y2.000 F1500.5\nM5\n",  # F0, X<0
        "G21\nG90\nM3 S1000\nG1 X1.000 Y2.000 F1500\n",  # ends pen down
    ],
)
def test_a_drawing_move_read_at_once_gets_the_checks_of_any_line(text):
    """The validator reads the writer's drawing moves in one match: a space at the end of
    each line sends them through the general reading, which must say the same."""
    spaced = "".join(line + " \n" for line in text.splitlines())
    assert validate_gcode(text, PROFILE) == validate_gcode(spaced, PROFILE)
