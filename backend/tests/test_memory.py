"""The server's memory stays bounded and a cancel stops what runs (#43, ARC-3, GEN-5): the
machine is shared, and an unbounded server once took WSL down."""

import io
import threading
import time

import numpy as np
import pytest
from PIL import Image

from og_coder.effects import EFFECTS
from og_coder.generators import clamp_values
from og_coder.image import MAX_SIDE, load
from og_coder.progress import Cancelled, Jobs, in_worker, interruptible
from og_coder.sketch import Sheet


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


def test_a_cancel_stops_the_growth_kernel():
    """GEN-5: a start off the sheet piles the nodes in a few cells, where one step of the
    compiled kernel takes seconds; a cancel still stops it within a second."""
    growth = EFFECTS["growth"]
    sheet = Sheet(297.0, 210.0)
    small = clamp_values(growth.params, {"iterations": 10})
    growth.draw(sheet, small, np.random.default_rng(1))  # compiled out of the timing
    piled = clamp_values(growth.params, {"cx": -50.0, "nodes": 200000})
    jobs = Jobs()
    job = jobs.start("growth")  # the job of this thread until finished
    threading.Timer(0.3, job.cancel).start()
    start = time.monotonic()
    try:
        with pytest.raises(Cancelled), interruptible():
            growth.draw(sheet, piled, np.random.default_rng(1))
    finally:
        jobs.finish("growth", job)
    assert time.monotonic() - start < 1.5
