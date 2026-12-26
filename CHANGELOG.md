# Changelog

All notable changes to SolidWriting are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases use
[Semantic Versioning](https://semver.org/).

## [2.1.1] - 2026-12-26

### Changed

- Replaced the Windows installer toolchain with NSIS (zlib/libpng license, no
  commercial restrictions) via `packaging/desktop/windows/solidwriting.nsi` and
  `packaging/desktop/windows/build_nsis.py`.
- Release tags and GitHub Release titles use bare semantic version strings
  (`2.1.1`) without a `v` prefix or product-name prefix.
- Updated CI and desktop/web release builds to `unified-libs` 2.1.1.

### Fixed

- Fixed Linux touchpad and hybrid-laptop input detection in
  `solidwriting/ui/platform_profile.py` so touchpads do not trigger mobile UI
  or false `touch_available` state.
- Added strict Snap GUI plugs (`desktop-legacy`, `x11`, `wayland`, `opengl`)
  and aligned Linux PyInstaller hidden imports and excludes with Windows.
- Emitted bare filenames in `SHA256SUMS.txt`, `SHA256SUMS-linux.txt`, and
  `SHA256SUMS-macos.txt`, excluded `.sha256` sidecars from `SHA256SUMS.txt`,
  and generated `.sha256` sidecars consistently for `.deb` and NSIS setup builds.
- Hardened URL host checks in version and web tests to resolve CodeQL
  incomplete URL substring sanitization alerts.

## [2.1.0] - 2026-12-24

### Added

- Shared document-format libraries extracted to the sibling `unified-libs` 2.1.0
  package (`msdoc`, `ooxml`, `opc`, and `xml.nodes`).
- Root changelog recording release changes.

### Changed

- SolidWriting now depends on `unified-libs` 2.1.0, and `VERSION` and packaging
  metadata record the release version as 2.1.0.
- Split large HTML, Markdown, ODT, and DOCX format modules and the DOCX model
  mapper into focused submodules behind thin compatibility facades.
- Updated package descriptions across metadata, documentation, packaging, the
  About panel, and the web edition.

### Fixed

- Opening a document from the Start Screen places it in the editor and synchronizes
  document actions.
- Mobile page-area scrollbars use a larger drag handle, desktop scrollbars are
  wider, and dragging the page scrollbar shows a page-number badge.
- Hardened malformed theme XML handling, XML character validation, packaging
  checks, and release metadata verification.

[2.1.1]: https://github.com/berkaygediz/SolidWriting/releases/tag/2.1.1
[2.1.0]: https://github.com/berkaygediz/SolidWriting/releases/tag/v2.1.0
