# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Report custom XML data relationships that cannot survive export."""

import io
import zipfile

import pytest
from docx_fixture import CONTENT_TYPES_XML, RelSpec, document_xml, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx


@pytest.mark.parametrize(
    "relationship_type",
    [
        "http://schemas.openxmlformats.org/officeDocument/2006/relationships/customXml",
        "http://purl.oclc.org/ooxml/officeDocument/relationships/customXml",
    ],
)
def test_custom_xml_package_relationship_warning(relationship_type: str) -> None:
    data = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml("<w:p><w:r><w:t>Visible</w:t></w:r></w:p>"),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec("data", relationship_type, "../data/item.xml")]
            ),
            "data/item.xml": "<data>value</data>",
        }
    )
    result = run_import(data)
    assert any(w.code == "custom-xml-part-dropped" for w in result.warnings)
    with zipfile.ZipFile(io.BytesIO(write_docx(result.doc).bytes)) as output:
        assert "data/item.xml" not in output.namelist()


def test_custom_xml_package_unrelated_relationship_no_warning() -> None:
    data = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml("<w:p/>"),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec("other", "https://example.test/customXml", "../customXml/item.xml")]
            ),
            "customXml/item.xml": "<data/>",
        }
    )
    result = run_import(data)
    assert not any(w.code == "custom-xml-part-dropped" for w in result.warnings)
