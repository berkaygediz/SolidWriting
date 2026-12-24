# Changelog

All notable changes to SolidWriting are documented in this file. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases use
[Semantic Versioning](https://semver.org/).

## [2.1.0] - 2026-12-24

### Added

- Shared document-format libraries extracted to the sibling `unified-libs` 2.1.0
  package (`msdoc`, `ooxml`, `opc`, and `xml.nodes`).
- Root changelog recording release changes.

### Changed

- SolidWriting now depends on `unified-libs` 2.1.0 and records the release version in
  `VERSION` and packaging metadata as 2.1.0.
- Split large HTML, Markdown, ODT, and DOCX format modules plus the DOCX model
  mapper into focused submodules behind thin compatibility facades.
- Updated package descriptions consistently across metadata, documentation, packaging,
  the About panel, and the web edition.

### Fixed

- Opening a document from the Start Screen places it in the editor and synchronizes
  document actions.
- Mobile page-area scrollbars use a larger drag handle; desktop scrollbars are wider,
  and dragging the page scrollbar shows a page-number badge.
- Hardened malformed theme XML handling, XML character validation, packaging checks,
  and release metadata verification.

[2.1.0]: https://github.com/berkaygediz/SolidWriting/releases/tag/v2.1.0
