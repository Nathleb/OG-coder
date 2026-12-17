"""The files the app writes for the user (EXP-5, PRJ-1, PRJ-4): any name the user gives a file
or a project gives a download, a notebook entry and a project folder, and saving a project
never loses its input."""

from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from og_coder.api import create_app
from og_coder.notebook import Notebook
from og_coder.profiles import ProfileStore
from og_coder.projects import PresetStore, ProjectStore
from og_coder.sketch import SketchStore
from og_coder.thumbs import SketchThumbs

SVG = (
    b'<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" viewBox="0 0 100 100">'
    b'<path d="M10 10 L90 10 L90 90 L10 90 Z" stroke="black" fill="none"/></svg>'
)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    app = create_app(
        ProfileStore(tmp_path / "profiles.json"),
        ProjectStore(tmp_path / "projects"),
        PresetStore(tmp_path / "presets.json"),
        Notebook(tmp_path / "Carnet"),
        SketchStore(tmp_path / "Sketches"),
        SketchThumbs(tmp_path / "thumbs"),
    )
    return TestClient(app)


def open_file(client: TestClient, name: str, data: bytes) -> str:
    res = client.post("/api/import", files={"file": (name, data)})
    assert res.status_code == 200, res.text
    return str(res.json()["doc_id"])


@pytest.mark.parametrize("name", ["cœur.svg", "絵.svg", "é" * 125 + ".svg", "con.svg"])
@pytest.mark.parametrize("kind", ["gcode", "svg"])
def test_any_file_name_exports_and_joins_the_notebook(client, tmp_path, name, kind):
    doc = open_file(client, name, SVG)
    res = client.post(f"/api/export/{kind}", json={"doc_id": doc})
    assert res.status_code == 200, res.text
    disposition = res.headers["content-disposition"]
    utf8 = unquote(disposition.split("filename*=UTF-8''")[1])
    assert utf8.startswith(Path(name).stem[:20])
    entries = client.get("/api/notebook").json()
    assert len(entries) == 1 and entries[0]["document"] == name
    assert [p.name for p in (tmp_path / "Carnet").iterdir()] == [entries[0]["id"]]


@pytest.mark.parametrize("name", ["x" * 300, "con", "NUL", "com1", "Lpt9", "point final..."])
def test_any_project_name_becomes_a_project(client, tmp_path, name):
    doc = open_file(client, "a.svg", SVG)
    for _ in range(2):  # the second one gets a folder of its own
        res = client.post("/api/projects", json={"doc_id": doc, "name": name, "settings": {}})
        assert res.status_code == 200, res.text
    folders = sorted(p.name for p in (tmp_path / "projects").iterdir())
    assert len(folders) == 2
    for folder in folders:
        assert len(folder) <= 60
        assert folder.split(".")[0].lower() not in {"con", "nul", "com1", "lpt9"}
        assert not folder.endswith((".", " "))
