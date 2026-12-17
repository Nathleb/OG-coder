"""The server's memory stays bounded and a cancel stops what runs (#43, ARC-3, GEN-5): the
machine is shared, and an unbounded server once took WSL down."""

import io
import time

import numpy as np
import pytest
from PIL import Image

from og_coder.image import MAX_SIDE, load
from og_coder.progress import Cancelled, in_worker


def test_a_large_image_is_kept_at_the_working_size_limit():
    rgba = np.zeros((10, MAX_SIDE + 400, 4), np.uint8)
    rgba[:, : MAX_SIDE // 2] = (0, 0, 0, 255)  # opaque black, then transparent
    data = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(data, "PNG")
    rgb, transparent = load(data.getvalue())
    assert rgb.size == (MAX_SIDE, 9) and transparent is not None
    assert transparent.size == rgb.size


def test_a_cancel_stops_waiting_for_a_library_call():
    stop = time.monotonic() + 0.2

    def tick(_stage: str, _fraction: float | None) -> None:
        if time.monotonic() > stop:
            raise Cancelled

    start = time.monotonic()
    with pytest.raises(Cancelled):
        in_worker(lambda: time.sleep(3), tick, "test", None)
    assert time.monotonic() - start < 1.0
