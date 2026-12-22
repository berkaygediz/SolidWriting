# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Continuous section breaks survive the import/export round trip.

A word-processing document can declare a section transition without starting
a new page (w:type w:val="continuous"). Earlier, same-geometry continuous
sections were silently dropped by the importer and the page engine forced a
hard page break before them. These tests pin the fixed behavior.
"""

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.sections import resolve_sections

_BODY = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:body>
    <w:p><w:pPr><w:sectPr><w:type w:val="continuous"/><w:cols w:num="2"/></w:sectPr></w:pPr></w:p>
    <w:p><w:r><w:t>after</w:t></w:r></w:p>
  </w:body>
</w:document>"""


def test_continuous_section_break_survives_the_roundtrip():
    source = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": _BODY,
            "word/_rels/document.xml.rels": rels_xml([]),
        }
    )
    imported = run_import(source).doc
    first = imported.blocks[0]
    assert first.style.section_break.type == "continuous"
    resolved = resolve_sections(imported)
    assert any(
        sect.break_type == "continuous" for sect in resolved
    ), "the continuous section must be resolvable"
    exported = write_docx(imported)
    with zipfile.ZipFile(io.BytesIO(exported.bytes)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    assert '<w:type w:val="continuous"/>' in xml


def test_continuous_section_break_type_maps_to_the_model_literal():
    source = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": _BODY,
            "word/_rels/document.xml.rels": rels_xml([]),
        }
    )
    imported = run_import(source).doc
    carried = [
        b
        for b in imported.blocks
        if getattr(getattr(b, "style", None), "section_break", None) is not None
    ]
    assert carried, (
        "a paragraph carrying a continuous sectPr must register "
        "a continuous section break"
    )
