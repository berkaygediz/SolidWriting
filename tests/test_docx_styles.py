# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX styles."""

from __future__ import annotations

import pytest
from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.units import round2
from solidwriting.model.document import Paragraph, RunLang

STYLES = styles_part_xml(
    """<w:style w:type="paragraph" w:default="1" w:styleId="Normal">
      <w:name w:val="Normal"/>
      <w:pPr><w:ind w:left="720"/></w:pPr>
    </w:style>
   <w:style w:type="paragraph" w:styleId="Heading1">
      <w:basedOn w:val="Normal"/>
      <w:pPr><w:keepNext/><w:spacing w:before="240" w:after="0"/></w:pPr>
      <w:rPr><w:rFonts w:asciiTheme="majorHAnsi"/><w:b/><w:sz w:val="32"/>"""
    """<w:color w:val="2F5496" w:themeColor="accent1"/></w:rPr>
    </w:style>
   <w:style w:type="paragraph" w:styleId="Heading2">
      <w:basedOn w:val="Heading1"/>
      <w:rPr><w:sz w:val="26"/></w:rPr>
    </w:style>
   <w:style w:type="character" w:styleId="Strong">
      <w:rPr><w:b/></w:rPr>
    </w:style>
   <w:style w:type="character" w:styleId="Accent">
      <w:rPr><w:color w:themeColor="accent2"/></w:rPr>
    </w:style>""",
    """<w:docDefaults>
      <w:rPrDefault><w:rPr><w:rFonts w:asciiTheme="minorHAnsi"/>"""
    """<w:sz w:val="22"/></w:rPr></w:rPrDefault>
      <w:pPrDefault><w:pPr><w:spacing w:after="160" w:line="259"/></w:pPr></w:pPrDefault>
    </w:docDefaults>""",
)


def import_styled(body: str):
    return run_import(styled_docx(body, STYLES))


def para(b) -> Paragraph:
    assert b.kind == "paragraph", b.kind  # paragraph block
    return b


# (inline arrow inside the heading-led section-break tests; lifted here once)
def find_run(doc, text: str) -> Paragraph:
    for b in doc.blocks:
        p = para(b)
        if any(rn.text == text for rn in p.runs):
            return p
    raise AssertionError(f"no paragraph whose runs contain {text!r}")


# ---------------------------------------------------------------------------


def test_applies_docdefaults_run_props_theme_font_and_size_to_plain_runs() -> None:
    r"""
    "applies docDefaults run props (theme font + size) to plain runs"
    """
    r = import_styled("<w:p><w:r><w:t>plain</w:t></w:r></w:p>")
    run = para(r.doc.blocks[0]).runs[0]
    assert run.style.font_family == "Calibri, serif"  # minorHAnsi via theme
    assert run.style.font_size_px == pytest.approx(14.67, rel=0.0, abs=0.5 * 10.0**-2)  # 11pt


def test_applies_docdefaults_paragraph_props_spacing_line_height() -> None:
    r"""
    "applies docDefaults paragraph props (spacing, line height)"
    """
    r = import_styled("<w:p><w:r><w:t>plain</w:t></w:r></w:p>")
    style = para(r.doc.blocks[0]).style
    assert style.space_after_px == pytest.approx(10.67, rel=0.0, abs=0.5 * 10.0**-2)  # 160 twips
    assert style.line_height == pytest.approx(1.08, rel=0.0, abs=0.5 * 10.0**-2)  # 259/240


# A one-row, two-column body table: paragraph spacing is the only property
# under test, so the cells stay as plain as OOXML allows.
TABLE = (
    "<w:tbl>"
    '<w:tblGrid><w:gridCol w:w="4320"/><w:gridCol w:w="4320"/></w:tblGrid>'
    "<w:tr>"
    "<w:tc><w:p><w:r><w:t>cell</w:t></w:r></w:p></w:tc>"
    "<w:tc><w:p><w:r><w:t>peer</w:t></w:r></w:p></w:tc>"
    "</w:tr>"
    "</w:tbl>"
)


def _cell_paragraph(r) -> Paragraph:
    table = r.doc.blocks[1]
    cell = table.rows[0].cells[0]
    assert cell.blocks, "cell lost its paragraph"
    block = cell.blocks[0]
    assert isinstance(block, Paragraph), block
    return block


