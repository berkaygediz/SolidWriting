# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip for ``w:cnfStyle`` in a cell's ``w:tcPr``.

The conditional-format style id (e.g. ``firstRow``, ``lastColumn``) is kept
verbatim: an authored value survives import and is re-emitted at its
schema-ordered position (before ``w:tcW``). A cell without one emits nothing.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def _export_xml(body: str) -> str:
    doc = run_import(simple_docx(body)).doc
    out = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def _table(cell_tcpr: str) -> str:
    return (
        "<w:tbl><w:tblPr><w:tblLayout w:type=\"fixed\"/></w:tblPr>"
        "<w:tblGrid><w:gridCol w:w=\"3000\"/></w:tblGrid>"
        f"<w:tr><w:tc>{cell_tcpr}"
        "<w:p><w:r><w:t>x</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )


def test_cnf_style_survives_the_round_trip() -> None:
    xml = _export_xml(_table("<w:tcPr><w:cnfStyle w:val=\"firstRow\"/></w:tcPr>"))
    assert '<w:cnfStyle w:val="firstRow"/>' in xml


def test_cell_without_cnf_style_emits_nothing() -> None:
    xml = _export_xml(_table("<w:tcPr/>"))
    assert "cnfStyle" not in xml
