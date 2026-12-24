# Format Parity Index

SolidWriting uses a shared document model for all formats. The table below
describes the supported paths and the main fidelity limits.

| Format | Import | Export | Notes |
| --- | --- | --- | --- |
| DOCX | Yes | Yes | Primary format; styles, tables, images, equations, comments, headers, and footers |
| ODT | Yes | Yes | Styles, tables, images, and page settings |
| RTF | Yes | Yes | Character and paragraph formatting, tables, and images |
| HTML | Yes | Yes | Semantic structure and inline styles; active content is sanitized |
| Markdown | Yes | Yes | Headings, lists, tables, code blocks, and images |
| PDF | Measurement only | Yes | Pagination and rendering use the same layout engine; export runs asynchronously |

## Shared libraries

Document parsing uses the `unified_libs` XML (including its shared node query
helpers), text, Unicode, and math modules from the sibling `unified-libs`
repository. Neutral binary Word parsing, OOXML units/schema/theme helpers,
WordprocessingML IR/decoders, and OPC package plumbing live there as `msdoc`,
`ooxml`, and `opc`; SolidWriting
keeps the model-mapping adapters and export pipelines. The formula parser used
by recalculation is specified in that repository's clean-room table formula
specification.

## Fidelity testing

Round-trip tests cover representative documents for each format. When adding a
format feature, update the model, importer/exporter, and a round-trip test in the
same change. Keep unsupported features explicit rather than silently dropping
content.
