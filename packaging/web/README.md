# Web / Cloudflare site packaging

Canonical origin: `https://github.com/berkaygediz/SolidWriting` (Cloudflare
Workers Static Assets route; site deploy is manual-gated in `.github/workflows/release.yml`).
Fallback if the Google Sites/Cloudflare DNS gate test fails:
`https://github.com/berkaygediz/SolidWriting` (Cloudflare Pages CNAME, no Worker).

Self-host rules:

- The deterministic `solidwriting_web-2.1.0-py3-none-any.whl` is built by
  `solidwriting-web/build_wheel.py` and deployed under `/solidwriting/dist/`.
  Its metadata declares `Requires-Python: >=3.14`, matching the shared desktop
  Python 3.14 line and latest stable Pyodide 314.0.8's CPython 3.14.2,
  and includes the pure-Python core, required top-level modules, and bundled
  PDF font assets/license files; it excludes Qt/native/development files.
- `packaging/web/stage_pyodide.py` is the single deterministic site assembler:
  it downloads the pinned minimal Pyodide 314.0.8 core archive (SHA-256
  `ff3e5f9d9bc8e98ff30b99515535fc24d375994f47a978c61975d653e162ca37`), the
  pinned same-origin `micropip` package wheels (hashes cross-checked against
  `pyodide-lock.json`), the pinned latest pure-Python PDF runtime wheels
  (`reportlab` 5.1.3, `fontTools` 4.69.1, `charset-normalizer` 3.5.3), and the
  Pyodide/CPython 3.14.2 license texts. Every input is verified before writing;
  mismatches exit non-zero. Cached downloads live in `packaging/web/.cache/`
  (ignored); staged output lives in `packaging/web/site/` (ignored, never
  committed).
- Staged layout: `index.html`, `worker.js`, `bridge.py`, `_headers`, `icon.svg`,
  `src/` (`renderer.js`, `app.js`, `styles.css`), `dist/` wheel, `legal/` (six
  root legal files), `vendor/README.md`, `vendor/pyodide/` (minimal core +
  `micropip`/`packaging`/`Pillow` wheels), `vendor/wheels/` (PDF runtime
  wheels), `vendor/legal/` (complete third-party license payload), and
  `asset-manifest.json`.
- `stage_pyodide.py` injects SRI `sha384` attributes into `index.html` for the
  stylesheet and scripts, writes `asset-manifest.json` with SHA-256/size for
  every site asset except itself and `worker.js`, and embeds the manifest
  SHA-256 in staged `worker.js`. Pyodide 314 requires a module Web Worker
  (`new Worker("worker.js", { type: "module" })`) and dynamic import of
  `pyodide.mjs`/`pyodide.asm.mjs`; dynamic import has no SRI attribute, so the
  worker preflight-verifies those same-origin files against the pinned manifest
  before loading them under same-origin CSP (no CDN is ever requested).
- The worker loads Pyodide's pinned wasm Pillow 12.2.0, then installs the
  self-hosted reportlab 5.1.3/fontTools 4.69.1/charset-normalizer 3.5.3 wheels
  with `deps=False` (reportlab metadata asks for Pillow>=13, while Pyodide
  314.0.8's official index provides Pillow 12.2.0; SolidWriting's PDF path is
  smoke-verified with that combination).
- `bridge.py` serializes the real positioned `LayoutTree` geometry (wrapped
  lines, styled runs, tables with nested blocks, images as same-origin data
  URLs, vector shapes, and typeset math boxes) for the Canvas2D renderer, and
  exports DOCX/ODT/RTF/MD/HTML/PDF with the document image map. PDF uses the
  real `solidwriting.formats.pdf` engine with the self-hosted reportlab/
  fontTools/Pillow stack and bundled fonts; if the PDF runtime is missing the
  UI disables the PDF button with a clear reason and export raises an explicit
  error instead of ever emitting a truncated/substitute PDF. RTL PDF shaping
  requires `uharfbuzz`, which is not part of the Pyodide package set; such an
  export fails clearly rather than silently degrading. Pillow 13.0.0 is not
  available as a Pyodide 314.0.8 wasm wheel, so the worker intentionally
  overrides reportlab's `pillow>=13` metadata with `deps=False` against the
  pinned wasm Pillow 12.2.0 and the Pyodide smoke test exercises PDF image
  embedding to keep that override verified.
- `solidwriting-web/_headers` carries the strict CSP (`default-src 'self'`,
  `script-src 'self' 'wasm-unsafe-eval'`, `style-src 'self'`, no
  `unsafe-inline`, `img-src 'self' data: blob:`) and security headers.
- Cloudflare account/token values are supplied at the release gate through
  GitHub Environment secrets; when absent the deploy step takes the dry guard.
  The Workers Static Assets template lives in `packaging/web/wrangler.toml`.
  The release workflow runs the staging script before deploy and fails on any
  staging/hash error.
- The web wheel is built locally and uploaded as a CI artifact; neither
  the web nor desktop wheels are published to PyPI.

Local staging:

    python solidwriting-web/build_wheel.py --output-dir solidwriting-web/dist
    python packaging/web/stage_pyodide.py \
      --wheel solidwriting-web/dist/solidwriting_web-2.1.0-py3-none-any.whl
