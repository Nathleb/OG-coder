"""OG-coder: image or SVG to G-code for a pen plotter."""

from __future__ import annotations

import argparse
import shutil
import subprocess
import threading
import webbrowser


def open_browser(url: str) -> None:
    """Open the Windows browser from WSL (ARC-6), or the default browser elsewhere."""
    explorer = shutil.which("explorer.exe")
    if explorer:
        subprocess.Popen([explorer, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        webbrowser.open(url)


def main() -> None:
    """ARC-4: one command starts the server and opens the interface."""
    import uvicorn

    from .api import create_app

    parser = argparse.ArgumentParser(prog="og-coder")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    url = f"http://localhost:{args.port}"
    from .effects import warm_up as warm_up_effects
    from .techniques import warm_up

    def warm() -> None:
        warm_up()
        warm_up_effects()

    threading.Thread(target=warm, daemon=True).start()
    if not args.no_browser:
        threading.Timer(1.0, open_browser, [url]).start()
    uvicorn.run(create_app(), host="127.0.0.1", port=args.port)
