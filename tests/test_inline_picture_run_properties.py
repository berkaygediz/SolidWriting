# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Inline drawings retain their run properties on DOCX export."""

from dataclasses import replace
from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from docx_fixture import PNG_1PX
from test_engine import doc_of, para

from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import InlineImage, Run


def test_inline_picture_preserves_run_properties() -> None:
    paragraph = para("before")
    style = replace(
        paragraph.runs[0].style,
        inline_image=InlineImage(src="image", width_px=40, height_px=20),
        bold=True,
        hidden=True,
    )
    paragraph = replace(paragraph, runs=(Run("\ufffc", style),))
    data = write_docx(doc_of(paragraph), images={"image": PNG_1PX}).bytes
    with ZipFile(BytesIO(data)) as package:
        root = ElementTree.fromstring(package.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    run = root.find(".//w:r[w:drawing]", ns)
    assert run is not None
    assert run.find("w:rPr/w:b", ns) is not None
    assert run.find("w:rPr/w:vanish", ns) is not None
