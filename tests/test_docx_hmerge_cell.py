# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the w:hMerge horizontal-merge legacy element.

No Qt; the DOCX is read from an in-memory zip."""

from __future__ import annotations

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import

BODY = (
    "<w:tbl><w:tblGrid>"
    '<w:gridCol w:w="1000"/><w:gridCol w:w="1000"/><w:gridCol w:w="1000"/>'
    "</w:tblGrid>"
    "<w:tr>"
    '<w:tc><w:tcPr><w:hMerge w:val="restart"/></w:tcPr>'
    "<w:p><w:r><w:t>left</w:t></w:r></w:p></w:tc>"
    '<w:tc><w:tcPr><w:hMerge w:val="continue"/></w:tcPr>'
    "<w:p><w:r><w:t>drop-me</w:t></w:r></w:p></w:tc>"
    "<w:tc><w:p><w:r><w:t>right</w:t></w:r></w:p></w:tc>"
    "</w:tr></w:tbl>"
)


def test_h_merge_restart_collapses_the_continuation_cell() -> None:
    res = run_import(simple_docx(BODY))
    table = res.doc.blocks[0]
    assert len(table.rows[0].cells) == 2
    assert table.rows[0].cells[0].col_span == 2
    texts = [
        "".join(run.text for block in cell.blocks for run in getattr(block, "runs", ()))
        for cell in table.rows[0].cells
    ]
    assert texts == ["left", "right"]


def test_h_merge_continuation_content_is_dropped_with_a_warning() -> None:
    res = run_import(simple_docx(BODY))
    assert any(w.code == "hmerge-dropped-content" for w in res.warnings)


def test_h_merge_continuation_without_a_restart_is_kept() -> None:
    body = (
        "<w:tbl><w:tblGrid>"
        '<w:gridCol w:w="1000"/>'
        "</w:tblGrid>"
        "<w:tr><w:tc><w:tcPr><w:hMerge w:val=\"continue\"/></w:tcPr>"
        "<w:p><w:r><w:t>orphan</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    res = run_import(simple_docx(body))
    assert len(res.doc.blocks[0].rows[0].cells) == 1
    assert not any(w.code == "hmerge-dropped-content" for w in res.warnings)
