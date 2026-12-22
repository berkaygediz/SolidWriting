# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline DOCX soft-break preservation and layout regressions."""

from io import BytesIO
from zipfile import ZipFile

import pymupdf
from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.formats.pdf.render_pdf import run_pdf_export
from solidwriting.model.document import SOFT_LINE_BREAK, Paragraph


def test_docx_soft_break_inline_imports_as_hard_break_in_same_paragraph() -> None:
    data = simple_docx(
        "<w:p><w:r><w:t>first</w:t><w:br/><w:t>second</w:t></w:r></w:p>"
    )
    result = run_import(data)

    assert len(result.doc.blocks) == 1
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == f"first{SOFT_LINE_BREAK}second"
    assert "soft-breaks" not in {warning.code for warning in result.warnings}


def test_docx_soft_break_inline_round_trips_as_w_br_without_paragraph_split() -> None:
    data = simple_docx(
        "<w:p><w:r><w:t>first</w:t><w:br/><w:t>second</w:t></w:r></w:p>"
    )
    imported = run_import(data)
    exported = write_docx(imported.doc).bytes

    with ZipFile(BytesIO(exported)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert "<w:br/>" in xml
    assert "<w:t>first</w:t>" in xml
    assert "<w:t>second</w:t>" in xml

    restored = run_import(exported)
    assert len(restored.doc.blocks) == 1
    paragraph = restored.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == f"first{SOFT_LINE_BREAK}second"


def test_docx_soft_break_inline_pdf_renders_both_lines_at_distinct_baselines() -> None:
    data = simple_docx(
        "<w:p><w:r><w:t>first</w:t><w:br/><w:t>second</w:t></w:r></w:p>"
    )
    imported = run_import(data)
    pdf = run_pdf_export(imported.doc)

    with pymupdf.open(stream=pdf.bytes, filetype="pdf") as document:
        spans = [
            span
            for block in document[0].get_text("dict")["blocks"]
            if block["type"] == 0
            for line in block["lines"]
            for span in line["spans"]
        ]
    first = next(span for span in spans if "first" in span["text"])
    second = next(span for span in spans if "second" in span["text"])
    assert first["origin"][1] < second["origin"][1]


def test_docx_soft_break_inline_pdf_stops_before_following_run() -> None:
    data = simple_docx(
        "<w:p><w:r><w:t>first</w:t></w:r>"
        "<w:r><w:br/></w:r>"
        "<w:r><w:t>second</w:t></w:r></w:p>"
    )
    imported = run_import(data)
    pdf = run_pdf_export(imported.doc)

    with pymupdf.open(stream=pdf.bytes, filetype="pdf") as document:
        spans = [
            span
            for block in document[0].get_text("dict")["blocks"]
            if block["type"] == 0
            for line in block["lines"]
            for span in line["spans"]
        ]
    first = next(span for span in spans if "first" in span["text"])
    second = next(span for span in spans if "second" in span["text"])
    assert first["origin"][1] < second["origin"][1]


def test_docx_soft_break_inline_pdf_preserves_empty_break_lines() -> None:
    leading = simple_docx(
        "<w:p><w:r><w:br/></w:r><w:r><w:t>second</w:t></w:r></w:p>"
    )
    leading_pdf = run_pdf_export(run_import(leading).doc)
    with pymupdf.open(stream=leading_pdf.bytes, filetype="pdf") as document:
        leading_spans = [
            span
            for block in document[0].get_text("dict")["blocks"]
            if block["type"] == 0
            for line in block["lines"]
            for span in line["spans"]
        ]
    assert any("second" in span["text"] for span in leading_spans)

    consecutive = simple_docx(
        "<w:p><w:r><w:t>first</w:t></w:r>"
        "<w:r><w:br/><w:br/></w:r>"
        "<w:r><w:t>last</w:t></w:r></w:p>"
    )
    consecutive_pdf = run_pdf_export(run_import(consecutive).doc)
    with pymupdf.open(stream=consecutive_pdf.bytes, filetype="pdf") as document:
        spans = [
            span
            for block in document[0].get_text("dict")["blocks"]
            if block["type"] == 0
            for line in block["lines"]
            for span in line["spans"]
        ]
    first = next(span for span in spans if "first" in span["text"])
    last = next(span for span in spans if "last" in span["text"])
    assert last["origin"][1] - first["origin"][1] > 20.0
