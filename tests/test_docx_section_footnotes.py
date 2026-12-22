# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX section footnotes."""

from __future__ import annotations

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
    simple_docx,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import ImportResult
from solidwriting.model.document import Block, ColumnsSpec, Paragraph


def para(b: Block) -> Paragraph:
    assert b.kind == "paragraph"
    assert isinstance(b, Paragraph)
    return b


def import_body(body: str) -> ImportResult:
    return run_import(simple_docx(body))


# ---------------------------------------------------------------------------


def test_maps_keep_lines_to_keep_lines_together() -> None:
    r"""
    "maps w:keepLines to keepLinesTogether"
    """
    r = import_body("<w:p><w:pPr><w:keepLines/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>")
    assert para(r.doc.blocks[0]).style.keep_lines_together is True


def test_leaves_it_unset_when_absent() -> None:
    r"""
    "leaves it unset when absent"
    """
    r = import_body("<w:p><w:r><w:t>x</w:t></w:r></w:p>")
    assert para(r.doc.blocks[0]).style.keep_lines_together is None


# ---------------------------------------------------------------------------


def with_sect(sect: str) -> ImportResult:
    return import_body(
        f"<w:p><w:r><w:t>x</w:t></w:r></w:p><w:sectPr>{sect}"
        '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
    )


def test_maps_multicolumn_wcols_to_sectionprops_columns_with_a_px_gap() -> None:
    r"""
    "maps multi-column w:cols to SectionProps.columns with a px gap"
    """
    r = with_sect('<w:cols w:num="2" w:space="720"/>')
    assert r.doc.section.columns == ColumnsSpec(count=2, gap_px=48.0)


def test_ignores_singlecolumn_wcols() -> None:
    r"""
    "ignores single-column w:cols"
    """
    r = with_sect('<w:cols w:num="1"/>')
    assert r.doc.section.columns is None


def test_defaults_the_column_gap_to_0_5in_when_wspace_is_absent() -> None:
    r"""
    "defaults the column gap to 0.5in when w:space is absent"
    """
    r = with_sect('<w:cols w:num="3"/>')
    assert r.doc.section.columns == ColumnsSpec(count=3, gap_px=48.0)


def test_maps_wpgnumtype_wstart_to_pagenumberstart() -> None:
    r"""
    "maps w:pgNumType/@w:start to pageNumberStart"
    """
    r = with_sect('<w:pgNumType w:start="5"/>')
    assert r.doc.section.page_number_start == 5


# ---------------------------------------------------------------------------


def docx_with_footnotes(body: str, notes: str) -> bytes:
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rF", type=REL_TYPES.footnotes, target="footnotes.xml")]
            ),
            "word/footnotes.xml": f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:footnotes xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:footnote w:type="separator" w:id="-1"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>
  {notes}
</w:footnotes>""",
        }
    )


def ref(id_: str) -> str:
    return (
        '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr>'
        f'<w:footnoteReference w:id="{id_}"/></w:r>'
    )


def note(id_: str, text: str) -> str:
    return (
        f'<w:footnote w:id="{id_}"><w:p><w:r><w:footnoteRef/></w:r>'
        f'<w:r><w:t xml:space="preserve"> {text}</w:t></w:r></w:p></w:footnote>'
    )


def test_maps_a_footnote_reference_and_its_body() -> None:
    r"""
    "maps a footnote reference and its body"
    """
    r = run_import(
        docx_with_footnotes(
            f'<w:p><w:r><w:t>see</w:t></w:r>{ref("2")}</w:p>', note("2", "the note text")
        )
    )
    marker_run = next((x for x in para(r.doc.blocks[0]).runs if x.style.footnote_ref), None)
    assert marker_run is not None
    assert marker_run.text == "1"  # first reference → number 1
    assert marker_run.style.vertical_align == "super"
    assert marker_run.style.footnote_ref == "fn2"
    # Body stored under the same key; the w:footnoteRef placeholder is dropped.
    assert r.doc.footnotes is not None and "fn2" in r.doc.footnotes
    joined = "".join("".join(x.text for x in p.runs) for p in r.doc.footnotes["fn2"])
    assert "the note text" in joined


def test_numbers_multiple_footnotes_sequentially_in_document_order() -> None:
    r"""
    "numbers multiple footnotes sequentially in document order"
    """
    r = run_import(
        docx_with_footnotes(
            f'<w:p><w:r><w:t>a</w:t></w:r>{ref("2")}<w:r><w:t>b</w:t></w:r>{ref("3")}</w:p>',
            note("2", "first") + note("3", "second"),
        )
    )
    markers = [x for x in para(r.doc.blocks[0]).runs if x.style.footnote_ref]
    assert [m.text for m in markers] == ["1", "2"]
    assert [m.style.footnote_ref for m in markers] == ["fn2", "fn3"]
    assert r.doc.footnotes is not None
    assert list(r.doc.footnotes) == ["fn2", "fn3"]


def test_ignores_separator_continuation_pseudo_notes() -> None:
    r"""
    "ignores separator/continuation pseudo-notes"
    """
    r = run_import(
        docx_with_footnotes(f'<w:p><w:r><w:t>x</w:t></w:r>{ref("2")}</w:p>', note("2", "real"))
    )
    # Only the real note is in the registry (separator id -1 excluded).
    assert r.doc.footnotes is not None
    assert list(r.doc.footnotes) == ["fn2"]
