# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX lists and hyperlinks."""

from __future__ import annotations

from docx_fixture import CONTENT_TYPES_XML, REL_TYPES, RelSpec, document_xml, make_docx, rels_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Paragraph, ParaListRef


def para(b) -> Paragraph:
    assert b.kind == "paragraph"  # paragraph block
    assert isinstance(b, Paragraph)
    return b


def codes(r) -> list[str]:
    return [w.code for w in r.warnings]


NUMBERING = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
  <w:abstractNum w:abstractNumId="0">
    <w:lvl w:ilvl="0"><w:start w:val="1"/><w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/>
      <w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
    <w:lvl w:ilvl="1"><w:start w:val="1"/><w:numFmt w:val="lowerLetter"/><w:lvlText w:val="%2)"/>
      <w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
  </w:abstractNum>
  <w:abstractNum w:abstractNumId="1">
    <w:lvl w:ilvl="0"><w:numFmt w:val="bullet"/><w:lvlText w:val="&#xF0B7;"/>
      <w:rPr><w:rFonts w:ascii="Symbol"/></w:rPr>
      <w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl>
  </w:abstractNum>
  <w:num w:numId="10"><w:abstractNumId w:val="0"/></w:num>
  <w:num w:numId="11"><w:abstractNumId w:val="1"/></w:num>
  <w:num w:numId="12"><w:abstractNumId w:val="0"/>
    <w:lvlOverride w:ilvl="0"><w:startOverride w:val="5"/></w:lvlOverride></w:num>
