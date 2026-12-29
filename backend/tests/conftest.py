"""No test touches the user's own files: whatever store a test leaves at its default (the
projects, the notebook, the sketches, the pen box) lives in a folder of that test."""

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def own_folders(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> Path:
    home = tmp_path_factory.mktemp("home")
    monkeypatch.setenv("OG_CODER_PROJECTS_DIR", str(home / "projects"))
    monkeypatch.setenv("OG_CODER_CONFIG_DIR", str(home / "config"))
    return home
