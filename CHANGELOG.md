# Changelog

All notable changes to SolidWriting are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases use
[Semantic Versioning](https://semver.org/).

## [2.2.0] - 2026-12-26

### Added

- Password-protected DOCX/DOCM (MS-OFFCRYPTO Agile/Standard) and ODT/OTT (ODF 1.2/1.3)
  opening and encrypted saving across desktop UI, CLI, MCP, Meshranium, and Web.
- Pure-stdlib multilingual hyphenation (Turkish TDK + European/Cyrillic languages)
  with native Hyphenation dialog, Layout ribbon control, and OOXML `w:autoHyphenation`
  / `w:hyphenationZone` / `w:doNotHyphenateCaps` / `w:consecutiveHyphenLimit` support.
- Structural document diff, OOXML Track Changes (`w:ins`/`w:del`, including table cells),
  three-way merge (`mark`/`ours`/`theirs`), and native Compare Documents dialog.
- File-level and live-editor MCP dry-run diff preview and suggestion-mode patching
  (`diff_documents`, `preview_document_diff`, `apply_document_patch`,
  `live_preview_edit`, `live_apply_edit`).
- CLI `--strict` fail-closed mode (exit code `2`), `--json` reporting, and `diff` /
  `merge` subcommands with per-file password support.
- Verified offline-first Web PWA (`manifest.webmanifest`, SHA-256-verified `sw.js`,
  strict CSP compliance) with browser password prompt and encrypted DOCX/ODT export.

### Changed

- Updated SolidWriting to depend on `unified-libs` `2.2.0` (pure-Python AES/Blowfish
  crypto, multilingual hyphenation, symbol-font Unicode maps, Word 2024 line-break
  exceptions, Arabic ZWJ bridging, and `MAX_ELEMENT_COUNT = 5_000_000`).
- Aligned Small Caps scaling to 80%, wired PDF `w:kern`, symbol-font fallbacks, and
  Arabic cross-run ZWJ bridging in the PDF renderer.
- Added `worker.js` wheel version drift validation to `tools/check_version.py`.

### Fixed

- Improved ODT pagination parity and eliminated lossy import warnings across
  multi-column continuous sections (`<text:section>`), mid-document master-page
  geometry switches, multi-level nested lists, default A4 page margins, dual
  `column-width`/`rel-column-width` tables, `loext:mime-type` images, and
  `draw:fill="none"` frames.
- Prevented TOC regeneration from cloning the first TOC entry's `page_break_before`
  to all level-1 entries and preserved tiny (`< 7.5pt`) single-spaced empty spacer
  paragraph heights after tables, achieving 100% exact page parity on the DOCX
  verification corpus against Microsoft Word 2024 LTSC.
- Converted MS-DOC `\x0c` hard page breaks into paragraph `page_break_before`
  breaks instead of leaving raw form-feed characters in run text.
- Hardened RTF import to stop at the root group closing brace, preserve Word's
  repeated `{\trowd...\row}` cells with `\cellx` column widths and `\trrh` row
  heights, import `{\*\shppict{\pict...}}` using scaled `\picwgoal`/`\pichgoal`,
  and honor RTF page geometry, paragraph spacing, indents, and `\page`/`\line`
  breaks.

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

[2.2.0]: https://github.com/berkaygediz/SolidWriting/releases/tag/2.2.0
[2.1.1]: https://github.com/berkaygediz/SolidWriting/releases/tag/2.1.1
[2.1.0]: https://github.com/berkaygediz/SolidWriting/releases/tag/v2.1.0
