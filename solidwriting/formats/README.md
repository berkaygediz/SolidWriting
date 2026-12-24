# solidwriting.formats

Bytes in, bytes out: DOCX and binary DOC import, ODT/RTF/HTML/Markdown import
and export, PDF export, field/TOC recalculation, and the fluent document
builder. Format support is feature-scoped; see `docs/FORMAT_PARITY_INDEX.md`
for application routes and evidence limits.

Key modules from the directory listing:

- `docx/` - `pipeline.py` `run_import()`, `document_parser.py`,
  `map_to_model.py`, `write_docx.py`, `media.py`, and the optional C source
  `native/_body_scanner.c`; shared archive, OPC, schema-order, theme, and unit
  helpers and WordprocessingML IR/property/style/numbering decoders are
  imported from `unified_libs.opc` and `unified_libs.ooxml`, while the former
  module paths remain as compatibility facades.
- `pdf/` - `render_pdf.py`, `canvas_to_pdf.py`, `paint_block.py`,
  `font_resolver.py`, `measure_context.py`, `pdf_document.py`.
- `doc/`, `odt/`, `rtf/`, `html/`, `markdown/` - format readers and writers;
  the low-level binary Word parser lives in `unified_libs.msdoc` and
  `doc/importer.py` maps its records onto the document model.
- `builder/` - the fluent `DocumentBuilder`.
- `recalc/` - field and TOC recalculation for exported files.
- Top level: `export_pipeline.py` `run_export()`, `export_pages.py`,
  `export_images.py`, `export_measure_host.py`, `export_types.py`,
  `export_units.py`, `export_warnings.py`, `document_input.py`,
  `parity_hooks.py`.

Entry points: `run_import()` in `docx/pipeline.py` (DOCX and ODT dispatch, with
the binary DOC reader), `run_export()` in `export_pipeline.py`, and
`run_pdf_export()` in `pdf/render_pdf.py`.

The standalone stdlib-only libraries used by these adapters are provided by the
external `unified-libs` package (`xml`, `msdoc`, `ooxml`, `opc`, and the text,
math, and formula libraries). Lower-level libraries may depend one-way on base
packages such as `unified_libs.xml`. Bundled fonts and icon assets live under
`solidwriting/assets/` and resolve through `solidwriting.resources`.

Round-trip tests check selected model and package properties through
`import(export(doc))`. They do not establish byte identity, external-application
fidelity, or whole-format parity.
