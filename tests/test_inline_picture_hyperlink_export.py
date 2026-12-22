# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline image hyperlinks are written with their drawing."""

from dataclasses import replace
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

import pytest
from docx_fixture import PNG_1PX
from test_engine import doc_of, para

from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import InlineImage, Run

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG = "http://schemas.openxmlformats.org/package/2006/relationships"


@pytest.mark.parametrize("link", ["#bookmark", "https://example.com/picture"])
def test_inline_picture_hyperlink_export(link: str) -> None:
    paragraph = para("Before")
    style = paragraph.runs[0].style
    image = InlineImage(src="image", width_px=40, height_px=20)
    paragraph = replace(
        paragraph,
        runs=(
            Run("Before", style),
            Run("\ufffc", replace(style, inline_image=image, link=link)),
            Run("After", style),
        ),
    )
    result = write_docx(doc_of(paragraph), images={"image": PNG_1PX})
    with ZipFile(BytesIO(result.bytes)) as package:
        root = ElementTree.fromstring(package.read("word/document.xml"))
        rels = ElementTree.fromstring(package.read("word/_rels/document.xml.rels"))
    hyperlink = root.find(f".//{{{W}}}hyperlink")
    assert hyperlink is not None
    assert hyperlink.find(f"{{{W}}}r/{{{W}}}drawing") is not None
    if link.startswith("#"):
        assert hyperlink.get(f"{{{W}}}anchor") == "bookmark"
    else:
        rel_id = hyperlink.get(f"{{{R}}}id")
        rel = next(node for node in rels.findall(f"{{{PKG}}}Relationship")
                   if node.get("Id") == rel_id)
        assert rel.get("Target") == link
        assert rel.get("TargetMode") == "External"
