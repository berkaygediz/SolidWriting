# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip tests for the titlePg / evenAndOddHeaders document flags.

A source DOCX can declare ``<w:titlePg/>`` (separate first page) or the
settings.xml ``<w:evenAndOddHeaders/>`` flag without shipping any first-page or
even-page band parts. Those flags would be re-derived from band presence on
export and were silently dropped; this pins that they now survive.
"""

from __future__ import annotations

import io
import zipfile

from docx_fixture import CONTENT_TYPES_XML, REL_TYPES, RelSpec, document_xml, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

SECT_WITHOUT_BANDS = (
    '<w:sectPr><w:titlePg/><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
)


def docx_without_bands(settings: str | None = None) -> bytes:
    parts = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(
            f"<w:p><w:r><w:t>body</w:t></w:r></w:p>{SECT_WITHOUT_BANDS}"
        ),
    }
    if settings is not None:
        parts["word/settings.xml"] = settings
        parts["word/_rels/document.xml.rels"] = rels_xml(
            [RelSpec(id="rS", type=REL_TYPES.settings, target="settings.xml")]
        )
    return make_docx(parts)


SETTINGS_WITH_EVEN_ODD = (
    '<?xml version="1.0"?><w:settings '
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    "<w:evenAndOddHeaders/></w:settings>"
)


def test_title_pg_survives_an_export_when_no_first_band_exists() -> None:
    doc = run_import(docx_without_bands()).doc
    assert doc.section.title_pg is True
    out = write_docx(doc)
    body = zipfile.ZipFile(io.BytesIO(out.bytes)).read("word/document.xml").decode("utf-8")
    assert "<w:titlePg/>" in body


def test_even_and_odd_headers_survive_an_export_with_no_even_band() -> None:
    doc = run_import(docx_without_bands(SETTINGS_WITH_EVEN_ODD)).doc
    assert doc.even_and_odd_headers is True
    out = write_docx(doc)
    settings = zipfile.ZipFile(io.BytesIO(out.bytes)).read("word/settings.xml").decode(
        "utf-8"
    )
    assert "<w:evenAndOddHeaders/>" in settings
