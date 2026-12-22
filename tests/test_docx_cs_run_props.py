# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip for complex-script twins: w:szCs, w:bCs, w:iCs."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Paragraph


def paras(r) -> list[Paragraph]:
    return [b for b in r.doc.blocks if b.kind == "paragraph"]


def test_cs_size_distinct_round_trips_through_export() -> None:
    body = (
        "<w:p><w:r><w:rPr>"
        '<w:sz w:val="20"/><w:szCs w:val="28"/>'
        "</w:rPr><w:t>x</w:t></w:r></w:p>"
    )
    r = run_import(styled_docx(body, styles_xml=styles_part_xml("")))
    out = write_docx(r.doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert '<w:szCs w:val="28"/>' in xml


def test_cs_size_equal_to_sz_is_not_stored_as_a_twin() -> None:
    body = (
        '<w:p><w:r><w:rPr><w:sz w:val="20"/><w:szCs w:val="20"/></w:rPr>'
        '<w:t>x</w:t></w:r></w:p>'
    )
    r = run_import(styled_docx(body, styles_xml=styles_part_xml("")))
    run = paras(r)[0].runs[0]
    assert run.style.font_size_cs_px is None


def test_cs_bold_italic_round_trip() -> None:
    body = (
        "<w:p><w:r><w:rPr>"
        "<w:b/><w:bCs w:val=\"0\"/><w:i/><w:iCs w:val=\"1\"/>"
        "</w:rPr><w:t>x</w:t></w:r></w:p>"
    )
    r = run_import(styled_docx(body, styles_xml=styles_part_xml("")))
    run = paras(r)[0].runs[0]
    assert run.style.bold_cs is False
    assert run.style.italic_cs is True
    out = write_docx(r.doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert '<w:bCs w:val="0"/>' in xml
    assert '<w:iCs w:val="1"/>' in xml


def test_character_style_patch_carries_cs_twins() -> None:
    styles = (
        '<w:style w:type="character" w:styleId="StrongCS">'
        '<w:name w:val="StrongCS"/><w:rPr><w:bCs w:val="1"/><w:iCs w:val="0"/></w:rPr>'
        "</w:style>"
    )
    body = "<w:p><w:pPr><w:rStyle w:val=\"StrongCS\"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>"
    r = run_import(styled_docx(body, styles_xml=styles_part_xml(styles)))
    out = write_docx(r.doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as zf:
        xml = zf.read("word/styles.xml").decode("utf-8")
    assert '<w:bCs w:val="1"/>' in xml
    assert '<w:iCs w:val="0"/>' in xml