def test_applies_w_docdefaults_spacing_to_table_cells() -> None:
    r"""
    "applies w:docDefaults paragraph spacing to table cells"
    """
    r = import_styled("<w:p><w:r><w:t>body</w:t></w:r></w:p>" + TABLE)
    body = para(r.doc.blocks[0]).style
    # The body paragraph still inherits the docDefaults 160 twips (10.67px)...
    assert body.space_after_px == pytest.approx(10.67, rel=0.0, abs=0.5 * 10.0**-2)
    # A table without a paragraph-spacing override inherits the same default.
    assert _cell_paragraph(r).style.space_after_px == pytest.approx(
        10.67, rel=0.0, abs=0.5 * 10.0**-2
    )


def test_keeps_style_chain_spacing_inside_table_cells() -> None:
    r"""
    "keeps style chain spacing inside table cells"
    """
    styles = styles_part_xml(
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:name w:val="Normal"/><w:pPr><w:spacing w:after="160"/></w:pPr>'
        "</w:style>"
    )
    r = run_import(
        styled_docx("<w:p><w:r><w:t>body</w:t></w:r></w:p>" + TABLE, styles)
    )
    # Spacing that belongs to the paragraph's own style chain DOES size the cell
    # (large-document's Normal carries 8pt after and OOXML renders it in cells).
    assert _cell_paragraph(r).style.space_after_px == pytest.approx(
        10.67, rel=0.0, abs=0.5 * 10.0**-2
    )


def test_applies_the_w_default_paragraph_style_to_paragraphs_without_pstyle() -> None:
    r"""
    "applies the w:default paragraph style to paragraphs without pStyle"
    """
    r = import_styled("<w:p><w:r><w:t>plain</w:t></w:r></w:p>")
    assert para(r.doc.blocks[0]).style.indent_left_px == 48  # Normal's 720 twips


def test_styles_empty_paragraphs_with_the_document_s_resolved_defaults_not_the_editor_s() -> None:
    r"""
    "styles EMPTY paragraphs with the document's resolved defaults, not the editor's"
    """
    # Users leave empty paragraphs as intentional spacing - their height in
    # OOXML comes from the document default font/size, which must survive.
    r = import_styled("<w:p/>")
    run = para(r.doc.blocks[0]).runs[0]
    assert run.text == ""
    assert run.style.font_family == "Calibri, serif"  # minorHAnsi via docDefaults
    assert run.style.font_size_px == pytest.approx(14.67, rel=0.0, abs=0.5 * 10.0**-2)  # 11pt


def test_respects_the_paragraph_mark_s_own_formatting_wppr_wrpr_on_empty_paragraphs() -> None:
    r"""
    "respects the paragraph mark's own formatting (w:pPr/w:rPr) on empty paragraphs"
    """
    r = import_styled('<w:p><w:pPr><w:rPr><w:sz w:val="48"/></w:rPr></w:pPr></w:p>')
    assert para(r.doc.blocks[0]).runs[0].style.font_size_px == 32  # 24pt mark


def test_styles_empty_paragraphs_through_their_paragraph_style_too() -> None:
    r"""
    "styles empty paragraphs through their paragraph style too"
    """
    r = import_styled('<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr></w:p>')
    run = para(r.doc.blocks[0]).runs[0]
    assert run.style.bold is True
    assert run.style.font_family == "Calibri Light, serif"  # majorHAnsi


# ---------------------------------------------------------------------------


def test_resolves_a_named_paragraph_style_run_and_para_props() -> None:
    r"""
    "resolves a named paragraph style (run + para props)"
    """
    r = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>title</w:t></w:r></w:p>'
    )
    p = para(r.doc.blocks[0])
    # run style
    assert p.runs[0].style.bold is True
    assert p.runs[0].style.font_family == "Calibri Light, serif"  # majorHAnsi
    assert p.runs[0].style.font_size_px == round2(32 / 1.5)  # 21.33 - 16pt
    assert p.runs[0].style.color == "#2f5496"  # concrete w:val wins over themeColor
    # paragraph style
    assert p.style.keep_with_next is True
    assert p.style.space_before_px == 16
    assert p.style.space_after_px == 0  # Heading1 overrides docDefaults' 160
    assert p.style.indent_left_px == 48  # inherited from Normal via basedOn
    assert p.style.named_style == "Heading1"


