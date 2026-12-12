"""GNR-5 and GEN-2: the shipped sketches run, stay on the sheet and repeat with a seed."""

from importlib import resources

import numpy as np
import pytest

from og_coder.sketch import Sheet, load_sketch, run_sketch

GALLERY = sorted(
    item.name
    for item in (resources.files("og_coder") / "sketches").iterdir()
    if item.name.endswith(".py")
)


@pytest.mark.parametrize("name", GALLERY)
def test_gallery_sketch_draws_on_the_sheet_and_repeats(name: str) -> None:
    code = (resources.files("og_coder") / "sketches" / name).read_text("utf-8")
    sketch = load_sketch(code, name)

    def draw(seed: int) -> list[np.ndarray]:
        return run_sketch(sketch, {"seed": seed}, Sheet(300, 210), name).all_lines()

    lines = draw(3)
    pts = np.concatenate(lines)
    assert lines
    assert pts.real.min() >= 0 and pts.real.max() <= 300
    assert pts.imag.min() >= 0 and pts.imag.max() <= 210
    again = draw(3)
    assert all(np.array_equal(a, b) for a, b in zip(lines, again, strict=True))
