# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for endnote import."""

from __future__ import annotations

from docx_fixture import CONTENT_TYPES_XML, REL_TYPES, RelSpec, document_xml, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Block, Paragraph


def para(b: Block) -> Paragraph:
    assert b.kind == "paragraph"
    assert isinstance(b, Paragraph)
    return b


def docx_with_endnotes(body: str, notes: str) -> bytes:
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rE", type=REL_TYPES.endnotes, target="endnotes.xml")]
            ),
            "word/endnotes.xml": f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:endnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:endnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:endnote>
  {notes}
</w:endnotes>""",
        }
    )


def ref(id_: str) -> str:
    return (
        '<w:r><w:rPr><w:rStyle w:val="EndnoteReference"/></w:rPr>'
        f'<w:endnoteReference w:id="{id_}"/></w:r>'
    )


def note(id_: str, text: str) -> str:
    return (
        f'<w:endnote w:id="{id_}"><w:p><w:r><w:endnoteRef/></w:r>'
        f'<w:r><w:t xml:space="preserve"> {text}</w:t></w:r></w:p></w:endnote>'
    )


# ---------------------------------------------------------------------------


def test_maps_an_endnote_reference_and_its_body() -> None:
    r"""
    "maps an endnote reference and its body"
    """
    r = run_import(
        docx_with_endnotes(
            f'<w:p><w:r><w:t>see</w:t></w:r>{ref("2")}</w:p>', note("2", "the note text")
        )
    )
    marker_run = next((x for x in para(r.doc.blocks[0]).runs if x.style.endnote_ref), None)
    assert marker_run is not None
    assert marker_run.text == "1"  # first reference → number 1
    assert marker_run.style.vertical_align == "super"
    assert marker_run.style.endnote_ref == "en2"
    # Body stored under the same key; the w:endnoteRef placeholder is dropped.
    assert r.doc.endnotes is not None and "en2" in r.doc.endnotes
    joined = "".join("".join(x.text for x in p.runs) for p in r.doc.endnotes["en2"])
    assert "the note text" in joined


def test_numbers_multiple_endnotes_sequentially_in_document_order() -> None:
    r"""
    "numbers multiple endnotes sequentially in document order"
    """
    r = run_import(
        docx_with_endnotes(
            f'<w:p><w:r><w:t>a</w:t></w:r>{ref("2")}<w:r><w:t>b</w:t></w:r>{ref("3")}</w:p>',
            note("2", "first") + note("3", "second"),
        )
    )
    markers = [x for x in para(r.doc.blocks[0]).runs if x.style.endnote_ref]
    assert [m.text for m in markers] == ["1", "2"]
    assert [m.style.endnote_ref for m in markers] == ["en2", "en3"]
    assert r.doc.endnotes is not None
    assert list(r.doc.endnotes) == ["en2", "en3"]


def test_ignores_separator_continuation_pseudo_notes() -> None:
    r"""
    "ignores separator/continuation pseudo-notes"
    """
    r = run_import(
        docx_with_endnotes(f'<w:p><w:r><w:t>x</w:t></w:r>{ref("2")}</w:p>', note("2", "real"))
    )
    # Only the real note is in the registry (separator id -1 excluded).
    assert r.doc.endnotes is not None
    assert list(r.doc.endnotes) == ["en2"]
