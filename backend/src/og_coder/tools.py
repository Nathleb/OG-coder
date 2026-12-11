"""External tools of the current chain, as installed in WSL (ARC-6)."""

from __future__ import annotations

import shutil
import subprocess
from importlib.metadata import PackageNotFoundError, version

from pydantic import BaseModel


class ToolStatus(BaseModel):
    name: str
    command: str | None  # executable to call, None when missing
    version: str | None


def _first_line(cmd: list[str]) -> str | None:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    text = (out.stdout or out.stderr).strip()
    return text.splitlines()[0] if text else None


def imagemagick() -> ToolStatus:
    """`magick` for ImageMagick 7, `convert` for ImageMagick 6."""
    for command in ("magick", "convert"):
        if shutil.which(command):
            return ToolStatus(
                name="imagemagick", command=command, version=_first_line([command, "-version"])
            )
    return ToolStatus(name="imagemagick", command=None, version=None)


def autotrace() -> ToolStatus:
    if not shutil.which("autotrace"):
        return ToolStatus(name="autotrace", command=None, version=None)
    return ToolStatus(
        name="autotrace", command="autotrace", version=_first_line(["autotrace", "-version"])
    )


def vpype_status() -> ToolStatus:
    try:
        return ToolStatus(name="vpype", command="vpype", version=version("vpype"))
    except PackageNotFoundError:
        return ToolStatus(name="vpype", command=None, version=None)


def all_tools() -> list[ToolStatus]:
    return [imagemagick(), autotrace(), vpype_status()]
