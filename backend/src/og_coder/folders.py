"""Where the user's files live: projects, notebook and sketches."""

from __future__ import annotations

import getpass
import os
import re
from pathlib import Path


def projects_dir() -> Path:
    """`OG_CODER_PROJECTS_DIR`, else Documents/OG-coder on Windows (seen from WSL), else home."""
    env = os.environ.get("OG_CODER_PROJECTS_DIR")
    if env:
        return Path(env)
    documents = Path("/mnt/c/Users") / getpass.getuser() / "Documents"
    if documents.is_dir():
        return documents / "OG-coder"
    return Path.home() / "OG-coder-projets"


def slugify(name: str) -> str:
    slug = re.sub(r"[^\w-]+", "-", name.strip().lower()).strip("-")
    return slug or "projet"
