# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Chunk boundaries must not change DOCX parsing or lose parser state."""

from __future__ import annotations

import pytest
from docx_fixture import document_xml

import solidwriting.formats.docx.document_parser as parser
from solidwriting.formats.docx._parser import entry as parser_entry
from solidwriting.formats.docx.types import ImportError as DocxImportError
from solidwriting.formats.docx.types import WarningSink


def test_bounded_docx_chunk_preserves_parser_state(monkeypatch: pytest.MonkeyPatch) -> None:
    body = (
        '<w:bookmarkStart w:id="3" w:name="across"/>'
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText> CUSTOMFIELD </w:instrText></w:r></w:p>'
        '<w:p><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        '<w:r><w:t>result</w:t></w:r></w:p>'
        '<w:bookmarkEnd w:id="3"/>'
        '<w:p><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        '<w:sdt><w:sdtPr><w:alias w:val="control"/></w:sdtPr>'
        '<w:sdtContent><w:p><w:r><w:t>inside</w:t></w:r></w:p>'
        '</w:sdtContent></w:sdt>'
    )
    xml = document_xml(body)
    monkeypatch.setattr(parser_entry, "_BODY_CHUNK_BLOCKS", 10_000)
    monkeypatch.setattr(parser_entry, "_BODY_CHUNK_CHARS", 10_000_000)
    expected_warnings = WarningSink()
    expected = parser.parse_document_xml(xml, "document.xml", expected_warnings)
    monkeypatch.setattr(parser_entry, "_BODY_CHUNK_BLOCKS", 2)
    monkeypatch.setattr(parser_entry, "_BODY_CHUNK_CHARS", 100)
    actual_warnings = WarningSink()
    actual = parser.parse_document_xml(xml, "document.xml", actual_warnings)
    assert actual == expected
    assert actual_warnings.list == expected_warnings.list


def test_docx_chunk_character_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    paragraph = '<w:p><w:r><w:t>0123456789</w:t></w:r></w:p>'
    calls: list[str] = []
    original = parser_entry.parse_xml

    def record(text: str, part: str):
        calls.append(text)
        return original(text, part)

    monkeypatch.setattr(parser_entry, "parse_xml", record)
    monkeypatch.setattr(parser_entry, "_BODY_CHUNK_BLOCKS", 100)
    monkeypatch.setattr(parser_entry, "_BODY_CHUNK_CHARS", len(paragraph) * 2)
    parser.parse_document_xml(document_xml(paragraph * 5), "document.xml", WarningSink())
    assert calls == [paragraph * 2, paragraph * 2, paragraph]


def test_docx_chunk_large_single_block(monkeypatch: pytest.MonkeyPatch) -> None:
    paragraph = '<w:p><w:r><w:t>' + 'x' * 200 + '</w:t></w:r></w:p>'
    monkeypatch.setattr(parser_entry, "_BODY_CHUNK_BLOCKS", 100)
    monkeypatch.setattr(parser_entry, "_BODY_CHUNK_CHARS", 50)
    doc = parser.parse_document_xml(document_xml(paragraph * 2), "document.xml", WarningSink())
    assert len(doc.blocks) == 2
    with pytest.raises(DocxImportError):
        parser.parse_document_xml(
            document_xml(paragraph + '<w:p><w:r>'), "document.xml", WarningSink()
        )
