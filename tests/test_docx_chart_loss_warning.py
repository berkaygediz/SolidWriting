# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Warnings for unsupported chart drawings."""

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Paragraph


def test_docx_chart_skipped_warning_identifies_content_loss() -> None:
    body = (
        '<w:p><w:r><w:t>before</w:t><w:drawing><wp:inline>'
        '<a:graphic><a:graphicData '
        'uri="http://schemas.openxmlformats.org/drawingml/2006/chart">'
        '<c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        'r:id="rIdChart"/></a:graphicData></a:graphic>'
        '</wp:inline></w:drawing><w:t>after</w:t></w:r></w:p>'
    )
    result = run_import(
        make_docx(
            {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
        )
    )
    codes = {warning.code for warning in result.warnings}
    assert "chart-skipped" in codes
    assert "images-skipped" not in codes
    assert (
        "".join(
            run.text
            for block in result.doc.blocks
            if isinstance(block, Paragraph)
            for run in block.runs
        )
        == "beforeafter"
    )
