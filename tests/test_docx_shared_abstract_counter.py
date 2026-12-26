# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML numbering instances sharing an abstract definition."""

from __future__ import annotations

import pytest
from docx_fixture import CONTENT_TYPES_XML, REL_TYPES, RelSpec, document_xml, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.layout.engine import create_layout_engine


def _package(ids: tuple[int, ...], override: int | None, separate: bool = False) -> bytes:
    body = "".join(
        f'<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="{n}"/>'
        f'</w:numPr></w:pPr><w:r><w:t>Heading{i}</w:t></w:r></w:p>'
        for i, n in enumerate(ids)
    )
    abstract = (
        '<w:abstractNum w:abstractNumId="{id}"><w:lvl w:ilvl="0">'
        '<w:start w:val="1"/><w:numFmt w:val="upperLetter"/>'
        '<w:lvlText w:val="Appendix %1"/></w:lvl></w:abstractNum>'
    )
    extra = (
        f'<w:lvlOverride w:ilvl="0"><w:startOverride w:val="{override}"/></w:lvlOverride>'
        if override is not None else ""
    )
    numbering = (
        '<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        + abstract.format(id=9)
        + (abstract.format(id=10) if separate else "")
        + '<w:num w:numId="12"><w:abstractNumId w:val="9"/></w:num>'
        + f'<w:num w:numId="805"><w:abstractNumId w:val="{10 if separate else 9}"/>'
        + extra
        + "</w:num></w:numbering>"
    )
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rN", type=REL_TYPES.numbering, target="numbering.xml")]
            ),
            "word/numbering.xml": numbering,
        }
    )


def _markers(data: bytes) -> list[str]:
    doc = run_import(data).doc
    tree = create_layout_engine().layout(doc)
    return [
        block.marker.text
        for page in tree.pages
        for block in page.blocks
        if block.marker is not None
    ]


@pytest.mark.parametrize(
    ("override", "separate", "expected"),
    [
        (None, False, ["Appendix A", "Appendix B", "Appendix C", "Appendix D"]),
        (1, False, ["Appendix A", "Appendix A", "Appendix B", "Appendix C"]),
        (5, False, ["Appendix A", "Appendix E", "Appendix F", "Appendix G"]),
        (1, True, ["Appendix A", "Appendix A", "Appendix B", "Appendix B"]),
    ],
)
def test_word_shared_abstract_counter(
    override: int | None, separate: bool, expected: list[str]
) -> None:
    data = _package((12, 805, 12, 805), override, separate)
    assert _markers(data) == expected
    exported = write_docx(run_import(data).doc).bytes
    assert _markers(exported) == expected
