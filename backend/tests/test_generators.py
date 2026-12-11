"""TST-2 and TST-5: generators on synthetic images, and their computing time."""

import time

import numpy as np
from scipy import ndimage

from og_coder.generators import CENTERLINE, CONTOURS
from og_coder.model import line_length


def square(size: int = 600, side: int = 200) -> np.ndarray:
    gray = np.ones((size, size), dtype=np.float32)
    a = (size - side) // 2
    gray[a : a + side, a : a + side] = 0.0
    return gray


def test_black_square_gives_one_closed_contour_of_its_perimeter():
    lines = CONTOURS.run(square(), CONTOURS.values({}))
    assert len(lines) == 1
    assert abs(lines[0][0] - lines[0][-1]) < 1e-9
    assert abs(line_length(lines[0]) - 4 * 200) < 4 * 200 * 0.01


def test_white_image_gives_no_line():
    assert CONTOURS.run(np.ones((300, 300), dtype=np.float32), CONTOURS.values({})) == []


def test_same_input_same_output():
    rng = np.random.default_rng(0)
    gray = rng.random((300, 300)).astype(np.float32)
    a = CONTOURS.run(gray, CONTOURS.values({"specks": 20}))
    b = CONTOURS.run(gray, CONTOURS.values({"specks": 20}))
    assert len(a) == len(b) and all(np.array_equal(x, y) for x, y in zip(a, b, strict=True))


def blobs(size: int = 600) -> np.ndarray:
    """Smoothed noise: dark and light patches, closer to an engraving than raw noise."""
    noise = np.random.default_rng(1).random((size, size))
    gray = ndimage.gaussian_filter(noise, 3)
    return ((gray - gray.min()) / np.ptp(gray)).astype(np.float32)


def test_contours_at_600_px_under_one_second():  # APE-6
    gray = blobs()
    start = time.perf_counter()
    CONTOURS.run(gray, CONTOURS.values({}))
    assert time.perf_counter() - start < 1.0


def test_black_bar_gives_one_centre_line_along_it():
    gray = np.ones((200, 400), dtype=np.float32)
    gray[95:106, 50:350] = 0.0  # 300 px long, 11 px thick
    lines = CENTERLINE.run(gray, CENTERLINE.values({}))
    assert len(lines) == 1
    assert abs(lines[0].imag.mean() - 100.5) < 1
    assert 280 < line_length(lines[0]) <= 300


def test_centerline_white_image_and_determinism():
    assert CENTERLINE.run(np.ones((100, 100), dtype=np.float32), CENTERLINE.values({})) == []
    gray = blobs(200)
    a = CENTERLINE.run(gray, CENTERLINE.values({}))
    b = CENTERLINE.run(gray, CENTERLINE.values({}))
    assert len(a) == len(b) and all(np.array_equal(x, y) for x, y in zip(a, b, strict=True))
