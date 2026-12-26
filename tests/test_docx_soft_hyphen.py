# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML optional hyphens survive import and export."""

import io
import zipfile

from docx_fixture import simple_docx
from unified_libs.xml.model import XmlNode

from solidwriting.formats.docx import document_parser as parser
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import WarningSink
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Paragraph


def test_docx_soft_hyphen_roundtrip() -> None:
    source = simple_docx(
        "<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>inter</w:t>"
        "<w:softHyphen/><w:t>national</w:t></w:r></w:p>"
    )
    doc = run_import(source).doc
    paragraph = doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == "inter\u00adnational"
    assert paragraph.runs[0].style.bold is True

    exported = write_docx(doc).bytes
    with zipfile.ZipFile(io.BytesIO(exported)) as archive:
        assert b"<w:softHyphen/>" in archive.read("word/document.xml")
    restored = run_import(exported).doc.blocks[0]
    assert isinstance(restored, Paragraph)
    assert "".join(run.text for run in restored.runs) == "inter\u00adnational"


def test_docx_soft_hyphen_suppressed_field_result() -> None:
    ctx = parser._new_ctx(WarningSink(), False, {}, False)
    field = parser.FieldState(suppress_result=True)
    out = []
    node = XmlNode("w:r", {}, (XmlNode("w:softHyphen", {}, ()),))
    parser.parse_run(node, out, ctx, field)
    assert out == []


def test_docx_soft_hyphen_subclass_tag() -> None:
    ctx = parser._new_ctx(WarningSink(), False, {}, False)
    # Other tag comparisons use the existing hooks, so exercise the new branch
    # with a subclass that permits those comparisons.
    class SoftTag(str):
        def __eq__(self, other: object) -> bool:
            if other == "w:softHyphen":
                raise AssertionError("unexpected soft hyphen comparison")
            return super().__eq__(other)

    out = []
    node = XmlNode("w:r", {}, (XmlNode(SoftTag("w:softHyphen"), {}, ()),))
    parser.parse_run(node, out, ctx, parser.FieldState())
    assert out[0].text == "\u00ad"
