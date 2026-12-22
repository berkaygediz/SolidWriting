# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip for ``w:styleLink`` / ``w:numStyleLink`` on ``w:abstractNum``.

The abstract numbering definition may reference the paragraph style it belongs
to (ECMA-376 CT_AbstractNum: styleLink, then numStyleLink, then the levels).
Both are kept verbatim as raw style ids so an open/save cycle never drops
them - round-trip-only, no semantics attached.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, REL_TYPES, RelSpec, document_xml, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

NUMBERING = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:abstractNum w:abstractNumId="0">
    <w:multiLevelType w:val="singleLevel"/>
    <w:styleLink w:val="ListPara"/>
    <w:numStyleLink w:val="ListPara"/>
    <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/>
      <w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
  </w:abstractNum>
  <w:abstractNum w:abstractNumId="1">
    <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="bullet"/><w:lvlText w:val="&#xF0B7;"/>
      <w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
  </w:abstractNum>
  <w:num w:numId="10"><w:abstractNumId w:val="0"/></w:num>
  <w:num w:numId="11"><w:abstractNumId w:val="1"/></w:num>
</w:numbering>"""

BODY = (
    '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="10"/></w:numPr>'
    '<w:ind w:left="720" w:hanging="360"/></w:pPr>'
    "<w:r><w:t>x</w:t></w:r></w:p>"
)


def docx_with_numbering(body: str) -> bytes:
    """
    document.xml + numbering.xml wired through rels."""
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rN", type=REL_TYPES.numbering, target="numbering.xml")]
            ),
            "word/numbering.xml": NUMBERING,
        }
    )


def _numbering_xml_of(data: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return zf.read("word/numbering.xml").decode("utf-8")


def test_style_links_are_captured_on_the_model() -> None:
    """The abstract numbering definition's style links survive the import."""
    result = run_import(docx_with_numbering(BODY))
    defn = (result.doc.lists or {}).get("10")
    assert defn is not None
    assert defn.style_link == "ListPara"
    assert defn.num_style_link == "ListPara"
    plain = (result.doc.lists or {}).get("11")
    assert plain is not None
    assert plain.style_link is None
    assert plain.num_style_link is None


def test_style_links_re_emit_in_ct_abstractnum_order() -> None:
    """Export re-emits styleLink and numStyleLink before the levels."""
    result = run_import(docx_with_numbering(BODY))
    xml = _numbering_xml_of(write_docx(result.doc).bytes)
    assert '<w:styleLink w:val="ListPara"/>' in xml
    assert '<w:numStyleLink w:val="ListPara"/>' in xml
    # CT_AbstractNum order: styleLink, numStyleLink, then w:lvl.
    head = xml.index("<w:abstractNum")
    assert xml.index("<w:styleLink", head) < xml.index("<w:numStyleLink", head)
    assert xml.index("<w:numStyleLink", head) < xml.index("<w:lvl ", head)


def test_numbering_without_links_emits_nothing() -> None:
    """An abstract num without links writes no styleLink/numStyleLink elements."""
    result = run_import(docx_with_numbering(BODY))
    xml = _numbering_xml_of(write_docx(result.doc).bytes)
    assert xml.count("<w:styleLink") == 1
    assert xml.count("<w:numStyleLink") == 1
