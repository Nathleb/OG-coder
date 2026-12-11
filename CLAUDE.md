# OG-coder

Turns an SVG or a G-code file (later an image) into G-code for the CDLC 1035 pen plotter (Grbl 1.1f with servo), with a preview of the result. One user, local, under WSL; the browser on Windows is the interface.

## Rules reference

`docs/specs/spec.md` is the rules reference. Rules have IDs (MAC-1, NET-7, ...). Its roadmap maps one GitHub issue per line. Never change it without the user's approval.

There is no acceptance repo for this project.

## Working mode (user decisions)

- Full autonomy: pick sensible defaults, report choices and gaps at the end instead of asking mid-task.
- Tests: the minimum. Only what guards the machine and the paper: the G-code validator (TST-1), the reference file and output properties (TST-3, TST-4). No TDD ceremony, no frontend tests, no Playwright.
- Pens, paper, drying (STY, CAL, PAP) are out of scope until the user asks.
- Code, comments, commits and docs in English; the UI is in French.

## Commands

```sh
./og-coder                      # build the UI if needed, start the server, open the Windows browser
./og-coder --no-browser --port 8765

# backend (in backend/)
uv run pytest
uv run ruff check && uv run ruff format --check
uv run mypy src
OG_CODER_UPDATE_REFERENCE=1 uv run pytest   # regenerate tests/data/reference.gcode on purpose

# frontend (in frontend/)
npm run dev                     # Vite on :5173, proxies /api to the backend on :8765
npm run lint && npm run typecheck && npm run build
```

CI (`.github/workflows/ci.yml`) runs the same checks.

## Architecture

- `backend/src/og_coder/`: FastAPI server (Python 3.12, uv).
  - `model.py`: `Drawing` of `Layer`s; lines are complex numpy arrays in mm, page space (origin top-left, Y down).
  - `importers.py`: SVG via vpype (top-level groups become layers), G-code parser (Y flipped with the profile height).
  - `cleanup.py`: the pipeline fit -> group -> smooth/simplify -> overlaps -> min length -> merge -> sort/reloop. `merge_lines` and `sort_lines` reimplement vpype's linemerge and linesort with one KD-tree, about 100 times faster on large files.
  - `stats.py`, `lift_target.py`, `gcode.py` (writer and validator, shared with the tests), `svg_export.py`, `profiles.py` (JSON in `~/.config/og-coder/`, or `OG_CODER_CONFIG_DIR`), `tools.py` (magick, autotrace, vpype detection).
  - `api.py`: imported documents live in memory; every request recomputes from the import.
- `frontend/`: Vite, React, TypeScript. `Preview.tsx` draws on a canvas in mm with zoom and pan; `Histogram.tsx`; `api.ts` mirrors the backend models.
- G-code export always goes through `validate_gcode`; on any issue the API answers 422 and nothing is written (EXP-5).

## Environment

- WSL Ubuntu 24.04. ImageMagick 7 (`magick`) is installed. autotrace has no Ubuntu 24.04 package and its GitHub releases are Windows-only: it has to be built from source with sudo, by the user.
- vpype is a Python dependency of the backend, not a system tool.
