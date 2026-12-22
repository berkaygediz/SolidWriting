# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline image payloads export as drawings in their original paragraph."""

from dataclasses import replace
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from docx_fixture import PNG_1PX
from test_engine import doc_of, para

from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import InlineImage, Run


def test_inline_image_run_export_keeps_paragraph_order() -> None:
    paragraph = para("Before")
    style = paragraph.runs[0].style
    image = InlineImage(src="test-image", width_px=40, height_px=20)
    paragraph = replace(
        paragraph,
        runs=(
            Run("Before", style),
            Run("\ufffc", replace(style, inline_image=image)),
            Run("After", style),
        ),
    )
    result = write_docx(doc_of(paragraph), images={"test-image": PNG_1PX})
    with ZipFile(BytesIO(result.bytes)) as package:
        root = ElementTree.fromstring(package.read("word/document.xml"))
        assert any(name.startswith("word/media/") for name in package.namelist())
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    body = root.find("w:body", ns)
    assert body is not None
    paragraphs = body.findall("w:p", ns)
    assert len(paragraphs) == 1
    children = paragraphs[0].findall("w:r", ns)
    assert len(children) == 3
    assert children[0].find("w:t", ns).text == "Before"
    assert children[1].find("w:drawing", ns) is not None
    assert children[2].find("w:t", ns).text == "After"
