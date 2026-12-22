# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Warnings for VML horizontal rules that need special layout."""

from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Paragraph


def test_vml_horizontal_rule_reports_unsupported_geometry() -> None:
    body = (
        '<w:p><w:r><w:t>before</w:t><w:pict>'
        '<v:rect xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:o="urn:schemas-microsoft-com:office:office" '
        'style="width:0;height:1.5pt" o:hr="t" o:hrstd="t" '
        'fillcolor="#a0a0a0" stroked="f"/>'
        '</w:pict><w:t>after</w:t></w:r></w:p>'
    )
    result = run_import(
        make_docx(
            {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
        )
    )
    assert "vml-horizontal-rule-unsupported" in {warning.code for warning in result.warnings}
    assert "".join(
        run.text
        for block in result.doc.blocks
        if isinstance(block, Paragraph)
        for run in block.runs
    ) == "beforeafter"


def test_vml_non_horizontal_shape_has_no_horizontal_rule_warning() -> None:
    body = (
        '<w:p><w:r><w:pict><v:rect xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:o="urn:schemas-microsoft-com:office:office" '
        'style="width:30pt;height:10pt" o:hr="f"/></w:pict></w:r></w:p>'
    )
    result = run_import(
        make_docx(
            {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
        )
    )
    assert "vml-horizontal-rule-unsupported" not in {warning.code for warning in result.warnings}