def test_inherits_through_basedon_chains_with_child_overrides() -> None:
    r"""
    "inherits through basedOn chains with child overrides"
    """
    r = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Heading2"/></w:pPr><w:r><w:t>sub</w:t></w:r></w:p>'
    )
    run = para(r.doc.blocks[0]).runs[0]
    assert run.style.bold is True  # from Heading1
    assert run.style.font_size_px == pytest.approx(17.33, rel=0.0, abs=0.5 * 10.0**-2)  # 13pt


def test_applies_character_styles_via_wrstyle() -> None:
    r"""
    "applies character styles via w:rStyle"
    """
    r = import_styled(
        '<w:p><w:r><w:rPr><w:rStyle w:val="Strong"/></w:rPr><w:t>strong</w:t></w:r></w:p>'
    )
    assert para(r.doc.blocks[0]).runs[0].style.bold is True


def test_resolves_theme_only_colors_wthemecolor_without_wval() -> None:
    r"""
    "resolves theme-only colors (w:themeColor without w:val)"
    """
    r = import_styled(
        '<w:p><w:r><w:rPr><w:rStyle w:val="Accent"/></w:rPr><w:t>orange</w:t></w:r></w:p>'
    )
    assert para(r.doc.blocks[0]).runs[0].style.color == "#ed7d31"  # accent2


# ---------------------------------------------------------------------------


def test_lightens_a_theme_color_by_wthemetint_instead_of_flattening_to_the_base_hue() -> None:
    r"""
    "lightens a theme color by w:themeTint instead of flattening to the base hue"
    """
    r = import_styled(
        '<w:p><w:r><w:rPr><w:color w:themeColor="accent1" w:themeTint="99"/></w:rPr>'
        "<w:t>tint</w:t></w:r></w:p>"
    )
    assert para(r.doc.blocks[0]).runs[0].style.color == "#8faadc"


def test_darkens_a_theme_color_by_wthemeshade() -> None:
    r"""
    "darkens a theme color by w:themeShade"
    """
    r = import_styled(
        '<w:p><w:r><w:rPr><w:color w:themeColor="accent1" w:themeShade="80"/></w:rPr>'
        "<w:t>shade</w:t></w:r></w:p>"
    )
    assert para(r.doc.blocks[0]).runs[0].style.color == "#223962"


def test_keeps_the_concrete_wval_when_present_word_pre_bakes_the_tinted_hex_there() -> None:
    r"""
    "keeps the concrete w:val when present (OOXML pre-bakes the tinted hex there)"
    """
    r = import_styled(
        '<w:p><w:r><w:rPr><w:color w:val="9CC3E5" w:themeColor="accent1" w:themeTint="99"/>'
        "</w:rPr><w:t>x</w:t></w:r></w:p>"
    )
    assert para(r.doc.blocks[0]).runs[0].style.color == "#9cc3e5"


# ---------------------------------------------------------------------------


def test_paragraph_style_bold_xor_character_style_bold_cancels() -> None:
    r"""
    "paragraph-style bold XOR character-style bold cancels"
    """
    r = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:r><w:rPr><w:rStyle w:val="Strong"/></w:rPr><w:t>not bold</w:t></w:r></w:p>'
    )
    assert para(r.doc.blocks[0]).runs[0].style.bold is False


def test_direct_formatting_is_absolute_exempt_from_xor() -> None:
    r"""
    "direct formatting is absolute, exempt from XOR"
    """
    r = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        "<w:r><w:rPr><w:b/></w:rPr><w:t>still bold</w:t></w:r></w:p>"
    )
    assert para(r.doc.blocks[0]).runs[0].style.bold is True


def test_direct_off_toggle_wins_over_style_driven_bold() -> None:
    r"""
    "direct off-toggle wins over style-driven bold"
    """
    r = import_styled(
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
        '<w:r><w:rPr><w:b w:val="0"/></w:rPr><w:t>unbold</w:t></w:r></w:p>'
    )
    assert para(r.doc.blocks[0]).runs[0].style.bold is False


# ---------------------------------------------------------------------------


