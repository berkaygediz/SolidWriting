# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Custom document properties remain attached to the DOCX package."""

from io import BytesIO
from zipfile import ZipFile

import pytest
from docx_fixture import CONTENT_TYPES_XML, document_xml, make_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

CUSTOM = (
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/'
    'custom-properties" xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/'
    'docPropsVTypes"><property fmtid="{D5CDD505-2E9C-101B-9397-08002B2CF9AE}"'
    ' pid="2" name="Sample"><vt:lpwstr>Value &amp; text</vt:lpwstr></property></Properties>'
)


def _package(custom: str) -> bytes:
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml("<w:p/>"),
            "docProps/custom.xml": custom,
        }
    )


def test_docx_custom_property_part_roundtrips() -> None:
    imported = run_import(_package(CUSTOM))
    assert imported.doc.properties is not None
    assert imported.doc.properties.custom_xml == CUSTOM
    exported = write_docx(imported.doc).bytes
    with ZipFile(BytesIO(exported)) as package:
        assert package.read("docProps/custom.xml").decode("utf-8") == CUSTOM
        assert b"custom-properties" in package.read("_rels/.rels")
        assert b"custom-properties+xml" in package.read("[Content_Types].xml")
    again = run_import(exported)
    assert again.doc.properties is not None
    assert again.doc.properties.custom_xml == CUSTOM


@pytest.mark.parametrize(
    "custom",
    [
        "<broken>",
        "<Properties/>",
        '<!DOCTYPE Properties [<!ENTITY x "x">]><Properties/>',
        CUSTOM.replace('pid="2"', 'xmlns:r="http://schemas.openxmlformats.org/'
                       'officeDocument/2006/relationships" r:id="rId1" pid="2"'),
    ],
)
def test_docx_custom_property_part_rejects_unsafe_or_invalid_xml(custom: str) -> None:
    imported = run_import(_package(custom))
    assert imported.doc.properties is None or imported.doc.properties.custom_xml is None
    assert any(w.code == "custom-properties-dropped" for w in imported.warnings)
    with ZipFile(BytesIO(write_docx(imported.doc).bytes)) as package:
        assert "docProps/custom.xml" not in package.namelist()
