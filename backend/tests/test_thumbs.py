"""The thumbnail of a sketch of the folder: a PNG, kept on disk, 404 when it fails."""

from pathlib import Path

from fastapi.testclient import TestClient

from og_coder.api import create_app
from og_coder.notebook import Notebook
from og_coder.profiles import ProfileStore
from og_coder.projects import PresetStore, ProjectStore
from og_coder.sketch import SketchStore
from og_coder.thumbs import SketchThumbs


def test_sketch_thumbnail_is_a_png_kept_on_disk(tmp_path: Path) -> None:
    sketches = SketchStore(tmp_path / "Sketches")
    cache = tmp_path / "thumbs"
    app = create_app(
        ProfileStore(tmp_path / "profiles.json"),
        ProjectStore(tmp_path / "projects"),
        PresetStore(tmp_path / "presets.json"),
        Notebook(tmp_path / "Carnet"),
        sketches,
        SketchThumbs(cache),
    )
    client = TestClient(app)
    res = client.get("/api/sketches/spirales.py/thumbnail")
    assert res.status_code == 200
    assert res.headers["content-type"] == "image/png"
    assert res.content.startswith(b"\x89PNG")
    assert len(list(cache.glob("*.png"))) == 1

    (tmp_path / "Sketches" / "broken.py").write_text("def draw(sheet, p, rng):\n    1 / 0\n")
    assert client.get("/api/sketches/broken.py/thumbnail").status_code == 404
    assert client.get("/api/sketches/missing.py/thumbnail").status_code == 404
