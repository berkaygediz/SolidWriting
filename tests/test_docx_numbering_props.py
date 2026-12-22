# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip for w:isLgl, w:lvlJc and w:lvlRestart."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

NUMBERING = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:abstractNum w:abstractNumId="0">
    <w:lvl w:ilvl="0">
      <w:start w:val="3"/>
      <w:numFmt w:val="decimal"/>
      <w:lvlRestart w:val="0"/>
      <w:isLgl/>
      <w:lvlText w:val="%1."/>
      <w:lvlJc w:val="end"/>
      <w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr>
    </w:lvl>
  </w:abstractNum>
  <w:num w:numId="10"><w:abstractNumId w:val="0"/></w:num>
</w:numbering>"""


def numbering_docx() -> bytes:
    body = (
        '<w:p><w:pPr><w:numPr>'
        '<w:ilvl w:val="0"/><w:numId w:val="10"/>'
        '</w:numPr></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
    )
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


def test_import_maps_restart_is_legal_and_jc() -> None:
    r = run_import(numbering_docx())
    defn = r.doc.lists["10"]
    level = defn.levels[0]
    assert level.restart_after_level == 0
    assert level.legal_view is True
    assert level.jc == "end"


def test_roundtrip_keeps_legal_view_and_jc() -> None:
    r = run_import(numbering_docx())
    out = write_docx(r.doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        xml = zf.read("word/numbering.xml").decode("utf-8")
    assert '<w:lvlRestart w:val="0"/>' in xml
    assert "<w:isLgl/>" in xml
    assert '<w:lvlJc w:val="end"/>' in xml
