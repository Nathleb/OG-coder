# UI redesign

The user is a single person preparing pen plots at home who iterates a lot on visual results.
The drawing is the product: the interface must give the preview the space, show what changed
after each action, and keep each panel about one thing. This document is the target; the
implementation goes in three phases (below), each verified with screenshots.

Input: an audit of the current UI (screenshots in the session scratch dir), whose main findings
were: red overlay of short traces drowning the drawing; preview starved of space (stats docked,
two toolbars, numbers shown three times); snapshot compare showing different stages; blind
technique choice (dropdown, abstract icons); endless sidebar (78 controls for one composition);
file and workshop modes leaking into each other; work lost on reload; developer text in the UI
(rule IDs, file paths, vpype command names); no pictures in the workshop; stale screens during
recompute; placement contradicting itself; export failing instead of preventing; layout broken at
1280x800; help hidden; variants grid overflowing.

Keep: lift target, variants grid, step view with its change column, before/after numbers,
simulation, 1:1 scale, full screen, shortcuts sheet, safe export, code editor beside the drawing,
the calm visual base and design tokens of index.css.

## Principles

1. The preview owns the screen. Everything else is a narrow left panel, a one-line status bar and
   on-demand drawers or popovers.
2. One panel, one subject. A list (outline) shows the whole stack compactly; selecting an item
   shows only its settings (inspector).
3. Pictures before words. Techniques, effects, gallery sketches and examples are chosen from
   thumbnails.
4. Nothing is lost. Work is saved automatically and restored on reload.
5. Prevent rather than refuse. Problems are visible where they arise, with the action that fixes
   them.
6. The interface speaks the user's language: no rule IDs, file paths or library command names in
   the UI (they stay in code comments).

## Layout

```
┌ top bar ─────────────────────────────────────────────────────────────────────┐
│ ≋ OG-coder │ Portrait.png ● Enregistré │ 1 Image  2 Tracés  3 Nettoyage  4 Mise en page  5 Export │ ↶ ↷ │ Machine ▾ │ ? │ ◐ │
├ left panel (resizable, 300 px) ┬ preview toolbar ─────────────────────────────┤
│ step settings:                 │ Vue: Dessin ▾ │ Image ▭─ │ À vide │ Courts 12 │ … │ ⤢ 1:1 ▶ ⧉ ▦ PNG ⛶ │
│  outline (list of the stack)   │                                              │
│  inspector (selected item)     │                 sheet (as large as possible) │
│                                │                                              │
│                                ├ status bar ──────────────────────────────────┤
│                                │ 576 levées −4 % · 26 min · 31 m tracés · 3,5 m à vide · 5 courts   Détails ▴ │
└────────────────────────────────┴──────────────────────────────────────────────┘
```

- Code editor (sketches): a resizable pane to the right of the preview, toggled by the Code button
  of the preview toolbar (as today).
- Details drawer: the status bar expands upward into the current stats panel (per-layer table,
  step table, length histogram). Collapsed by default; its state is remembered.
- Variants (▦) and compare (⧉) replace the preview area while active, with a clear "Fermer".

## Home screen

Shown when no document is open, and when clicking the logo. Replaces the Fichier / Atelier
génératif toggle: the kind of document decides the workflow.