def test_survives_basedon_cycles() -> None:
    r"""
    "survives basedOn cycles"
    """
    cyclic = styles_part_xml(
        '<w:style w:type="paragraph" w:styleId="A"><w:basedOn w:val="B"/>'
        "<w:rPr><w:b/></w:rPr></w:style>"
        '<w:style w:type="paragraph" w:styleId="B"><w:basedOn w:val="A"/>'
        "<w:rPr><w:i/></w:rPr></w:style>"
    )
    r = run_import(
        styled_docx(
            '<w:p><w:pPr><w:pStyle w:val="A"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>', cyclic
        )
    )
    run = para(r.doc.blocks[0]).runs[0]
    assert run.style.bold is True  # A's own props still apply


def test_falls_back_to_word_s_bare_document_defaults_without_styles_xml() -> None:
    r"""
    "falls back to OOXML's bare-document defaults without styles.xml"
    """
    r = run_import(styled_docx("<w:p><w:r><w:t>x</w:t></w:r></w:p>"))
    p = para(r.doc.blocks[0])
    run = p.runs[0]
    assert run.style.font_family == "Times New Roman, serif"
    assert run.style.font_size_px == 16  # 12pt
    assert p.style.line_height == 1  # single - OOXML's default, not the editor's
    assert p.style.space_after_px == 0


def test_sizes_unspecified_runs_at_word_s_10pt_when_the_document_defines_styles() -> None:
    r"""
    "sizes unspecified runs at OOXML's 10pt when the document defines styles"
    """
    r = run_import(
        styled_docx(
            "<w:p><w:r><w:t>x</w:t></w:r></w:p>",
            styles_part_xml(
                '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
                '<w:name w:val="normal"/><w:rPr><w:b/></w:rPr></w:style>'
            ),
        )
    )
    run = para(r.doc.blocks[0]).runs[0]
    assert run.style.bold is True  # the document's own style really resolved
    # ...but it defines no w:sz, and w:szCs never applies to a Latin run, so
    # OOXML renders at 10pt rather than the 12pt a document with no styles
    # at all falls back to.
    assert run.style.font_size_px == 13.33  # 10pt


# ---------------------------------------------------------------------------


def test_page_breaks_a_section_break_that_starts_a_heading_section() -> None:
    r"""
    "page-breaks a section break that starts a heading section"
    """
    r = import_styled(
        '<w:p><w:pPr><w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
        "<w:p><w:pPr><w:rPr><w:vanish/></w:rPr></w:pPr>"
        "<w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>CHAPTER TWO</w:t></w:r></w:p>'
    )
    heading = find_run(r.doc, "CHAPTER TWO")
    assert heading.style.page_break_before is True


def test_flows_a_section_break_followed_by_ordinary_content() -> None:
    r"""
    "flows a section break followed by ordinary content"
    """
    r = import_styled(
        '<w:p><w:pPr><w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
        "<w:p><w:r><w:t>just more body text</w:t></w:r></w:p>"
    )
    body = find_run(r.doc, "just more body text")
    assert body.style.page_break_before is None


def test_treats_a_heading_named_custom_style_e_g_toc_heading_custom_as_a_heading() -> None:
    r"""
    "treats a heading-NAMED custom style (e.g. "TOC Heading Custom") as a heading"
    """
    styles = styles_part_xml(
        '<w:style w:type="paragraph" w:styleId="TocH">'
        '<w:name w:val="TOC Heading Custom"/></w:style>'
        '<w:style w:type="paragraph" w:styleId="TocE"><w:name w:val="toc 1"/></w:style>'
    )
    sect = '<w:p><w:pPr><w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
    toc_title = run_import(
        styled_docx(
            sect
            + '<w:p><w:pPr><w:pStyle w:val="TocH"/></w:pPr>'
            + "<w:r><w:t>TABLE OF CONTENTS</w:t></w:r></w:p>",
            styles,
        )
    )
    assert find_run(toc_title.doc, "TABLE OF CONTENTS").style.page_break_before is True
    # the entry style "toc 1" must NOT count as a heading (entries don't break)
    toc_entry = run_import(
        styled_docx(
            sect
            + '<w:p><w:pPr><w:pStyle w:val="TocE"/></w:pPr><w:r><w:t>An entry</w:t></w:r></w:p>',
            styles,
        )
    )
    assert find_run(toc_entry.doc, "An entry").style.page_break_before is None


