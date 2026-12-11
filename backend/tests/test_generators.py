"""TST-2 and TST-5: generators on synthetic images, and their computing time."""

import time

import numpy as np
from scipy import ndimage

from og_coder.generators import CENTERLINE, CONTOURS, HATCHING, LEVELS, zone_mask
from og_coder.model import line_length


def square(size: int = 600, side: int = 200) -> np.ndarray:
    gray = np.ones((size, size), dtype=np.float32)
    a = (size - side) // 2
    gray[a : a + side, a : a + side] = 0.0
    return gray


def test_black_square_gives_one_closed_contour_of_its_perimeter():
    lines = CONTOURS.generate(square(), {})
    assert len(lines) == 1
    assert abs(lines[0][0] - lines[0][-1]) < 1e-9
    assert abs(line_length(lines[0]) - 4 * 200) < 4 * 200 * 0.01


def test_white_image_gives_no_line():
    assert CONTOURS.generate(np.ones((300, 300), dtype=np.float32), {}) == []


def test_same_input_same_output():
    rng = np.random.default_rng(0)
    gray = rng.random((300, 300)).astype(np.float32)
    a = CONTOURS.generate(gray, {"specks": 20})
    b = CONTOURS.generate(gray, {"specks": 20})
    assert len(a) == len(b) and all(np.array_equal(x, y) for x, y in zip(a, b, strict=True))


def blobs(size: int = 600) -> np.ndarray:
    """Smoothed noise: dark and light patches, closer to an engraving than raw noise."""
    noise = np.random.default_rng(1).random((size, size))
    gray = ndimage.gaussian_filter(noise, 3)
    return ((gray - gray.min()) / np.ptp(gray)).astype(np.float32)


def test_contours_at_600_px_under_one_second():  # APE-6
    gray = blobs()
    start = time.perf_counter()
    CONTOURS.generate(gray, {})
    assert time.perf_counter() - start < 1.0


def test_black_bar_gives_one_centre_line_along_it():
    gray = np.ones((200, 400), dtype=np.float32)
    gray[95:106, 50:350] = 0.0  # 300 px long, 11 px thick
    lines = CENTERLINE.generate(gray, {})
    assert len(lines) == 1
    assert abs(lines[0].imag.mean() - 100.5) < 1
    assert 280 < line_length(lines[0]) <= 300


def test_centerline_white_image_and_determinism():
    assert CENTERLINE.generate(np.ones((100, 100), dtype=np.float32), {}) == []
    gray = blobs(200)
    a = CENTERLINE.generate(gray, {})
    b = CENTERLINE.generate(gray, {})
    assert len(a) == len(b) and all(np.array_equal(x, y) for x, y in zip(a, b, strict=True))


def test_hatching_density_follows_the_grey():
    # left side dark, right side light: more ink on the left
    gray = np.tile(np.linspace(0.0, 1.0, 400, dtype=np.float32), (300, 1))
    lines = HATCHING.generate(gray, {"angle": 90, "spacing": 4})
    ink = np.zeros(4)
    for ln in lines:
        quarter = min(int(ln[0].real // 100), 3)
        ink[quarter] += line_length(ln)
    assert ink[0] > ink[1] > ink[2] > ink[3]


def test_zone_limits_a_generator_to_a_band_of_grey():
    gray = np.tile(np.linspace(0.0, 1.0, 400, dtype=np.float32), (100, 1))
    zone = zone_mask(gray, darker_than=60, lighter_than=40)  # columns 160 to 240
    lines = HATCHING.generate(gray, {"angle": 90, "spacing": 2, "follow": False}, zone)
    xs = np.concatenate([ln.real for ln in lines])
    assert lines and xs.min() >= 159 and xs.max() <= 241


def test_levels_give_one_curve_per_level_on_a_gradient():
    gray = np.tile(np.linspace(0.0, 1.0, 200, dtype=np.float32), (100, 1))
    lines = LEVELS.generate(gray, {"levels": 5, "low": 10, "high": 90})
    assert len(lines) == 5


def test_settings_saved_with_one_generator_become_one_layer():
    from og_coder.projects import Settings

    old = {"generator": {"id": "contours", "params": {"threshold": 40}}}
    layers = Settings.model_validate(old).layers
    assert len(layers) == 1 and layers[0].generators[0].id == "contours"
