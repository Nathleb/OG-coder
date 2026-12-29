"""The files the app writes for the user (EXP-5, PRJ-1, PRJ-4): any name the user gives a file
or a project gives a download, a notebook entry and a project folder, and saving a project
never loses its input."""

import base64
import io
import json
import re
from pathlib import Path
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from og_coder.api import create_app
from og_coder.assets import AssetStore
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
        AssetStore(tmp_path / "fichiers"),
    )
    return TestClient(app)


def open_file(client: TestClient, name: str, data: bytes) -> str:
    res = client.post("/api/import", files={"file": (name, data)})
    assert res.status_code == 200, res.text
    return str(res.json()["doc_id"])


def test_a_paper_keeps_the_gcode_on_it_and_never_leaves_the_machine(client):
    """PAP-1, PAP-2: an A6 sheet lies at the origin; one past the work area is refused."""
    doc = open_file(client, "carre.svg", SVG)
    ask = {"doc_id": doc, "cleanup": {"fit": True, "margin": 5}}
    res = client.post("/api/export/gcode", json={**ask, "paper": {"width": 105, "height": 148}})
    assert res.status_code == 200, res.text
    xs = [float(v) for v in re.findall(r"G1 X([-\d.]+)", res.text)]
    ys = [float(v) for v in re.findall(r"G1 X\S+ Y([-\d.]+)", res.text)]
    assert min(xs) >= 5 and max(xs) == pytest.approx(100, abs=0.01)
    assert min(ys) >= 5 and max(ys) <= 143
    for paper in ({"width": 420, "height": 297}, {"width": 210, "height": 297}):
        res = client.post("/api/export/gcode", json={**ask, "paper": paper})
        assert res.status_code == 422 and "zone utile" in res.text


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


def png(width: int, height: int) -> bytes:
    buf = io.BytesIO()
    Image.new("L", (width, height), 128).save(buf, "PNG")
    return buf.getvalue()


def test_an_input_named_like_the_thumbnail_is_kept(client):
    """PRJ-1: the input copy never shares a name with the project's own files."""
    doc = open_file(client, "apercu.png", png(150, 100))
    thumbnail = "data:image/png;base64," + base64.b64encode(png(10, 10)).decode()
    saved = client.post(
        "/api/projects",
        json={"doc_id": doc, "name": "p", "settings": {}, "thumbnail": thumbnail},
    ).json()
    opened = client.post(f"/api/projects/{saved['slug']}/open").json()
    assert opened["document"]["name"] == "apercu.png"
    asset = opened["settings"]["images"]["image"]["asset"]
    image = Image.open(io.BytesIO(client.get(f"/api/source/{asset}.jpg?size=300").content))
    assert image.size == (300, 200)


def test_an_older_project_reads_its_input_under_its_own_name(client, tmp_path):
    folder = tmp_path / "projects" / "ancien"
    folder.mkdir(parents=True)
    (folder / "dessin.svg").write_bytes(SVG)
    project = {
        "name": "Ancien",
        "input": "dessin.svg",
        "settings": {},
        "created": "",
        "updated": "",
    }
    (folder / "project.json").write_text(json.dumps(project))
    opened = client.post("/api/projects/ancien/open")
    assert opened.status_code == 200, opened.text
    doc, settings = opened.json()["document"], opened.json()["settings"]
    assert doc["name"] == "dessin.svg"
    before = client.post("/api/process", json={"doc_id": doc["doc_id"], **settings}).json()
    assert before["after"]["total"]["traces"] == 1
    # saved again in the new form, it keeps what it was, and opens the same
    client.post(
        "/api/projects", json={"doc_id": doc["doc_id"], "slug": "ancien", "settings": settings}
    )
    assert json.loads((folder / "project.v1.json").read_text()) == project
    assert (folder / "dessin.svg").read_bytes() == SVG
    assert [p.read_bytes() for p in (folder / "fichiers").iterdir()] == [SVG]
    again = client.post("/api/projects/ancien/open").json()
    assert again["settings"] == settings


@pytest.mark.parametrize("kind", ["gcode", "svg"])
def test_an_empty_drawing_is_not_exported(client, tmp_path, kind):
    """Nothing to draw: the export is refused, and the notebook gets no entry."""
    empty = b'<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm"></svg>'
    doc = open_file(client, "vide.svg", empty)
    assert client.post("/api/export/check", json={"doc_id": doc}).json()["empty"] is True
    res = client.post(f"/api/export/{kind}", json={"doc_id": doc})
    assert res.status_code == 422 and "vide" in res.json()["detail"]
    assert client.get("/api/notebook").json() == []


def test_the_pen_box_names_the_layers_of_the_export(tmp_path):
    """STY-1, STY-2: a layer drawn with a pen of the box is named after it in the SVG; the
    box is the user's, kept between sessions."""
    from og_coder.pens import PenBox
    from og_coder.profiles import ProfileStore

    app = create_app(
        store=ProfileStore(tmp_path / "profiles.json"),
        asset_store=AssetStore(tmp_path / "fichiers"),
        pen_box=PenBox(tmp_path / "stylos.json"),
    )
    client = TestClient(app)
    box = [{"id": "sepia", "name": "Sépia 0,3", "color": "#704214", "width": 0.3}]
    assert client.put("/api/pens", json=box).status_code == 200
    assert client.get("/api/pens").json() == box
    assert client.put("/api/pens", json=box + box).status_code == 422  # one id, one pen
    doc = client.post("/api/sheets", json={"name": "stylos"}).json()["doc_id"]
    couche = {"uid": "a", "effect": {"id": "shape", "params": {}}, "pen": 3}
    settings = {
        "doc_id": doc,
        "composition": [couche],
        "pens": {"3": {"box": "sepia", "name": "Sépia 0,3", "color": "#704214"}},
    }
    assert client.post("/api/export/gcode", json=settings).status_code == 200
    svg = client.post("/api/export/svg", json=settings)
    assert "Sépia 0,3" in svg.text and "#704214" in svg.text.lower()