- Commencer: a large drop zone ("Déposez une image, un SVG ou un G-code, ou cliquez pour
  choisir"); buttons: Nouveau sketch (vide, shader, composition), Mire de calibration.
- Récents: project cards with thumbnail, name, date; open on click; delete from a ⋯ menu.
- Galerie de l'atelier: sketch cards with a rendered thumbnail; open on click.
- Exemples de composition: cards with thumbnails; open a new composition sketch from the example.

## Workflow steps by document kind

| Kind | Steps |
|---|---|
| Image | Image (pre-processing, crop) → Tracés (layers and techniques) → Nettoyage → Mise en page → Export |
| Sketch | Sketch (seed, couches, attached image, parameters) → Nettoyage → Mise en page → Export |
| SVG, G-code | Nettoyage → Mise en page → Export |

No disabled steps: a kind shows only its own. Steps are numbered and labelled; below 1400 px wide
the labels shorten (numbers + short labels), the top bar never wraps.

## Top bar

- Document name, editable inline (renames the project), with a save state: "Enregistré",
  "Enregistrement…", or an error.
- Machine ▾ opens a dialog: profile choice and fields, servo max, the in-stroke pressure test,
  a link to open the calibration chart sketch.
- ? opens the shortcuts and help sheet; ◐ switches theme Auto / Clair / Sombre (remembered).

## Saving

- Opening an image, SVG or G-code creates a project at once (named after the file, deduplicated)
  in the projects folder; a new sketch is a project too. Settings save automatically after a
  pause (debounced ~1 s), with the thumbnail.
- The last open project is restored on reload (localStorage holds its id).
- Undo/redo stay as today. Ctrl+S forces a save.

## Preview

- Toolbar, one row: Vue (Dessin, or one step of the pipeline: image traitée, tracés bruts,
  nettoyage…, replacing the click on the step table), image below with opacity, toggles for
  travel moves, short traces (with their count) and changes; right side: fit, 1:1, simulate,
  compare, variants, PNG, full screen; Code for sketches.
- Short traces overlay is off by default and drawn in a colour no layer uses (dashed magenta
  outline), never baked into thumbnails or PNG export.
- Recompute: the old drawing dims (50 %) under a centred pill "Calcul : Tracés 40 % · Annuler";
  the status bar numbers grey out until the new result.
- Layer colours: the layer's colour (colour separation, later the pen), else a palette that
  avoids the overlay colours.

## Left panel by step

All steps share the pattern: a short header (step title, one line of help, the main action) and
then the outline and inspector, or plain fields.

### Image

Pre-processing fields as today, grouped (Tons: luminosité, contraste, gamma, inverser, égaliser;
Netteté: flou; Résolution). Crop by dragging a rectangle on the image in the preview (with
handles), plus rotate/mirror buttons; the four crop sliders go.

### Tracés

- Outline "Calques": one compact row per layer: visibility eye, colour chip, name, a summary of its
  techniques ("Hachures tonales + Contours"), ⋯ menu (dupliquer, supprimer, monter, descendre).
  Buttons: + Calque, Séparer les couleurs (with the number of colours).
- Inspector of the selected layer: name; zone of grey as ONE range slider with two handles over a
  grey gradient ("Tons dessinés : 0 % à 100 %"); colour; then its techniques, each a collapsible
  section whose header is the technique's thumbnail and name (click to change), first open.
  + Technique opens the technique picker.
- Technique picker (popover, ~640 px wide): grid of cards with a thumbnail rendered from a
  reference portrait, the name and one line; grouped (Contours, Remplissages, Points et formes,
  Lignes continues, Textures). Hover enlarges the thumbnail. A "Voir sur mon image" button opens
  the variants grid with each technique on the current image (as today).
- Presets: a select at the top of the step ("Partir d'un préréglage"), and "Enregistrer comme
  préréglage" in the ⋯ menu of the step header.

### Sketch

- Header: sketch name, Code button (opens the editor), "Nouvelle graine" (dice icon) with the seed
  number.
- Outline "Couches" (like a paint program's layers panel): one compact row per couche:
  eye, thumbnail of its effect, name, mode tag (Tracer, Cache, Masque, Évide), ⋯ menu (dupliquer,
  supprimer, monter, descendre). The sketch's own drawing is a row too. Buttons: + Couche (opens
  the effect picker), Exemples.
- Inspector of the selected couche: effect (thumbnail + name, click to change), mode as a
  segmented control with icons, gap (only for modes that use it), pen ("Calque : selon l'effet",
  1…12), seed with dice, the effect's parameters, then Modificateurs: chips in order, each
  expandable to its settings, + Modificateur opens a small picker with thumbnails.
- Effect picker: same component as the technique picker, grouped by category, with "Sketches du
  dossier" and "Exemples" tabs.
- Attached image: a row "Image jointe" with its thumbnail, replace and remove.

### Nettoyage

- Objectif de levées at the top (the strongest feature): target, apply, and what it costs.
- Then the cleanup fields grouped: Supprimer (longueur min, taches, superpositions), Relier
  (regroupement, fusion), Simplifier (lissage, tolérance), Ordre (tri, inversion, point de départ).
  Library names (linemerge, linesort, reloop) go.

### Mise en page

- Fit mode: "Ajuster à la feuille" (with margin) or "Taille libre" (mm or %); moving the drawing
  by hand or typing an offset switches to Taille libre, so the two never contradict.
- Alignment: a 3x3 grid of buttons. Rotation: free angle field plus ±90°.
- "Ramener dans la feuille" respects the margins.
- Out-of-sheet traces are shown in the preview and counted here, with the fix button.

### Export

- A readiness checklist first: dans la feuille, aucun tracé trop court au-delà du seuil, profil
  machine; each ✗ has its fix button. Export buttons are disabled with the reason while an issue
  would make the export refuse.
- Buttons: G-code (one file / one file per layer), SVG, PNG.
- After export: a toast "G-code enregistré : nom.gcode · Ajouté au carnet" with "Ouvrir le carnet".
- Carnet entry for the export: note and photo, as today.

## Fields and words

- Every field keeps label, value with unit and slider; the ? help icon is always visible (muted)
  and opens the help inline.
- Decimal format: French (comma), consistent everywhere; units always shown.
- No rule IDs, paths or library names in labels and help texts (strip "GEN-18 :" style prefixes
  at the source, in the backend descriptions).
- Words: "Nouvelle graine" (not "Tirer"), "Calque : selon l'effet" (not "Ceux de l'effet"), the
  zone of grey as "Tons dessinés".
- Hit targets at least 32 px; contrast of secondary text at least 4.5:1.

## Phases

1. Shell: home screen and document-kind workflows; top bar (name, save state, machine dialog,
   theme); automatic save and restore; preview toolbar in one row, recompute overlay, overlay
   defaults; status bar and details drawer; responsive header; developer text removed.
2. Panels and pickers: outline and inspector for layers and couches; technique, effect and
   modifier pickers with thumbnails (static thumbnails generated by a script for techniques,
   effects, modifiers and examples; rendered and cached thumbnails for the folder's sketches);
   word and field fixes; lift target in Nettoyage.
3. Compare, variants, export, placement: compare with the same stage on both sides and synced
   zoom; variants overflow fixed and the active preset named; export readiness and toast;
   placement fit modes, alignment, rotation; crop by dragging.
