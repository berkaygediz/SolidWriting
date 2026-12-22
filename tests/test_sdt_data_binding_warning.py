# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Report unsupported content-control data binding without dropping its text."""

import pytest
from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Paragraph


@pytest.mark.parametrize("inline", [False, True])
def test_sdt_data_binding_loss_warning(inline: bool) -> None:
    content = '<w:r><w:t>Visible</w:t></w:r>' if inline else (
        '<w:p><w:r><w:t>Visible</w:t></w:r></w:p>'
    )
    sdt = (
        '<w:sdt><w:sdtPr><w:alias w:val="Bound"/>'
        '<w:dataBinding w:storeItemID="{123}" w:xpath="/root/value"/>'
        f'</w:sdtPr><w:sdtContent>{content}</w:sdtContent></w:sdt>'
    )
    body = f"<w:p>{sdt}</w:p>" if inline else sdt
    data = make_docx(
        {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
    )
    result = run_import(data)
    assert any(w.code == "sdt-data-binding-dropped" for w in result.warnings)
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == "Visible"
