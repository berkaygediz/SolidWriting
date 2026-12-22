# SolidWriting Web (Pyodide / WebAssembly)

`solidwriting-web/` is the browser edition of SolidWriting: a Pyodide module Web
Worker (latest stable Pyodide 314.0.8, CPython 3.14.2) runs the pure-Python
`model`/`layout`/`formats`/`editor`/`libs` core, returns positioned layout JSON,
and a Canvas2D renderer paints the pages. No server backend or external CDN is
used.

## Components

- `build_wheel.py` builds the deterministic `solidwriting_web-<version>-py3-none-any.whl`
  as a standalone wheel (A25/A40); it is not published to PyPI. Metadata
  declares `Requires-Python: >=3.14`, matching both the shared desktop Python 3.14
  line (A16) and Pyodide 314.0.8's CPython 3.14.2. The wheel packages pure-Python
  core modules (including `diagnostics.py`), bundled fonts with their licenses,
  and the six root legal files; Qt/native/development files are excluded and every
  packaged source must parse as Python 3.14 syntax.
- `bridge.py` runs inside Pyodide. It imports and edits documents through
  `EditorRuntime`, keeps imported image bytes (`sw-media:`), serializes real
  `LayoutTree` pages (wrapped line boxes and fragments, tables with nested cell
  blocks, images, vector shapes, typeset equations, headers/footers), plus
  selection, caret and find metadata with an `images` data-URL map. Editing
  actions cover selection and caret movement, text and paragraph formatting,
  lists, indentation, paragraph spacing, tables, images, shapes, text boxes,
  equations, symbols, links, page breaks, clipboard transforms, find/replace,
  templates, titles and metadata. Exports produce DOCX/DOCM/ODT/OTT/FODT/RTF/MD/
  HTML/TXT and PDF with the document image map.
- `worker.js` is a module Worker (required by Pyodide 314; classic workers are
  rejected upstream). It verifies `asset-manifest.json` and each fetched asset
  (Pyodide core, packaged wheels, PDF wheels, `bridge.py`, `solidwriting-web`
  wheel) against pinned SHA-256 hashes before loading or installing. Messages
  run through one promise chain, so replies stay ordered; each reply echoes the
  caller's request id. It loads the Pyodide wasm Pillow package plus self-hosted
  reportlab 5.1.3, fontTools 4.69.1 and charset-normalizer 3.5.3 wheels from the
  same origin and reports `capabilities.pdf`.
- `src/renderer.js` is a Canvas2D renderer drawing the engine's positioned lines
  and fragments, tables, data-URL images, shapes, text boxes, equations and
  honest placeholders for unresolved images or custom blocks.
- `src/app.js` owns the shell and edit queue. Layout-producing requests are
  serialized; consecutive `insert_text` edits and pointer moves coalesce while a
  request is in flight; stale or mismatched layout replies are rejected by request
  id. The caret overlay and selection marks rebuild from the same layout snapshot
  that was just painted, and caret glide only animates navigation moves through a
  clamped requestAnimationFrame curve that lands exactly on the target.
- `index.html` and `src/styles.css` provide the desktop-style title bar, ribbon
  tabs, Start Screen/Backstage, five themes, responsive layout and print styles.
  The brand mark uses the tracked `icon.svg` copy of `branding/icon.svg`.
- `src/settings.js` persists theme, ribbon density, status bar, caret blink and
  glide, animation effects, smooth zoom, autosave and autosave delay in
  localStorage with reduced-motion defaults.
- Open page separates **Recent files** (files opened or saved on this device;
  `showOpenFilePicker` handles are kept in IndexedDB when available, otherwise
  the entry reopens through the picker; "Remove from list" never touches the
  file) from **Autosaved drafts** (DOCX recovery copies in localStorage, with
  explicit "Restore draft" and "Discard draft" actions). Draft restores open the
  stored DOCX copy under a `.docx` name and keep the original display name.
- Insert ribbon actions cover page breaks, text boxes, tables, pictures, shapes,
  links, LaTeX/MathML equations and symbols. Find/replace supports match case,
  whole word and regex. Print opens the browser print dialog. Desktop-only
  features (page setup, columns, TOC fields, footnotes, comments, track changes,
  freehand pen) stay disabled with explicit reasons; PDF export disables itself
  with the concrete reason when the PDF runtime is unavailable.
- `vendor/README.md` documents the self-hosted staging contract.

## Build and stage

    python solidwriting-web/build_wheel.py --output-dir solidwriting-web/dist
    python packaging/web/stage_pyodide.py \
      --wheel solidwriting-web/dist/solidwriting_web-2.0.0-py3-none-any.whl

`stage_pyodide.py` lives in `packaging/web/stage_pyodide.py`; see
`packaging/web/README.md` and `vendor/README.md` for pinned versions, hashes,
SRI/CSP details and the license payload.