</w:numbering>"""


def docx_with_numbering(body: str) -> bytes:
    """
    document.xml + numbering.xml wired through rels."""
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rN", type=REL_TYPES.numbering, target="numbering.xml")]
            ),
            "word/numbering.xml": NUMBERING,
        }
    )


def list_item(num_id: str, ilvl: int, text: str) -> str:
    return (
        f'<w:p><w:pPr><w:numPr><w:ilvl w:val="{ilvl}"/><w:numId w:val="{num_id}"/></w:numPr>'
        f'<w:ind w:left="720" w:hanging="360"/></w:pPr><w:r><w:t>{text}</w:t></w:r></w:p>'
    )


# ---------------------------------------------------------------------------


def test_sets_list_membership_and_a_decimal_definition() -> None:
    r"""
    "sets list membership and a decimal definition"
    """
    r = run_import(docx_with_numbering(list_item("10", 0, "first")))
    p = para(r.doc.blocks[0])
    assert p.style.list == ParaListRef(list_id="10", level=0)
    def_ = (r.doc.lists or {}).get("10")
    assert def_ is not None
    lvl0 = def_.levels[0]
    assert lvl0.format == "decimal"  # decimal level format
    assert lvl0.text == "%1."
    assert lvl0.start == 1


def test_keeps_every_defined_list_definition_authored_lists_survive_before_use() -> None:
    r"""
    "keeps every defined list definition (authored lists survive before use)"
    """
    r = run_import(docx_with_numbering(list_item("10", 0, "x")))
    # 10 is referenced; 11 and 12 are defined-but-unused - all are retained now.
    assert set(r.doc.lists or {}) == {"10", "11", "12"}


def test_avoids_doublecounting_list_indent_engine_adds_level_indent() -> None:
    r"""
    "avoids double-counting list indent (engine adds level indent)"
    """
    # Paragraph resolves to 720tw (48px); level also carries 720tw. Engine adds
    # them, so the paragraph's own indent must drop to 0.
    r = run_import(docx_with_numbering(list_item("10", 0, "x")))
    p = para(r.doc.blocks[0])
    assert p.style.indent_left_px == 0
    assert p.style.indent_first_line_px == 0
    assert r.doc.lists["10"].levels[0].indent_left_px == 48
    assert r.doc.lists["10"].levels[0].hanging_px == 24


def test_maps_nested_levels_with_their_own_formats() -> None:
    r"""
    "maps nested levels with their own formats"
    """
    r = run_import(docx_with_numbering(list_item("10", 1, "nested")))
    assert para(r.doc.blocks[0]).style.list == ParaListRef(list_id="10", level=1)
    lvl1 = r.doc.lists["10"].levels[1]
    assert lvl1.format == "lowerLetter"  # lowerLetter level format
    assert lvl1.text == "%2)"


def test_maps_bullet_lists_with_the_symbol_glyph_normalized_to_unicode() -> None:
    r"""
    "maps bullet lists with the Symbol glyph normalized to Unicode"
    """
    r = run_import(docx_with_numbering(list_item("11", 0, "bullet")))
    def_ = r.doc.lists["11"]
    assert def_.levels[0].format == "bullet"
    assert def_.levels[0].bullet_char == "•"  # U+F0B7 → U+2022


def test_applies_startoverride_from_wnum_wlvloverride() -> None:
    r"""
    "applies startOverride from w:num/w:lvlOverride"
    """
    r = run_import(docx_with_numbering(list_item("12", 0, "x")))
    assert r.doc.lists["12"].levels[0].start == 5


def test_wnumid_0_removes_inherited_numbering() -> None:
    r"""
    "w:numId 0 removes inherited numbering"
    """
    body = (
        '<w:p><w:pPr><w:numPr><w:numId w:val="0"/></w:numPr></w:pPr>'
        "<w:r><w:t>x</w:t></w:r></w:p>"
    )
    r = run_import(docx_with_numbering(body))
    assert para(r.doc.blocks[0]).style.list is None


def test_numbers_a_list_item_only_once_when_it_contains_soft_breaks() -> None:
    r"""
    "numbers a list item only once when it contains soft breaks"
    """
    # OOXML: a Shift+Enter inside a list item is the SAME item - one number, the
    # wrapped line carries no marker. The inline break stays within its one
    # numbered paragraph.
    body = (
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="10"/></w:numPr></w:pPr>'
        "<w:r><w:t>line one</w:t><w:br/><w:t>line two</w:t></w:r></w:p>"
        + list_item("10", 0, "next item")
    )
    r = run_import(docx_with_numbering(body))
    ps = [para(b) for b in r.doc.blocks]
    assert ps[0].style.list == ParaListRef(list_id="10", level=0)  # numbered
    assert "".join(run.text for run in ps[0].runs) == "line one\u2028line two"
    assert ps[1].style.list == ParaListRef(list_id="10", level=0)  # next item numbered


def test_keeps_a_trailing_soft_break_inside_the_numbered_paragraph() -> None:
    r"""
    "keeps the trailing soft break inside the numbered paragraph"
    """
    body = (
        '<w:p><w:pPr><w:numPr><w:ilvl w:val="0"/><w:numId w:val="10"/></w:numPr></w:pPr>'
        "<w:r><w:t>item</w:t><w:br/></w:r></w:p>"
    )
    r = run_import(docx_with_numbering(body))
    ps = [para(b) for b in r.doc.blocks]
    assert len(ps) == 1
    assert ps[0].style.list == ParaListRef(list_id="10", level=0)
    assert "".join(x.text for x in ps[0].runs) == "item\u2028"


def test_warns_when_a_list_reference_has_no_definition() -> None:
    r"""
    "warns when a list reference has no definition"
    """
    r = run_import(docx_with_numbering(list_item("99", 0, "x")))
    assert para(r.doc.blocks[0]).style.list is None
    assert "list-missing" in codes(r)


# ---------------------------------------------------------------------------


def docx_with_link(target: str, external: bool = True) -> bytes:
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                '<w:p><w:hyperlink r:id="rL"><w:r><w:rPr><w:rStyle w:val="Hyperlink"/>'
                "</w:rPr><w:t>site</w:t></w:r></w:hyperlink></w:p>"
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rL", type=REL_TYPES.hyperlink, target=target, external=external)]
            ),
        }
    )


def test_resolves_an_external_hyperlink_rid_to_its_url() -> None:
    r"""
    "resolves an external hyperlink r:id to its URL"
    """
    r = run_import(docx_with_link("https://example.com/page"))
    assert para(r.doc.blocks[0]).runs[0].style.link == "https://example.com/page"
    assert "links-unresolved" not in codes(r)  # no links-unresolved code
