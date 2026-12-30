# SolidWriting

SolidWriting is a desktop and mobile word processor for DOCX, DOC, DOCM, ODT/OTT/FODT, RTF, Markdown and HTML files, with PDF export.

Current release: **2.5.0** (see [CHANGELOG.md](CHANGELOG.md)).

## Features

- Native `.docx` import and export with styles, tables, images, floating text boxes,
  content controls (Rich Text, Plain Text, Check Box, Drop-Down, Combo Box, Date Picker),
  charts, diagrams, equations, and tracked content.
- Import and export for ODT/OTT/FODT, DOC/DOCM, RTF, HTML, Markdown, and PDF.
- WYSIWYG font family picker with Theme Fonts, native script previews, and 42 bundled
  open-licensed fonts across desktop, Android, and Web.
- 30 built-in starter templates for letters, reports, plans, invoices, memos,
  checklists, editorial layouts, and more, each with a live preview in the
  Start screen.
- Seven workspace themes, fifteen interface locales, Paste Special, Mail Merge,
  Accessibility Checker, Read Aloud, Navigator (Headings / Pages / Marks), and a command palette.
- Recoverable autosave, print preview, PDF export, and MCP tool integration.
- The same editing model on desktop, Android, and Web/PWA through native packaging.

## Requirements

- Python 3.14 or newer
- PySide6-Essentials 6.12.1 or newer
- `unified-libs` 2.5.0 or newer
- PDF export uses reportlab, fontTools, and uharfbuzz

## Install from source

Keep the `SolidWriting` and `unified-libs` repositories in sibling directories:

```bash
git clone https://github.com/berkaygediz/SolidWriting
git clone https://github.com/berkaygediz/unified-libs
cd SolidWriting
uv sync --all-extras
uv run solidwriting
```

The shared libraries live in the separate
[unified-libs](https://github.com/berkaygediz/unified-libs) repository. Install
the complete package or individual extras such as `unified-libs[unicode-text]`,
`unified-libs[xml]`, or `unified-libs[table-formula]`.

Start the editor with `uv run python run_solidwriting.py` or
`python -m solidwriting`, optionally with a document path and flags such as
`--readonly` or `--theme dark`.

## Tests and quality gates

```bash
uv run python -m pytest
uv run python -m ruff check .
uv run python -m mypy solidwriting
uv run python tools/check_docs.py --check
uv run python tools/check_version.py --check
```

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Formats](docs/FORMAT_PARITY_INDEX.md)
- [Localization](docs/LOCALIZATION.md)
- [Performance](docs/PERFORMANCE.md)
- [Testing](docs/TESTING.md)
- [Deployment](docs/DEPLOYMENT.md)
- [UI and UX](docs/UI_UX_SPEC.md)
- [Ecosystem integrations](docs/ECOSYSTEM_INTEGRATIONS.md)
- [Qt distribution audit](docs/QT_DISTRIBUTION_AUDIT.md)

## Contributing

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request. Security
reports follow [SECURITY.md](SECURITY.md). Participation is governed by
[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md), and support channels are listed in
[SUPPORT.md](SUPPORT.md).

## License

Apache-2.0. See [LICENSE](LICENSE), [NOTICE](NOTICE), and
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
