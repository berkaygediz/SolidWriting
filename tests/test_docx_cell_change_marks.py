# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the verbatim round-trip of tracked cell marks (w:cellIns,
w:cellDel, w:cellMerge).

OOXML records tracked table edits at the cell level with these elements in
w:tcPr; SolidWriting keeps them as one verbatim subtree so the export carries
what the import read.

No Qt; the only I/O is the in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

_TABLE_BODY = (
    "<w:tbl>"
    '<w:tblGrid><w:gridCol w:w="3000"/></w:tblGrid>'
    "<w:tr>"
    "<w:tc><w:tcPr>"
    '<w:tcPrChange w:id="39" w:author="H" w:date="2024-05-06T07:08:09Z">'
    "<w:tcPr><w:vAlign w:val=\"center\"/></w:tcPr>"
    "</w:tcPrChange>"
    '<w:cellIns w:id="31" w:author="Ada &amp; Co" w:date="2024-05-06T07:08:09Z"/>'
    '<w:cellDel w:id="32" w:author="Grace" w:date="2024-05-06T07:08:09Z"/>'
    "</w:tcPr>"
    "<w:p><w:r><w:t>cell</w:t></w:r></w:p>"
    "</w:tc>"
    "</w:tr>"
    "</w:tbl>"
)

_MERGED_TABLE_BODY = (
    "<w:tbl>"
    '<w:tblGrid><w:gridCol w:w="3000"/></w:tblGrid>'
    "<w:tr>"
    "<w:tc><w:tcPr>"
    '<w:cellMerge w:id="33" w:author="Edsger" w:date="2024-05-06T07:08:09Z" w:type="restart"/>'
    '<w:cellIns w:id="34" w:author="Edsger" w:date="2024-05-06T07:08:09Z"/>'
    '<w:cellDel w:id="35" w:author="Edsger" w:date="2024-05-06T07:08:09Z"/>'
    "</w:tcPr>"
    "<w:p><w:r><w:t>cell</w:t></w:r></w:p>"
    "</w:tc>"
    "</w:tr>"
    "</w:tbl>"
)

_MARK_ONLY_BODY = (
    "<w:tbl>"
    '<w:tblGrid><w:gridCol w:w="3000"/></w:tblGrid>'
    "<w:tr>"
    "<w:tc><w:tcPr>"
    '<w:cellDel w:id="41" w:author="Ada" w:date="2024-05-06T07:08:09Z"/>'
    "</w:tcPr>"
    "<w:p><w:r><w:t>cell</w:t></w:r></w:p>"
    "</w:tc>"
    "</w:tr>"
    "</w:tbl>"
)


def hand_written(body: str) -> bytes:
    """A minimal package: Content_Types + document.xml."""
    parts = {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
    return make_docx(parts)


def read_part(result_bytes: bytes, name: str) -> str:
    with zipfile.ZipFile(io.BytesIO(result_bytes)) as zf:
        return zf.read(name).decode("utf-8")


def _first_cell_tcpr(xml: str) -> str:
    start = xml.index("<w:tcPr>")
    end = xml.index("</w:tcPr>", start) + len("</w:tcPr>")
    return xml[start:end]


def test_cell_marks_survive_the_import_and_export_roundtrip() -> None:
    imported = run_import(hand_written(_TABLE_BODY)).doc
    cell = imported.blocks[0].rows[0].cells[0]
    mark_xml = cell.cell_mark_xml
    assert mark_xml is not None, "cellIns/cellDel were dropped on import"
    assert 'w:id="31"' in mark_xml
    assert 'w:id="32"' in mark_xml
    assert "<w:cellIns" in mark_xml
    assert "<w:cellDel" in mark_xml

    body_xml = read_part(write_docx(imported).bytes, "word/document.xml")
    tc_pr = _first_cell_tcpr(body_xml)
    assert 'w:id="31"' in tc_pr
    assert 'w:id="32"' in tc_pr
    assert "<w:cellIns" in tc_pr
    assert "<w:cellDel" in tc_pr


def test_cell_marks_keep_their_tcpr_order_cellins_celldel_cellmerge() -> None:
    imported = run_import(hand_written(_MERGED_TABLE_BODY)).doc
    cell = imported.blocks[0].rows[0].cells[0]
    mark_xml = cell.cell_mark_xml
    assert mark_xml is not None
    assert mark_xml.index("<w:cellIns") < mark_xml.index("<w:cellDel")
    assert mark_xml.index("<w:cellDel") < mark_xml.index("<w:cellMerge")

    body_xml = read_part(write_docx(imported).bytes, "word/document.xml")
    tc_pr = _first_cell_tcpr(body_xml)
    assert tc_pr.index("<w:cellIns") < tc_pr.index("<w:cellDel")
    assert tc_pr.index("<w:cellDel") < tc_pr.index("<w:cellMerge")


def test_a_cell_with_only_marks_and_no_other_props_roundtrips() -> None:
    imported = run_import(hand_written(_MARK_ONLY_BODY)).doc
    cell = imported.blocks[0].rows[0].cells[0]
    mark_xml = cell.cell_mark_xml
    assert mark_xml is not None
    assert '<w:cellDel w:id="41"' in mark_xml

    body_xml = read_part(write_docx(imported).bytes, "word/document.xml")
    tc_pr = _first_cell_tcpr(body_xml)
    assert '<w:cellDel w:id="41"' in tc_pr
