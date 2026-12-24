# Web vendor (Pyodide self-host staging)

Decision A25/A42 requires the web build to be self-hosted from the canonical
project origin (`https://github.com/berkaygediz/SolidWriting`) with no CDN
dependency. This source directory intentionally contains no downloaded binaries
or third-party source.

`packaging/web/stage_pyodide.py` stages the pinned release payload into
`packaging/web/site/vendor/` (generated output, ignored by git):

- `vendor/pyodide/`: minimal latest-stable Pyodide 314.0.8 core (`pyodide.mjs`,
  `pyodide.asm.mjs`, `pyodide.asm.wasm`, `python_stdlib.zip`,
  `pyodide-lock.json`; CPython 3.14.2) plus the pinned same-origin `micropip`,
  `packaging` and Pyodide-compiled `Pillow` wheels (micropip 0.11.1, packaging
  26.1, Pillow 12.2.0 wasm32) verified against the Pyodide lock file hashes.
- `vendor/wheels/`: the pinned latest pure-Python PDF runtime wheels
  (`reportlab` 5.1.3, `fontTools` 4.69.1, `charset-normalizer` 3.5.3) installed
  by the worker from the same origin. reportlab is installed with
  `deps=False` because its metadata requests Pillow>=13 while Pyodide
  314.0.8's official index provides the latest wasm Pillow 12.2.0; the PDF
  path is smoke-verified with that combination.
- `vendor/legal/`: full license texts extracted from the pinned wheels plus the
  Pyodide (MPL-2.0) and CPython 3.14.2 licenses and a component summary.
- `asset-manifest.json` (written at the site root): SHA-256 and size for every
  deployed asset except itself and `worker.js`; `worker.js` embeds the
  manifest's SHA-256 and verifies each asset before executing or installing it.
  `index.html` gets `integrity="sha384-..."` SRI attributes for its stylesheet
  and scripts from the staging script.

Run the staging script from the repository root after building the wheel:

    python solidwriting-web/build_wheel.py --output-dir solidwriting-web/dist
    python packaging/web/stage_pyodide.py \
      --wheel solidwriting-web/dist/solidwriting_web-2.1.0-py3-none-any.whl

The staging script exits non-zero on any download, version, metadata, or
SHA-256 mismatch. Downloaded inputs are cached under `packaging/web/.cache/`
(ignored). Pyodide 314 requires a module Web Worker
(`new Worker("worker.js", { type: "module" })`) and dynamically imports
`pyodide.mjs`/`pyodide.asm.mjs`; browsers do not support SRI attributes on
dynamic import, so the worker preflight-verifies the same-origin files'
SHA-256 hashes against the pinned manifest before loading them and CSP
restricts scripts to `'self'`.
