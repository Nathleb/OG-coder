# OG-coder

Turns an image, an SVG or a G-code file into G-code for the CDLC 1035 pen plotter (Grbl 1.1f with servo), with a preview of the result. One user, local, under WSL; the browser on Windows is the interface.

## Rules reference

`docs/specs/spec.md` is the rules reference. Rules have IDs (MAC-1, NET-7, ...). Its roadmap maps one GitHub issue per line. Never change it without the user's approval. Rules already built but not yet approved wait in `docs/spec-proposals.md`, worded for the spec.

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
uv run python scripts/thumbnails.py         # re-render frontend/public/thumbs/ (also: one category or id, --contact sheet.png)

# frontend (in frontend/)
npm run dev                     # Vite on :5173, proxies /api to the backend on :8765
npm run lint && npm run typecheck && npm run build
```

CI (`.github/workflows/ci.yml`) runs the same checks.

## Architecture

- `backend/src/og_coder/`: FastAPI server (Python 3.12, uv).
  - `model.py`: `Drawing` of `Layer`s; lines are complex numpy arrays in mm, page space (origin top-left, Y down). A layer may set its own servo value (S of M3) and drawing speed; sketches give them with `sheet.layer(n, name=, servo=, feed=)`.
  - `importers.py`: SVG via vpype (top-level groups become layers), G-code parser (Y flipped with the profile height).
  - `image.py`: image loading (transparency as white) and preprocessing to a float grey array.
  - `generators.py`: generators declare their parameters (`ParamSpec`) and turn the grey array into lines in pixels; the UI builds its fields from `/api/generators`. A generator with `mm=True` has settings in mm on paper (a pen width): its values get `mm_per_px`, placement included, so a placement change recomputes it. Centreline uses skan, which compiles with numba on first use: the server warms it up at start.
  - `techniques.py`: more generators (flow lines, waves, cross-stitch), `GENERATORS`, the list the UI offers, and `warm_up`, run at start so skan and the numba kernels are compiled before the first computation.
  - `stipple.py`: weighted Voronoi stippling and the single line through its points (greedy tour and 2-opt, compiled with numba); `fills.py`: spiral, concentric fill, tonal hatching, marker fill (`marker`, Aplats); `textures.py`: circle halftone, scribble, mesh (Delaunay or Voronoi on the stipple points), relief with hidden lines, shapes on the stipple points; `darkest.py`: strokes toward the darkest pixels, each lightening the working image (after DrawingBotV3's sketch lines). Hot loops are numba kernels (`cache=True`), checked to give the same lines as the Python they replaced.
  - `colors.py`: colour separation in CIELAB; a layer with a colour keeps the pixels nearer its colour than the other layers' colours and the paper.
  - `documents.py`: an imported document and its cached steps (grey image, generator lines per layer, zone and technique), so placement and cleanup changes rerun neither. An image document has layers, each with a grey zone, optionally a colour, and one or more techniques. Image pixels map to mm so the image fills the sheet; placement then fits and scales the whole image frame.
  - Saved settings that predate layers (a single `generator`) are converted to one layer when read (`projects.py`).
  - `cleanup.py`: the pipeline placement -> group -> smooth/simplify -> overlaps -> min length -> merge -> sort/reloop, recording each step for the step view. Placement turns the frame about its centre, fits it inside the margins at one of nine alignments or scales and shifts it (free size); `placement_info` gives any placement as a free size, so the interface leaves the fit without moving the drawing (PLA-1). `merge_lines` and `sort_lines` reimplement vpype's linemerge and linesort with one KD-tree, about 100 times faster on large files.
  - `calibration.py`: the in-stroke pressure test G-code (S on each G1, needs Grbl laser mode); the calibration chart itself is the gallery sketch `mire_de_calibration.py`.
  - `stats.py`, `lift_target.py`, `gcode.py` (writer and validator, shared with the tests), `svg_export.py`, `profiles.py` (JSON in `~/.config/og-coder/`, or `OG_CODER_CONFIG_DIR`).
  - `progress.py`: one job per document; the pipeline ticks between steps, and a newer computation or the cancel button stops the older one at its next tick.
  - `sketch.py`: generative sketches, Python files with `PARAMS`, `draw(sheet, p, rng)` and an optional `TITLE` (the name shown, read from the source without running it), run by `documents.py` and read again at each computation; `sheet.render(shade, technique, **settings)` is the shader mode, a grey computed on a grid of the sheet and drawn by an image technique, and `fbm` fractal noise; `sketches/` is the gallery copied into `Sketches/` next to the projects; `.galerie.json` there records the version copied, so a new or updated gallery sketch reaches the folder while an edited or deleted one is left alone. `folders.py` says where the projects, notebook and sketches live.
  - `compose.py`: the composition of the workshop (CMP-1): couches from top to bottom, each an effect (`self`, the open sketch; `sketch:<file>`, another sketch; or a built-in effect) with its modifiers, a pen and a mode (draw, cover, clip, cut). A mask is a raster of the couche's silhouette: the effect's own region (`sheet.set_region`) or its closed lines filled and its strokes widened. `EXAMPLES` are ready-made compositions. Settings keep `composition: None` for a sketch alone.
  - `effects.py`: the built-in effects, drawn like sketches (`draw(sheet, p, rng)`): shapes, patterns, maze, spirograph, text (`glyphs.py`: the Hershey single-stroke fonts of vpype, ASCII only, and the EMS single-stroke SVG fonts of Inkscape in `fonts/`, with French accents), glyph mosaics and ASCII art, reaction-diffusion, differential growth, strange attractors, space colonisation, circle packing, subdivision. `simulations.py` holds their numba kernels; `shading.py` the grey fields they follow (attached image or computed patterns). Sketches call them with `sheet.effect(id, ...)` and `sheet.text(...)`.
  - `modifiers.py`: operations on the lines of a couche (deform, repeat, kaleidoscope, polar wrap, hand-drawn, dashes, bold, fill, frame); `lineops.py` the resampling, clipping by a region and silhouettes they share with `compose.py`, and `solid_fill`, the solid fill of a wide pen (marker, highlighter): boustrophedon passes over the region inset by half the pen, joined along its edge into one stroke per monotone piece, the outline traced from where a stroke starts; used by the fill modifier's marker style, the Aplats technique and the `aplats_au_feutre.py` chart.
  - `notebook.py`: every G-code or SVG export is recorded in `Carnet/` next to the projects, with its settings, a thumbnail, a note and a photo.
  - `thumbs.py`: lines to a small transparent PNG in one dark ink (antialiased, palette of alpha levels), shared by `scripts/thumbnails.py` and `GET /api/sketches/{name}/thumbnail`, which draws a sketch of the folder at its defaults on the profile's sheet, with the sketch time limits, and keeps it under the config dir (`thumbs/sketches/`, keyed by name, mtime and size; a failure is kept as an empty file and answers 404).
  - `projects.py`: projects are folders in Windows `Documents\OG-coder` (or `OG_CODER_PROJECTS_DIR`) with `project.json`, the input copy and a thumbnail; a new project gets a unique name, a rename moves its folder. A sketch project records the sketch of the folder it follows and reopens on it (older ones follow their own copy), and keeps the image attached to the sketch as `image_jointe.*`. Presets are shipped in code or saved in the config dir.
  - `api.py`: imported documents live in memory; every request recomputes from the import. The caches of a document are shared by threads (the main computation and the variants), so `_Lru.fetch` computes outside the lock. A process request can run as its own job (the compare snapshot), so it does not cancel the main computation; `/api/export/check` asks the validator before the export, for the export checklist; `/api/source` serves the image turned but not cropped, for the crop editor.
- `frontend/`: Vite, React, TypeScript. With no document open, `home.tsx` is the home screen (drop zone, new sketches, calibration chart, recent projects, gallery, composition examples); the logo returns to it. The kind of the open document decides the steps of the workflow (`steps.ts`); `topbar.tsx` holds them in one row with the project name (renamed in place), its save state, undo, machine dialog, help sheet and theme (`useTheme.ts`, Auto/Clair/Sombre on `data-theme`). Every open document is a project: `App.tsx` creates it on opening and saves settings and thumbnail after each pause, and the last project reopens on reload (localStorage). The sidebar shows the settings of the current step only (`panels.tsx`, `layers.tsx`, `sketches.tsx`, `projects.tsx` for the presets); the layers and the couches are an outline of compact rows and an inspector of the selected one, and the zones resize with react-resizable-panels, their sizes kept in localStorage. Above the preview, one toolbar row (in `App.tsx`) chooses the view (drawing, processed image or a pipeline step), the overlays and drives `Preview.tsx` through a handle; `Preview.tsx` draws on a canvas in mm with zoom and pan, plays the simulation (`simulation.ts`, same timing model as `stats.py`) and saves the sheet as PNG, thumbnails and PNG without the helper overlays. `statusBar.tsx` is the one-line status under the preview and its details drawer (`stats.tsx` tables, `Histogram.tsx`). `App.tsx` keeps a snapshot to compare side by side, both sides on the view of the toolbar with a shared zoom and pan, each under a `compare.tsx` header; `toast.tsx` the messages at the bottom, with actions (Annuler, Ouvrir le carnet); `looks.ts` the looks (settings of a render), presets as looks and which one is in use; `variants.tsx` shows the same document under several presets or values of one parameter (APE-8), one `/api/variant` call per cell, opened from the toolbar, the cell in use marked; `layout.tsx` the Mise en page step (fit or free size, alignment grid, rotation, out of sheet) with the shifts of `placement.ts`; `exportPanel.tsx` the export checklist with its fixes and the validator's issues in plain words; `crop.tsx` the crop editor, a frame dragged on the whole image in place of the preview (ENT-5); `api.ts` mirrors the backend models. `index.css` holds the design tokens (light and dark); `ui.tsx` the icons and popovers; `floating.tsx` the panels that float above the window (⋯ menus, pickers); `picker.tsx` the card picker with thumbnails, tabs and keyboard navigation, used for techniques (`techniquePicker.tsx`, groups in `techniqueCards.ts`), effects, sketches, examples and modifiers; `thumbs.ts` the URLs of the static thumbnails; `fields.tsx` the settings (slider, number typed with a decimal comma or point, two-handle range, segmented choice, seed with a dice, help behind an always visible info button, or shown everywhere from the help sheet); `text.ts` the French number format; `useShortcuts.ts` and `shortcuts.tsx` the keyboard shortcuts; `useFullscreen.ts` the full-screen work area (APE-9), which follows the browser's own full screen. `composition.tsx` the couches of the workshop and their modifiers, under the global seed in the sketch panel, built from `/api/effects`; `codeEditor.tsx` edits the open sketch beside its drawing (CodeMirror, loaded on first use; a pause in typing saves the file through `/api/sketch/{id}/code`); `progressBar.tsx` the loading bars.
- `frontend/public/thumbs/`: static thumbnails (240 x 170 px and `@2x`) of the techniques (on a reference portrait, skimage's astronaut), effects, modifiers (on a reference drawing) and composition examples (by position), with `index.json`; rendered by `backend/scripts/thumbnails.py`, whose `OVERRIDES` change the few settings that would not read at that size. Rerun it when one of these catalogues changes. Dark ink on transparent: the dark theme inverts them with a CSS filter. `thumbs.ts` builds their URLs.
- G-code export always goes through `validate_gcode`; on any issue the API answers 422 and nothing is written (EXP-5).

## Environment

- WSL Ubuntu 24.04. The app calls no external tool (ARC-6): magick and autotrace are replaced by integrated steps in lot 2. vpype is a Python dependency of the backend.
