# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Pagination of DOCX paragraphs containing inline soft line breaks."""

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Paragraph


def test_docx_page_break_before_inline_soft_break_once() -> None:
    result = run_import(simple_docx(
        "<w:p><w:r><w:t>previous</w:t></w:r></w:p>"
        "<w:p><w:pPr><w:pageBreakBefore/></w:pPr>"
        "<w:r><w:t>one</w:t><w:br/><w:br/><w:t>two</w:t></w:r></w:p>"
    ))
    paragraphs = result.doc.blocks
    assert all(isinstance(p, Paragraph) for p in paragraphs)
    assert [p.style.page_break_before for p in paragraphs] == [None, True]
    engine = create_layout_engine()
    initial = engine.layout(result.doc)
    incremental = engine.layout(result.doc, dirty_block_ids=[paragraphs[-1].id])
    fresh = create_layout_engine().layout(result.doc)
    assert len(initial.pages) == len(incremental.pages) == len(fresh.pages) == 2
    assert incremental == fresh


def test_docx_page_break_before_and_inline_page_break_keep_following_content() -> None:
    result = run_import(simple_docx(
        "<w:p><w:pPr><w:pageBreakBefore/></w:pPr>"
        '<w:r><w:t>one</w:t><w:br/><w:t>two</w:t><w:br w:type="page"/>'
        "<w:t>three</w:t><w:br/><w:t>four</w:t></w:r></w:p>"
    ))
    assert all(isinstance(p, Paragraph) for p in result.doc.blocks)
    assert [p.style.page_break_before for p in result.doc.blocks] == [True, True]
    assert [
        "".join(run.text for run in paragraph.runs) for paragraph in result.doc.blocks
    ] == ["one\u2028two", "three\u2028four"]
