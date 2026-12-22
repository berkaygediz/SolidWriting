# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the DOCX table grid re-emission (P1#1 / GAP-3).

A fixed-layout table with an absolute (dxa) preferred width re-emits its
``w:gridCol`` entries at the SAME absolute total from the source, not at a
house constant. Percentage tables keep the proportional 9000-twips grid
because the fractions are all that survive of their width.
"""

from __future__ import annotations

import io
import re
import zipfile

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def _export_xml(body: str) -> str:
    doc = run_import(simple_docx(body)).doc
    out = write_docx(doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def _grid_total(xml: str) -> int:
    return sum(
        int(m.group(1))
        for m in re.finditer(r'<w:gridCol w:w="(\d+)"/>', xml)
    )


def test_re_emits_the_grid_at_the_source_absolute_width() -> None:
    xml = _export_xml(
        '<w:tbl><w:tblPr><w:tblW w:type="dxa" w:w="7200"/><w:tblLayout w:type="fixed"/></w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="3600"/><w:gridCol w:w="3600"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    assert _grid_total(xml) == 7200


def test_percentage_table_keeps_the_proportional_grid() -> None:
    xml = _export_xml(
        '<w:tbl><w:tblPr><w:tblW w:type="pct" w:w="5000"/></w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="4800"/><w:gridCol w:w="2400"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    assert _grid_total(xml) == 9000
