# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Point bookmarks must emit their own start before their end."""

from io import BytesIO
from xml.etree import ElementTree
from zipfile import ZipFile

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


def test_docx_point_bookmark_preserved_in_word_order() -> None:
    data = simple_docx(
        '<w:p><w:r><w:t>A</w:t></w:r><w:bookmarkStart w:id="1" w:name="point"/>'
        '<w:bookmarkEnd w:id="1"/><w:r><w:t>B</w:t></w:r></w:p>'
    )
    doc = run_import(data).doc
    exported = write_docx(doc)
    with ZipFile(BytesIO(exported.bytes)) as package:
        root = ElementTree.fromstring(package.read("word/document.xml"))
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraph = root.find(".//w:body/w:p", ns)
    assert paragraph is not None
    tags = [element.tag for element in paragraph]
    assert tags.index(f"{{{ns['w']}}}bookmarkStart") < tags.index(f"{{{ns['w']}}}bookmarkEnd")
    restored = run_import(exported.bytes).doc
    assert restored.bookmarks is not None
    mark = restored.bookmarks["point"]
    assert mark.start.offset == mark.end.offset == 1
