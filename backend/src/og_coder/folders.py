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


SLUG_LIMIT = 60  # characters: a folder or file name well within NTFS and ext4 limits
# names Windows keeps for its devices, whatever their extension: the projects folder is on NTFS
_RESERVED = re.compile(r"(con|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])", re.IGNORECASE)


def slugify(name: str, number: int = 1) -> str:
    """A file or folder name made of a name: lowercase letters, digits, `_` and `-`, at most
    SLUG_LIMIT characters, never a device name of Windows. A `number` above 1 ends it, within
    the limit, so a long name and its numbered copies stay distinct."""
    slug = re.sub(r"[^\w-]+", "-", name.strip().lower()).strip("-") or "projet"
    suffix = f"-{number}" if number > 1 else ""
    slug = slug[: SLUG_LIMIT - len(suffix)].rstrip("-") or "projet"
    if _RESERVED.fullmatch(slug):
        slug += "_"
    return slug + suffix
