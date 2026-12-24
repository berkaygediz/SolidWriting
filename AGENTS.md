# AGENTS.md

SolidWriting is a local-first desktop and mobile word processor built with Python and PySide6 that opens DOCX, DOC, DOCM, ODT/OTT/FODT, RTF, Markdown and HTML documents and exports DOCX, DOCM, ODT/OTT/FODT, RTF, Markdown, HTML and PDF through a deterministic Qt canvas layout.
This file is the entry point for contributors.

## Hard rules

1. Run the quality gates after every change:

       python -m pytest
       python -m ruff check .
       python -m mypy solidwriting
       python tools/check_docs.py --check
       python tools/check_version.py --check

2. Treat the canvas painting pipeline under `solidwriting/ui` (scene, paint layer,
   renderer, and Qt canvas adapter) as sensitive. Do not restructure it without
   explicit approval.
3. A behavior change ships with a regression test. Search `tests/` before writing
   so test names never collide.
4. Edit an existing test only when it pins behavior the change deliberately
   alters, and report the file, line, and reason.
5. Performance budgets are never weakened. Environmental guards are the accepted
   way to handle load-sensitive wall-clock tests.
6. Adopting or replacing a third-party library requires a measurement report
   before approval.
7. Commit messages are one clear imperative sentence without emoji,
   conventional-commit prefixes, or AI trailers.
8. Identifiers are snake_case, packages and modules are lowercase, and docstrings
   describe the code in plain English.

## Repository layout

    solidwriting/          the Python package
      model/               document model: blocks, runs, styles, operations
      layout/              pagination, geometry, measurement, lists, tables
      io/                  docx import and export, pdf export, recalc tools
      input/               keymap, selection controller, IME proxy, clipboard
      ui/                  Qt shell: editor app, ribbon, panes, dialogs, canvas
      editor/              runtime: command dispatch, undo/redo, state
    tests/                 pytest suite
    tools/                 fixture, version, and documentation checks
    packaging/             desktop and Android packaging
    docs/                  architecture, formats, testing, deployment, and UI guides

Shared standard-library-only modules live in the separate `unified-libs`
repository as `unified_libs`. Keep the two repositories in sibling directories
during development.

## Conventions

Python 3.14 and PySide6-Essentials 6.12.1 are the target runtime. Qt code lives
under `ui/`. Model, layout, IO, and editor code stays importable without a Qt
display. Text offsets crossing the docx boundary use UTF-16 code units; helpers
live in `unified_libs.unicode_text`. Tests run offscreen by default. Documents
are written in English, and generated files are never committed.
