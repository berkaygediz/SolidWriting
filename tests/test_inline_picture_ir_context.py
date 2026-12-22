# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Drawing runs retain their context in the intermediate representation."""

from docx_fixture import document_xml, drawing_xml

from solidwriting.formats.docx.document_parser import parse_document_xml
from solidwriting.formats.docx.types import IRInlineImage, IRParagraph, WarningSink


def test_inline_image_ir_captures_run_context() -> None:
    drawing = drawing_xml("image1", 914400, 457200)
    body = (
        '<w:p><w:hyperlink r:id="link1"><w:r><w:rPr><w:b/></w:rPr>'
        f"{drawing}</w:r></w:hyperlink></w:p>"
    )
    parsed = parse_document_xml(document_xml(body), "word/document.xml", WarningSink())
    paragraph = parsed.blocks[0]
    assert isinstance(paragraph, IRParagraph)
    image = paragraph.inlines[0]
    assert isinstance(image, IRInlineImage)
    assert image.props is not None
    assert image.props.bold is True
    assert image.props.link_rel_id == "link1"
