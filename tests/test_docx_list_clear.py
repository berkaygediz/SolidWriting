# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""List opt-out: clearing a list and its exported XML."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, REL_TYPES, RelSpec, document_xml, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Document, Paragraph

# A paragraph style that carries numbering (numId 1), plus a real numbering part.
STYLES = """<?xml version="1.0"?>
<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>
  <w:style w:type="paragraph" w:styleId="ListStyle">
    <w:name w:val="List Style"/><w:basedOn w:val="Normal"/>
    <w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr></w:pPr>
  </w:style>
</w:styles>"""

NUMBERING = """<?xml version="1.0"?>
<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:numFmt w:val="decimal"/>
    <w:lvlText w:val="%1."/></w:lvl></w:abstractNum>
  <w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>
</w:numbering>"""


def import_doc(body: str):
    return run_import(
        make_docx(
            {
                "[Content_Types].xml": CONTENT_TYPES_XML,
                "word/document.xml": document_xml(body),
                "word/_rels/document.xml.rels": rels_xml(
                    [
                        RelSpec(id="rS", type=REL_TYPES.styles, target="styles.xml"),
                        RelSpec(id="rN", type=REL_TYPES.numbering, target="numbering.xml"),
                    ]
                ),
                "word/styles.xml": STYLES,
                "word/numbering.xml": NUMBERING,
            }
        )
    ).doc


def para(b) -> Paragraph:
    assert b.kind == "paragraph"
    assert isinstance(b, Paragraph)
    return b


def exported_xml(d: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(d).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")

# ---------------------------------------------------------------------------


def test_inherits_the_styles_list_when_the_paragraph_has_no_wnumpr_sanity() -> None:
    r"""
    "inherits the style's list when the paragraph has no w:numPr (sanity)"
    """
    d = import_doc(
        '<w:p><w:pPr><w:pStyle w:val="ListStyle"/></w:pPr><w:r><w:t>item</w:t></w:r></w:p>'
    )
    assert para(d.blocks[0]).style.list is not None
    assert para(d.blocks[0]).style.list_cleared is None


def test_removes_the_inherited_list_on_an_explicit_numid0() -> None:
    r"""
    "removes the inherited list on an explicit numId=0"
    """
    d = import_doc(
        '<w:p><w:pPr><w:pStyle w:val="ListStyle"/><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr>'
        '<w:r><w:t>not a list item</w:t></w:r></w:p>'
    )
    p = para(d.blocks[0])
    assert p.style.list is None
    assert p.style.list_cleared is True


# ---------------------------------------------------------------------------


def test_reemits_wnumid0_for_a_delisted_paragraph_under_a_list_style() -> None:
    r"""
    "re-emits w:numId=0 for a de-listed paragraph under a list style"
    """
    d = import_doc(
        '<w:p><w:pPr><w:pStyle w:val="ListStyle"/><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr>'
        '<w:r><w:t>x</w:t></w:r></w:p>'
    )
    assert '<w:numId w:val="0"/>' in exported_xml(d)


def test_survives_import_export_import_the_opt_out_is_not_lost() -> None:
    r"""
    "survives import → export → import (the opt-out is not lost)"
    """
    a = import_doc(
        '<w:p><w:pPr><w:pStyle w:val="ListStyle"/><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr>'
        '<w:r><w:t>x</w:t></w:r></w:p>'
    )
    b = run_import(write_docx(a).bytes).doc
    p = para(b.blocks[0])
    assert p.style.list is None  # did NOT re-inherit the style's list
    assert p.style.list_cleared is True
