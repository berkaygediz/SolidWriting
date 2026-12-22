# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the DOCX row-gap round-trip (P1#13 / GAP-1 tail).

``w:gridBefore`` / ``w:gridAfter`` (and their width siblings ``w:wBefore`` /
``w:wAfter``) let a table row leave leading or trailing grid columns empty.
The import keeps them on the model row, the writer re-emits them as the
first children of ``w:trPr`` (CT_TrPrBase order), and a short row is NOT
padded with filler cells to reach the grid width.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_4COL_GRID = (
    "<w:tblGrid>"
    '<w:gridCol w:w="2250"/><w:gridCol w:w="2250"/>'
    '<w:gridCol w:w="2250"/><w:gridCol w:w="2250"/>'
    "</w:tblGrid>"
)


def _export_xml(body: str) -> str:
    imported = run_import(simple_docx(body)).doc
    out = write_docx(imported)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def _import_model(body: str):
    return run_import(simple_docx(body)).doc


def test_grid_gap_counts_survive_the_roundtrip() -> None:
    xml = _export_xml(
        "<w:tbl>"
        "<w:tblPr><w:tblW w:type=\"dxa\" w:w=\"9000\"/></w:tblPr>"
        + _4COL_GRID
        + '<w:tr><w:trPr><w:gridBefore w:val="1"/><w:gridAfter w:val="1"/></w:trPr>'
        "<w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
    )
    assert '<w:gridBefore w:val="1"/>' in xml
    assert '<w:gridAfter w:val="1"/>' in xml


def test_grid_gap_widths_survive_the_roundtrip_both_units() -> None:
    xml = _export_xml(
        "<w:tbl>"
        "<w:tblPr><w:tblW w:type=\"dxa\" w:w=\"9000\"/></w:tblPr>"
        + _4COL_GRID
        + '<w:tr><w:trPr><w:gridBefore w:val="1"/>'
        '<w:wBefore w:w="1600" w:type="pct"/>'
        "</w:trPr>"
        "<w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc>"
        "</w:tr>"
        + "<w:tr><w:trPr>"
        '<w:gridAfter w:val="1"/>'
        '<w:wAfter w:w="1000" w:type="dxa"/>'
        "</w:trPr>"
        "<w:tc><w:p><w:r><w:t>c</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>d</w:t></w:r></w:p></w:tc>"
        "</w:tr>"
        "</w:tbl>"
    )
    assert '<w:wBefore w:w="1600" w:type="pct"/>' in xml
    assert '<w:wAfter w:w="1000" w:type="dxa"/>' in xml


def test_short_row_with_leading_gap_keeps_its_cells() -> None:
    doc = _import_model(
        "<w:tbl>"
        "<w:tblPr><w:tblW w:type=\"dxa\" w:w=\"9000\"/></w:tblPr>"
        + _4COL_GRID
        + '<w:tr><w:trPr><w:gridBefore w:val="2"/></w:trPr>'
        "<w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
    )
    row = doc.blocks[0].rows[0]
    assert row.grid_before == 2
    assert len(row.cells) == 2
    xml = _export_xml(
        "<w:tbl>"
        "<w:tblPr><w:tblW w:type=\"dxa\" w:w=\"9000\"/></w:tblPr>"
        + _4COL_GRID
        + '<w:tr><w:trPr><w:gridBefore w:val="2"/></w:trPr>'
        "<w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
    )
    first_row = xml.split("<w:tr>", 1)[1]
    assert first_row.count("<w:tc>") == 2
    assert '<w:gridBefore w:val="2"/>' in first_row


def test_pct_width_gap_lands_on_the_model_in_percent_units() -> None:
    doc = _import_model(
        "<w:tbl>"
        "<w:tblPr><w:tblW w:type=\"dxa\" w:w=\"9000\"/></w:tblPr>"
        + _4COL_GRID
        + "<w:tr><w:trPr>"
        '<w:gridBefore w:val="1"/>'
        '<w:wBefore w:w="1600" w:type="pct"/>'
        "</w:trPr>"
        "<w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
    )
    row = doc.blocks[0].rows[0]
    assert row.grid_before_width is not None
    assert row.grid_before_width.type == "pct"
    assert abs(row.grid_before_width.value - 32.0) < 1e-6
    assert row.grid_after_width is None


def test_a_row_without_a_gap_carries_none() -> None:
    doc = _import_model(
        "<w:tbl>"
        "<w:tblPr><w:tblW w:type=\"dxa\" w:w=\"9000\"/></w:tblPr>"
        + _4COL_GRID
        + "<w:tr>"
        "<w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "</w:tr></w:tbl>"
    )
    row = doc.blocks[0].rows[0]
    assert row.grid_before is None
    assert row.grid_after is None
