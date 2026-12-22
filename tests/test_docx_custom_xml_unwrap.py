# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Keep visible content inside custom XML wrappers, with a loss warning."""

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    header_part_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Paragraph, TableBlock


def test_custom_xml_content_unwrapped_in_order_and_exported() -> None:
    body = (
        '<w:customXml w:element="outer"><w:customXmlPr/>'
        '<w:p><w:r><w:t>Before </w:t></w:r>'
        '<w:customXml w:element="inner"><w:customXmlPr/>'
        '<w:r><w:rPr><w:b/></w:rPr><w:t>inside</w:t></w:r>'
        '</w:customXml><w:r><w:t> after</w:t></w:r></w:p>'
        '<w:tbl><w:tr><w:tc><w:p><w:r><w:t>cell</w:t></w:r></w:p>'
        '</w:tc></w:tr></w:tbl></w:customXml>'
        '<w:p><w:r><w:t>Last</w:t></w:r></w:p>'
    )
    data = make_docx(
        {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
    )
    result = run_import(data)
    assert any(w.code == "custom-xml-unwrapped" for w in result.warnings)
    first, table, last = result.doc.blocks
    assert isinstance(first, Paragraph)
    assert "".join(run.text for run in first.runs) == "Before inside after"
    assert any(run.text == "inside" and run.style.bold for run in first.runs)
    assert isinstance(table, TableBlock)
    assert isinstance(last, Paragraph)
    assert "".join(run.text for run in last.runs) == "Last"
    again = run_import(write_docx(result.doc).bytes)
    assert isinstance(again.doc.blocks[0], Paragraph)
    assert "".join(run.text for run in again.doc.blocks[0].runs) == "Before inside after"
    assert isinstance(again.doc.blocks[1], TableBlock)


def test_custom_xml_hyperlink_relationship_preserved() -> None:
    body = (
        '<w:p><w:customXml w:element="link">'
        '<w:hyperlink r:id="link1"><w:r><w:t>Link</w:t></w:r></w:hyperlink>'
        "</w:customXml></w:p>"
    )
    xml = document_xml(body).replace(
        "<w:document ",
        '<w:document xmlns:r="http://schemas.openxmlformats.org/'
        'officeDocument/2006/relationships" ',
    )
    data = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": xml,
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec("link1", REL_TYPES.hyperlink, "https://example.test/", external=True)]
            ),
        }
    )
    result = run_import(data)
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.runs[0].style.link == "https://example.test/"
    again = run_import(write_docx(result.doc).bytes)
    paragraph = again.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.runs[0].style.link == "https://example.test/"


def test_custom_xml_header_uses_part_local_hyperlink() -> None:
    ns = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'
    body = document_xml(
        '<w:p/><w:sectPr><w:headerReference w:type="default" r:id="header"/></w:sectPr>'
    ).replace("<w:document ", f"<w:document {ns} ")
    header = header_part_xml(
        '<w:p><w:customXml w:element="link"><w:hyperlink r:id="shared">'
        '<w:r><w:t>Header link</w:t></w:r></w:hyperlink></w:customXml></w:p>'
    ).replace("<w:hdr ", f"<w:hdr {ns} ")
    data = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": body,
            "word/header1.xml": header,
            "word/_rels/document.xml.rels": rels_xml(
                [
                    RelSpec("header", REL_TYPES.header, "header1.xml"),
                    RelSpec("shared", REL_TYPES.hyperlink, "https://example.test/body", True),
                ]
            ),
            "word/_rels/header1.xml.rels": rels_xml(
                [RelSpec("shared", REL_TYPES.hyperlink, "https://example.test/header", True)]
            ),
        }
    )
    result = run_import(data)
    assert result.doc.section.header is not None
    paragraph = result.doc.section.header[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.runs[0].style.link == "https://example.test/header"


def test_custom_xml_table_row_and_cell_content() -> None:
    body = (
        '<w:tbl><w:customXml w:element="row"><w:tr>'
        '<w:tc><w:p><w:r><w:t>first</w:t></w:r></w:p></w:tc>'
        '<w:customXml w:element="cell"><w:tc><w:p><w:r><w:t>second</w:t>'
        '</w:r></w:p></w:tc></w:customXml></w:tr></w:customXml>'
        '<w:tr><w:tc><w:p><w:r><w:t>third</w:t></w:r></w:p></w:tc>'
        '<w:tc><w:p><w:r><w:t>fourth</w:t></w:r></w:p></w:tc></w:tr>'
        '</w:tbl>'
    )
    data = make_docx(
        {"[Content_Types].xml": CONTENT_TYPES_XML, "word/document.xml": document_xml(body)}
    )
    result = run_import(data)
    assert any(w.code == "custom-xml-unwrapped" for w in result.warnings)
    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert [len(row.cells) for row in table.rows] == [2, 2]
    texts = []
    for row in table.rows:
        for cell in row.cells:
            para = cell.blocks[0]
            assert isinstance(para, Paragraph)
            texts.append("".join(run.text for run in para.runs))
    assert texts == ["first", "second", "third", "fourth"]
    again = run_import(write_docx(result.doc).bytes)
    table = again.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert [len(row.cells) for row in table.rows] == [2, 2]
