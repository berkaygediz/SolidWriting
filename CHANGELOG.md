# Changelog

All notable changes to SolidWriting are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and releases use
[Semantic Versioning](https://semver.org/).

## [2.5.0] - 2026-12-30

### Added

- Display-native 60–1000 Hz smooth motion (`DisplayClockAnimation`,
  `display_refresh_hz`, `display_frame_interval_ms`) and true clip-reveal
  side-pane slide animations for Navigation, Inspector, Comments, Markdown
  Source, and Accessibility Checker without canvas jitter or width shrinkage.
- Upgraded Read Aloud with Windows UTF-8 SAPI input encoding, Android PyJNIus
  `TextToSpeech` backend, sentence-level queue with selection/scroll follow,
  auto-advance timer, vector playback icons, and responsive mobile bar.
- Added Content Control (SDT) `Design Mode`, `temporary` and `multi_line`
  properties, interactive Display/Value editor, Picture `Change`/`Alt Text`,
  inline numeric `W`/`H`/`Rot` spinboxes, Table Layout `Select`/`View
  Gridlines`/`Split Table` and visual 3×3 alignment grid, and mobile touch
  handle/object drag priority before kinetic scrolling.
- Reorganized Backstage `About` (`Overview`, `Licenses`, `Contributors`,
  `User Guide`, `Shortcuts`), added System Information card, responsive
  2-column `<kbd>` shortcuts grid, Recovery Drafts timestamps, and two-finger
  Print Preview touch pinch zoom.

### Fixed

- Fixed `ESC` tofu insertion, Focus/Print/2-Page compounding 110% zoom,
  header/footer double-click selection jumps, rapid zoom skew, empty-line
  insert popup, Read Mode exit on document close/replace, and desktop dialog
  centering on offset/multi-monitor windows.
- Fixed Light theme button/menu visibility via per-`QMenu` theme filtering
  (keeping `QApplication.styleSheet()` empty for pure-palette dialogs), removed
  ribbon tab switch gray-out fade, rounded font size display to 1 decimal with
  click-anywhere dropdown opening, and unified rounded ribbon button chrome.
- Unlocked multi-section `measure_reuse`, `SplitParagraphOp` dirty hints,
  list-typing `fast_dirty`, batched `fill_clusters` drawing, bounded detached
  page raster LRU, non-blocking Android `content://` saves, mobile soft-keyboard
  activation, and Linux desktop profile lock (never booting mobile layout).
- Fixed Chart/Diagram selection frame remnants, Chart Data wheel isolation,
  Diagram `Ctrl+Z` overlay sync, `SolidSheets` launch typo, symbol picker
  mobile columns, CodeQL alert #4, and Pillow `ImageMath` CWE-190 security gate.

## [2.4.1] - 2026-12-29

### Added

- WYSIWYG font family picker (`WysiwygFontComboBox`) with Theme Fonts
  (`Headings` / `Body`), real-typeface previews, non-Latin script samples,
  live search filtering, high-contrast scrollbar, and popup resize grip.
- Painted canvas image crop overlay with dimmed mask and L-bracket crop handles.
- Equation Tools scale controls (`75%`, `100%`, `125%`, `150%`), Format Object
  pane color pickers and wired effects checkboxes, and standalone Developer
  builder script export.
- GitHub issue templates, pull request template, and Dependabot configuration.

### Fixed

- Android startup crash caused by stale `unified-libs` branch pinning in the
  Android release build and missing `chart_writer`/`diagrams`/`svg`/`metafile`
  validation in the native APK builder; verified live on Android hardware.
- Chart palette application for Line, Scatter, and Pie/Doughnut series,
  selected-node Diagram Promote/Demote, Diagram overlay theme preservation, and
  narrow mobile first-run sheet width.
- Upgraded smooth scroll and caret glide timers to 120 Hz `PreciseTimer`
  quartic easing and synchronized Web/PWA assets to `2.4.1`.

## [2.4.0] - 2026-12-29

### Added

- Unified Inspector object formatting for Images (`Format Picture…`), Charts,
  Diagrams, Text Boxes, and Shapes with exact object type headings.
- Live bookmark filtering, 1-indexed page badges, snippet tooltips, and
  right-click actions in the Navigator Marks tab.
- Diagram Design ribbon `Promote` and `Demote` hierarchy actions, contextual
  tab alignment, and 13-locale parity across all 761 UI strings.

### Fixed

- Fedora RPM installation (`AutoReqProv: no`, `_build_id_links none`, verified
  Fedora runtime dependencies, desktop/MIME post-install hooks).
- Flatpak runtime migration to active `org.freedesktop.Platform//25.08`,
  symlink-preserving AppImage staging, and zero-warning Windows/macOS/Linux
  PyInstaller specs.
- Initial Light-theme startup contrast for ribbon group labels and headless
  overlay guards.

## [2.3.0] - 2026-12-27

### Added

- Bundled 42 permissive open-licensed font clones (15 license files) with
  HarfBuzz GPOS/GSUB shaping and deterministic cross-platform metric resolution
  across desktop, Android, and Web builds.
- Vector layout rendering for DrawingML charts, DrawingML diagrams, and
  WMF/EMF metafiles (`metafile_shapes`) shared identically across the editor
  canvas and PDF export.
- Multi-metric PDF rendering parity analysis utilities (`tools/render_parity_metrics.py`)
  and a local user-path hygiene rule in `tools/check_security.py`.

### Changed

- Updated SolidWriting to depend on `unified-libs` `2.3.0` (`metafile`,
  `ooxml.charts`, and extended `msdoc` list, OfficeArt, and SPRM parsers).
- Standardized source, tests, and documentation on neutral document format
  terminology.

### Fixed

- Imported DOCX grouped pictures (`wpg:wgp`/`pic:pic`), row/cell-level table
  SDTs, conditional table band styles without overriding `Normal` paragraph
  spacing, explicit zero-indent overrides on list paragraphs, and Turkic
  (`tr`/`az`) uppercase `i` -> `İ` transforms.
- Fixed DOCX export schema validity (required `w:ptab` leader, valid `w14:docId`
  hex identifiers, and clean round-tripping of inherited paragraph overrides)
  and multi-font PDF `ToUnicode` CMap emission.
- Imported ODT `<draw:g>` groups, legacy OpenDocument XML namespaces, explicit
  tab stops, and hanging list indents.
- Upgraded legacy binary `.doc` import with run coalescing across identical
  character styles, `PlfLst`/`PlfLfo` numbering lists, legacy indents, caps,
  LCID language tags, tab stops, modern 8-byte table borders and 10-byte cell
  shading, row heights, variable-grid column span normalization, inline and
  floating OfficeArt pictures/shapes, WMF/EMF vector rendering, live
  header/footer `{page}`/`{pages}` fields, and section title-page/page-number
  restart metadata.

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
  crypto, multilingual hyphenation, symbol-font Unicode maps, document line-break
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
  verification corpus.
- Converted MS-DOC `\x0c` hard page breaks into paragraph `page_break_before`
  breaks instead of leaving raw form-feed characters in run text.
- Hardened RTF import to stop at the root group closing brace, preserve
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
