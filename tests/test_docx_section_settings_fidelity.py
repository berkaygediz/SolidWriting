# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic DOCX tests for section-wide page and band settings."""

from __future__ import annotations

from io import BytesIO
from zipfile import ZipFile

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    header_part_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import parse_settings, run_import
from solidwriting.formats.docx.write_docx import write_docx


@pytest.mark.parametrize(
    ("attribute", "enabled"),
    [("", True), (' w:val="1"', True), (' w:val="true"', True),
     (' w:val="0"', False), (' w:val="false"', False)],
)
def test_docx_settings_explicit_false_page_flags(attribute: str, enabled: bool) -> None:
    settings = (
        '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:evenAndOddHeaders{attribute}/><w:mirrorMargins{attribute}/></w:settings>"
    )
    body = (
        "<w:p/><w:sectPr>"
        '<w:headerReference w:type="default" r:id="rH"/>'
        '<w:headerReference w:type="even" r:id="rE"/>'
        "</w:sectPr>"
    )
    docx = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(body),
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec(id="rH", type=REL_TYPES.header, target="header1.xml"),
            RelSpec(id="rE", type=REL_TYPES.header, target="header2.xml"),
        ]),
        "word/settings.xml": settings,
        "word/header1.xml": header_part_xml("<w:p><w:r><w:t>odd</w:t></w:r></w:p>"),
        "word/header2.xml": header_part_xml("<w:p><w:r><w:t>even</w:t></w:r></w:p>"),
    })
    doc = run_import(docx).doc
    assert bool(doc.mirror_margins) is enabled
    assert doc.section.header is not None
    assert (doc.section.header_even is not None) is enabled

    exported = write_docx(doc).bytes
    with ZipFile(BytesIO(exported)) as archive:
        xml = archive.read("word/settings.xml").decode("utf-8")
    assert ("<w:evenAndOddHeaders/>" in xml) is enabled
    assert "evenAndOddHeadersAndFooters" not in xml
    reimported = run_import(exported).doc
    assert bool(reimported.mirror_margins) is enabled
    assert (reimported.section.header_even is not None) is enabled


@pytest.mark.parametrize(
    ("elements", "enabled"),
    [
        ("", False),
        ("<w:evenAndOddHeadersAndFooters/>", True),
        ('<w:evenAndOddHeadersAndFooters w:val="0"/>', False),
        ('<w:evenAndOddHeaders w:val="0"/><w:evenAndOddHeadersAndFooters/>', False),
    ],
)
def test_docx_even_header_setting_legacy_compatibility(elements: str, enabled: bool) -> None:
    xml = (
        '<w:settings xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"{elements}</w:settings>"
    )
    assert parse_settings(xml).even_and_odd is enabled