def test_page_breaks_a_heading_section_sitting_behind_a_continuous_break_full_page_map() -> None:
    r"""
    "page-breaks a heading section sitting behind a continuous break (full-page map)"
    """
    # Real appraisal-report shape: ZONING (nextPage) → a full-page Zoning Map section
    # (CONTINUOUS - flows on the same page) → HIGHEST AND BEST USE (nextPage). A
    # sectPr describes the section it CLOSES, so HIGHEST's new page comes from the
    # sectPr AFTER it; the map's continuous break must not swallow it.
    sect = '<w:p><w:pPr><w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
    cont = (
        '<w:p><w:pPr><w:sectPr><w:type w:val="continuous"/><w:pgSz w:w="12240" w:h="15840"/>'
        "</w:sectPr></w:pPr></w:p>"
    )

    def h1(t: str) -> str:
        return (
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
            f"<w:r><w:t>{t}</w:t></w:r></w:p>"
        )

    r = import_styled(
        "<w:p><w:r><w:t>COVER</w:t></w:r></w:p>"
        + sect
        + h1("ZONING")
        + sect
        + "<w:p><w:r><w:t>Zoning Map</w:t></w:r></w:p>"
        + cont
        + h1("HIGHEST AND BEST USE")
        + sect
        + "<w:p><w:r><w:t>tail</w:t></w:r></w:p>"
    )
    assert find_run(r.doc, "ZONING").style.page_break_before is True
    # continuous → flows
    assert find_run(r.doc, "Zoning Map").style.page_break_before is None
    # regression: was None
    assert find_run(r.doc, "HIGHEST AND BEST USE").style.page_break_before is True


# ---------------------------------------------------------------------------
FIXED_STYLES = styles_part_xml(
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
    '<w:name w:val="Normal"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Tight">'
    '<w:basedOn w:val="Normal"/>'
    '<w:pPr><w:spacing w:line="480" w:lineRule="exact"/></w:pPr>'
    "</w:style>"
)


def import_fixed(body: str) -> Paragraph:
    return para(run_import(styled_docx(body, FIXED_STYLES)).doc.blocks[0])


def test_inherits_a_paragraph_style_s_exact_spacing() -> None:
    r"""
    "inherits a paragraph style's exact spacing"
    """
    p = import_fixed('<w:p><w:pPr><w:pStyle w:val="Tight"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>')
    assert p.style.line_rule == "exact"
    assert p.style.line_height_px == pytest.approx(32, rel=0.0, abs=0.5 * 10.0**-1)  # 480 twips


def test_an_explicit_direct_w_linerule_auto_clears_the_inherited_fixed_rule() -> None:
    r"""
    "an explicit direct w:lineRule="auto" clears the inherited fixed rule"
    """
    p = import_fixed(
        '<w:p><w:pPr><w:pStyle w:val="Tight"/><w:spacing w:line="360" w:lineRule="auto"/></w:pPr>'
        "<w:r><w:t>x</w:t></w:r></w:p>"
    )
    assert p.style.line_rule is None
    assert p.style.line_height_px is None
    assert p.style.line_height == pytest.approx(1.5, rel=0.0, abs=0.5 * 10.0**-2)  # 360/240


# ---------------------------------------------------------------------------
LANG_STYLES = styles_part_xml(
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
    '<w:name w:val="Normal"/></w:style>'
    '<w:style w:type="character" w:styleId="French">'
    '<w:rPr><w:lang w:val="fr-FR"/></w:rPr></w:style>',
    """<w:docDefaults>
       <w:rPrDefault><w:rPr><w:lang w:val="en-US" w:eastAsia="zh-CN"/></w:rPr></w:rPrDefault>
     </w:docDefaults>""",
)


def run0(body: str) -> Paragraph:
    return para(run_import(styled_docx(body, LANG_STYLES)).doc.blocks[0])


def test_bakes_docdefaults_w_lang_onto_a_plain_run() -> None:
    r"""
    "bakes docDefaults w:lang onto a plain run"
    """
    run = run0("<w:p><w:r><w:t>plain</w:t></w:r></w:p>").runs[0]
    assert run.style.lang == RunLang(val="en-US", east_asia="zh-CN")


def test_a_character_style_s_w_lang_overrides_the_docdefault() -> None:
    r"""
    "a character style's w:lang overrides the docDefault"
    """
    run = run0(
        '<w:p><w:r><w:rPr><w:rStyle w:val="French"/></w:rPr><w:t>bonjour</w:t></w:r></w:p>'
    ).runs[0]
    lang = run.style.lang
    assert lang is not None  # optional language value
    assert lang.val == "fr-FR"
