"""The server's memory stays bounded and a cancel stops what runs (#43, ARC-3, GEN-5): the
machine is shared, and an unbounded server once took WSL down."""

import io
import threading
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from og_coder.api import MAX_DOCUMENTS, create_app
from og_coder.assets import AssetStore
from og_coder.cache import ARRAY_OVERHEAD, CacheMemory, Lru
from og_coder.effects import EFFECTS
from og_coder.generators import clamp_values
from og_coder.image import MAX_SIDE, load
from og_coder.memory_guard import MemoryGuard
from og_coder.notebook import Notebook
from og_coder.profiles import ProfileStore
from og_coder.progress import Cancelled, Jobs, TooMuchMemory, in_worker, interruptible
from og_coder.projects import PresetStore, ProjectStore
from og_coder.sketch import Sheet, SketchStore
from og_coder.thumbs import SketchThumbs


def test_the_caches_of_every_document_share_one_byte_budget():
    entry = 1000 + ARRAY_OVERHEAD  # an array of 1000 bytes
    memory = CacheMemory(limit=3 * entry)
    a, b = Lru(10, memory), Lru(10, memory)
    a.put("1", np.zeros(125))
    b.put("2", np.zeros(125))
    a.put("3", np.zeros(125))
    assert a.peek("1") is not None  # used again: now the most recent
    b.put("4", np.zeros(125))  # past the budget: the least recently used goes, in b
    assert b.peek("2") is None and a.peek("1") is not None and b.peek("4") is not None
    assert memory.total == 3 * entry
    a.release()
    assert memory.total == entry and a.peek("3") is None
    b.put("big", np.zeros(1000))  # larger than the budget alone: kept, the rest goes
    assert b.peek("big") is not None and b.peek("4") is None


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


def svg(size: int) -> bytes:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="100mm" height="100mm" '
        f'viewBox="0 0 100 100"><path d="M10 10 L{size} 10" stroke="black"/></svg>'
    ).encode()


def test_the_least_recently_used_documents_are_freed(client):
    ids = []
    for k in range(MAX_DOCUMENTS + 1):
        res = client.post("/api/import", files={"file": (f"d{k}.svg", svg(20 + k))})
        ids.append(res.json()["doc_id"])
        if k == 0:
            first = ids[0]
        else:  # the first document, used after each import, stays
            assert client.post("/api/process", json={"doc_id": first}).status_code == 200
    lost = client.post("/api/process", json={"doc_id": ids[1]})
    assert lost.status_code == 404 and lost.json()["detail"].startswith("Document inconnu")
    again = client.post("/api/import", files={"file": ("d1.svg", svg(21))}).json()["doc_id"]
    assert again != ids[1]  # a freed document is read again, under a new id


def test_a_sketch_opened_again_finds_its_document(client):
    doc = client.post("/api/sketches", json={"name": "essai"}).json()
    name = doc["name"]
    assert client.post(f"/api/sketches/{name}/open").json()["doc_id"] == doc["doc_id"]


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


def test_past_its_limits_the_memory_guard_stops_what_runs_then_the_server():
    """A computation that grows without end is stopped with its reason and the caches
    emptied; one that still grows, out of reach of a cancel, takes the server down before
    the system kills it and other programs with it."""
    caches = CacheMemory()
    kept = Lru(4, caches)
    kept.put("grey", np.zeros(1000))
    used, left = [100], []
    jobs = Jobs()
    job = jobs.start("doc")
    try:
        guard = MemoryGuard(
            jobs, soft=1000, hard=2000, resident=lambda: used[0], leave=left.append, caches=caches
        )
        guard.check()
        job.tick("below the limit")
        assert kept.peek("grey") is not None
        used[0] = 1500
        guard.check()
        with pytest.raises(TooMuchMemory, match="mémoire"):
            job.tick("past the soft limit")
        assert kept.peek("grey") is None and caches.total == 0 and not left
        # memory not given back yet stops nothing more; growing again, it does
        later = jobs.start("other")
        guard.check()
        later.tick("the memory has not grown")
        used[0] = 1600
        guard.check()
        with pytest.raises(TooMuchMemory):
            later.tick("grown since the guard acted")
        jobs.finish("other", later)
        used[0] = 2500
        guard.check()
        assert left == [3]
    finally:
        jobs.finish("doc", job)
