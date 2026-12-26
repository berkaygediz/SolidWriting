# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Boundary, import-hygiene, and round-trip tests for formats and external libraries."""

from __future__ import annotations

import ast
import importlib
import importlib.util
from pathlib import Path

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

ROOT = Path(__file__).resolve().parents[1]
LIBRARY_PACKAGES = (
    "unified_libs.unicode_text",
    "unified_libs.xml",
    "unified_libs.cfb",
    "unified_libs.odttf",
    "unified_libs.ooxml_crypto",
    "unified_libs.table_formula",
    "unified_libs.hyphenation",
    "unified_libs.textprep",
    "unified_libs.math",
    "unified_libs.msdoc",
    "unified_libs.ooxml",
    "unified_libs.opc",
)
LIBRARY_SUBMODULES = (
    "unified_libs.ooxml.wml",
    "unified_libs.xml.nodes",
)
FORMAT_PACKAGES = (
    "solidwriting.formats",
    "solidwriting.formats.builder",
    "solidwriting.formats.doc",
    "solidwriting.formats.docx",
    "solidwriting.formats.odt",
    "solidwriting.formats.rtf",
    "solidwriting.formats.html",
    "solidwriting.formats.markdown",
    "solidwriting.formats.recalc",
    "solidwriting.formats.pdf",
)


def _solidwriting_imports(py_file: Path) -> list[tuple[int, str, int]]:
    tree = ast.parse(py_file.read_text(encoding="utf-8"))
    imports: list[tuple[int, str, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.extend((node.lineno, alias.name, 0) for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imports.append((node.lineno, node.module or "", node.level))
    return imports


def _package_root(module: str) -> Path:
    return ROOT.joinpath(*module.split("."))


def test_libraries_and_formats_import_cleanly() -> None:
    for name in LIBRARY_PACKAGES:
        mod = importlib.import_module(name)
        assert hasattr(mod, "__all__"), name
        for symbol in mod.__all__:
            assert hasattr(mod, symbol) or importlib.util.find_spec(f"{name}.{symbol}")
    for name in LIBRARY_SUBMODULES:
        importlib.import_module(name)
    for name in FORMAT_PACKAGES:
        importlib.import_module(name)


def test_formats_have_no_qt_or_ui_dependencies() -> None:
    root = ROOT / "solidwriting" / "formats"
    for py_file in sorted(root.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        for _, module, level in _solidwriting_imports(py_file):
            if level == 0:
                assert not module.startswith(("PySide6", "PyQt5", "PyQt6")), py_file
                assert not module.startswith("solidwriting.ui"), py_file


def test_legacy_library_and_format_paths_are_removed() -> None:
    removed = (
        ROOT / "solidwriting" / "libs",
        ROOT / "solidwriting" / "packages",
        ROOT / "solidwriting" / "io",
        ROOT / "solidwriting" / "layout" / "textprep",
        ROOT / "solidwriting" / "layout" / "math",
        ROOT / "solidwriting" / "model" / "math.py",
        ROOT / "solidwriting" / "model" / "utf16.py",
        ROOT / "solidwriting" / "model" / "segmenter.py",
        ROOT / "solidwriting" / "model" / "table_formula.py",
        ROOT / "solidwriting" / "model" / "_segdata.py",
    )
    for path in removed:
        assert not path.exists(), path
    fonts_dir = ROOT / "solidwriting" / "assets" / "fonts"
    assert len(list(fonts_dir.glob("*.ttf"))) == 42
    assert len(list(fonts_dir.glob("*-LICENSE.txt"))) == 15


def test_docx_and_odt_roundtrip_via_formats_entrypoints() -> None:
    from solidwriting.formats.docx import import_docx, write_docx
    from solidwriting.formats.odt import is_odt_package, run_odt_import, write_odt

    sec = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    cs = CharStyle(
        font_family="Georgia, serif",
        font_size_px=14,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )
    ps = ParaStyle(
        align="left",
        line_height=1.2,
        space_before_px=0,
        space_after_px=0,
        indent_first_line_px=0,
        indent_left_px=0,
    )
    doc = Document(
        section=sec,
        blocks=(
            Paragraph(
                id="p1",
                revision=0,
                runs=(Run(text="Packages round-trip", style=cs),),
                style=ps,
            ),
        ),
    )

    docx_bytes = write_docx(doc).bytes
    docx_res = import_docx(docx_bytes)
    assert any(
        isinstance(b, Paragraph) and "Packages round-trip" in "".join(r.text for r in b.runs)
        for b in docx_res.doc.blocks
    )

    odt_bytes = write_odt(doc).bytes
    assert is_odt_package(odt_bytes)
    odt_res = run_odt_import(odt_bytes)
    assert any(
        isinstance(b, Paragraph) and "Packages round-trip" in "".join(r.text for r in b.runs)
        for b in odt_res.doc.blocks
    )
