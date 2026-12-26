# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX pipeline."""

from __future__ import annotations

import re

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    document_xml,
    make_docx,
    simple_docx,
    styled_docx,
    styles_part_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import ImportError as DocxImportError
from solidwriting.model.document import Paragraph


def import_body(body: str):
    return run_import(simple_docx(body))


def para(b) -> Paragraph:
    assert b.kind == "paragraph", b.kind  # paragraph block
    return b


def warning_codes(r) -> list[str]:
    return [w.code for w in r.warnings]


def find_run(doc, text: str) -> Paragraph:
    for b in doc.blocks:
        p = para(b)
        if any(rn.text == text for rn in p.runs):
            return p
    raise AssertionError(f"no paragraph whose runs contain {text!r}")


# (the test-local `findPara` - skips non-paragraph blocks instead of asserting)
def find_para(doc, text: str) -> Paragraph:
    for b in doc.blocks:
        if b.kind != "paragraph":
            continue
        if any(rn.text == text for rn in b.runs):
            return b
    raise AssertionError(f"no paragraph whose runs contain {text!r}")


# ---------------------------------------------------------------------------


def test_imports_paragraphs_with_direct_run_formatting() -> None:
    r"""
    "imports paragraphs with direct run formatting"
    """
    r = import_body(
        '<w:p><w:r><w:t>Plain </w:t></w:r>'
        "<w:r><w:rPr><w:b/><w:i/></w:rPr><w:t>bold-italic</w:t></w:r></w:p>"
        '<w:p><w:r><w:rPr><w:color w:val="FF0000"/><w:sz w:val="48"/>'
        '<w:rFonts w:ascii="Arial"/></w:rPr><w:t>big red</w:t></w:r></w:p>'
    )
    assert len(r.doc.blocks) == 2

    p1 = para(r.doc.blocks[0])
    assert len(p1.runs) == 2
    # plain run: no bold, no italic
    assert p1.runs[0].text == "Plain "
    assert p1.runs[0].style.bold is False
    assert p1.runs[0].style.italic is False
    # bold-italic run
    assert p1.runs[1].text == "bold-italic"
    assert p1.runs[1].style.bold is True
    assert p1.runs[1].style.italic is True

    p2 = para(r.doc.blocks[1])
    assert p2.runs[0].style.color == "#ff0000"
    assert p2.runs[0].style.font_size_px == 32
    assert p2.runs[0].style.font_family == "Arial, serif"
    assert len(r.warnings) == 0


def test_honors_explicit_off_toggles_w_b_w_val_0() -> None:
    r"""
    "honors explicit off-toggles (w:b w:val=0)"
    """
    r = import_body(
        '<w:p><w:r><w:rPr><w:b w:val="0"/><w:u w:val="none"/></w:rPr><w:t>x</w:t></w:r></w:p>'
    )
    style = para(r.doc.blocks[0]).runs[0].style
    assert style.bold is False
    assert style.underline is False


def test_merges_adjacent_same_styled_runs_normalization_invariant() -> None:
    r"""
    "merges adjacent same-styled runs (normalization invariant)"
    """
    r = import_body("<w:p><w:r><w:t>one </w:t></w:r><w:r><w:t>two</w:t></w:r></w:p>")
    p = para(r.doc.blocks[0])
    assert len(p.runs) == 1
    assert p.runs[0].text == "one two"


def test_preserves_significant_whitespace_in_w_t() -> None:
    r"""
    "preserves significant whitespace in w:t"
    """
    r = import_body(
        '<w:p><w:r><w:rPr><w:b/></w:rPr><w:t>a</w:t></w:r>'
        '<w:r><w:t xml:space="preserve"> </w:t></w:r>'
        "<w:r><w:rPr><w:b/></w:rPr><w:t>b</w:t></w:r></w:p>"
    )
    p = para(r.doc.blocks[0])
    assert "".join(x.text for x in p.runs) == "a b"  # the runs' text concatenated


def test_decodes_xml_entities() -> None:
    r"""
    "decodes XML entities"
    """
    r = import_body("<w:p><w:r><w:t>Q &amp; A &lt;tags&gt;</w:t></w:r></w:p>")
    assert para(r.doc.blocks[0]).runs[0].text == "Q & A <tags>"


def test_maps_paragraph_properties_alignment_spacing_indents() -> None:
    r"""
    "maps paragraph properties: alignment, spacing, indents"
    """
    r = import_body(
        '<w:p><w:pPr><w:jc w:val="both"/><w:spacing w:before="240" w:after="120" w:line="360"/>'
        '<w:ind w:left="720" w:right="1440" w:hanging="360"/></w:pPr><w:r><w:t>x</w:t></w:r></w:p>'
    )
    style = para(r.doc.blocks[0]).style
    assert style.align == "justify"
    assert style.space_before_px == 16
    assert style.space_after_px == 8
    assert style.line_height == 1.5
    assert style.indent_left_px == 48
    assert style.indent_right_px == 96
    assert style.indent_first_line_px == -24  # hanging


def test_records_w_pstyle_as_namedstyle_for_the_future_styleresolver() -> None:
    r"""
    "records w:pStyle as namedStyle for the future StyleResolver"
    """
    r = import_body(
        '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>title</w:t></w:r></w:p>'
    )
    assert para(r.doc.blocks[0]).style.named_style == "Heading1"


# ---------------------------------------------------------------------------


def test_preserves_tabs_as_t_laid_out_at_tab_stops_not_flattened() -> None:
    r"""
    "preserves tabs as \t (laid out at tab stops, not flattened)"
    """
    r = import_body("<w:p><w:r><w:t>a</w:t><w:tab/><w:t>b</w:t></w:r></w:p>")
    assert para(r.doc.blocks[0]).runs[0].text == "a\tb"
    assert "tabs" not in warning_codes(r)


def test_keeps_soft_line_breaks_inside_paragraph_with_original_spacing() -> None:
    r"""
    "keeps soft line breaks inside the source paragraph with its spacing"
    """
    r = import_body(
        '<w:p><w:pPr><w:spacing w:before="240" w:after="240"/></w:pPr>'
        "<w:r><w:t>line1</w:t><w:br/><w:t>line2</w:t></w:r></w:p>"
    )
    assert len(r.doc.blocks) == 1
    p = para(r.doc.blocks[0])
    assert "".join(run.text for run in p.runs) == "line1\u2028line2"
    assert p.style.space_before_px == 16
    assert p.style.space_after_px == 16
    assert "soft-breaks" not in warning_codes(r)


def test_preserves_empty_lines_from_consecutive_and_trailing_soft_breaks() -> None:
    r"""
    "preserves empty lines from consecutive and trailing soft breaks"
    """
    r = import_body("<w:p><w:r><w:t>a</w:t><w:br/><w:br/><w:t>b</w:t><w:br/></w:r></w:p>")
    texts = ["".join(x.text for x in para(b).runs) for b in r.doc.blocks]
    assert texts == ["a\u2028\u2028b\u2028"]


def test_maps_w_pagebreakbefore_on_to_parastyle_pagebreakbefore() -> None:
    r"""
    "maps w:pageBreakBefore onto ParaStyle.pageBreakBefore"
    """
    r = import_body("<w:p><w:pPr><w:pageBreakBefore/></w:pPr><w:r><w:t>new page</w:t></w:r></w:p>")
    assert para(r.doc.blocks[0]).style.page_break_before is True


def test_turns_an_inline_page_break_into_pagebreakbefore_on_the_following_content() -> None:
    r"""
    "turns an inline page break into pageBreakBefore on the following content"
    """
    r = import_body("<w:p><w:r><w:t>page1</w:t><w:br w:type=\"page\"/><w:t>page2</w:t></w:r></w:p>")
    assert len(r.doc.blocks) == 2
    assert para(r.doc.blocks[0]).style.page_break_before is None
    assert para(r.doc.blocks[1]).style.page_break_before is True
    assert "soft-breaks" not in warning_codes(r)  # faithful, not lossy


def test_carries_a_trailing_page_break_on_an_empty_follower_paragraph() -> None:
    r"""
    "carries a trailing page break on an empty follower paragraph"
    """
    r = import_body("<w:p><w:r><w:t>end of page</w:t><w:br w:type=\"page\"/></w:r></w:p>")
    last = para(r.doc.blocks[1])
    assert last.runs[0].text == ""
    assert last.style.page_break_before is True


def test_defers_trailing_page_break_to_following_content_without_empty_follower() -> None:
    result = import_body(
        '<w:p><w:r><w:t>before</w:t><w:br w:type="page"/></w:r></w:p>'
        "<w:p><w:r><w:t>after</w:t></w:r></w:p>"
    )

    assert len(result.doc.blocks) == 2
    before, after = (para(block) for block in result.doc.blocks)
    assert "".join(run.text for run in before.runs) == "before"
    assert before.style.page_break_before is None
    assert "".join(run.text for run in after.runs) == "after"
    assert after.style.page_break_before is True


def test_rides_a_page_break_only_paragraphs_break_onto_the_following_paragraph() -> None:
    r"""
    "keeps a page-break-only paragraph in place and rides its break onto the next paragraph"
    """
    # OOXML leaves a break-ONLY paragraph (no text/image) WHERE it lays out and
    # rides the break onto the NEXT paragraph (the empty paragraph stays at the
    # end of page 1; "Introduction" starts page 2 at the very top). Collapsing
    # the break ONTO the empty paragraph instead would strand that blank line at
    # the top of the new page, ahead of the real content.
    r = import_body(
        '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'
        "<w:p><w:r><w:t>next</w:t></w:r></w:p>"
    )
    assert len(r.doc.blocks) == 2
    assert all(x.text == "" for x in para(r.doc.blocks[0]).runs) is True  # stays put
    assert para(r.doc.blocks[0]).style.page_break_before is None
    assert para(r.doc.blocks[1]).runs[0].text == "next"
    assert para(r.doc.blocks[1]).style.page_break_before is True  # the break rides next


def test_flows_a_geometry_preserving_mid_document_section_break_footer_only() -> None:
    r"""
    "flows a geometry-preserving mid-document section break (footer-only)"
    """
    # Same page size as the document and no own bands → nothing to apply, so it
    # flows (a page break would just strand the rest of the page) - silently.
    r = import_body(
        '<w:p><w:pPr><w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
        "<w:p><w:r><w:t>second section</w:t></w:r></w:p>"
    )
    assert para(r.doc.blocks[0]).style.section_break is None
    assert para(r.doc.blocks[1]).style.page_break_before is None


def test_forces_a_page_break_out_of_the_cover_even_when_next_is_not_heading() -> None:
    r"""
    "forces a page break out of the cover/title page even when the next section is not a heading"
    """
    # A title page (real content) ending in a Next Page section break, followed by
    # a non-heading section (e.g. a Letter of Transmittal address). The cover
    # stands alone, so its first body content page-breaks despite the same
    # geometry and no heading.
    r = import_body(
        "<w:p><w:r><w:t>COVER TITLE</w:t></w:r></w:p>"
        '<w:p><w:pPr><w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
        "<w:p><w:r><w:t>Arrow Adhesives Company</w:t></w:r></w:p>"
    )
    # blocks: 0 = "COVER TITLE", 1 = empty section-ending para, 2 = the address.
    assert para(r.doc.blocks[2]).style.page_break_before is True


def test_page_breaks_a_titled_section_toc_bookmark_past_a_hidden_anchor_flows_footer_only() -> None:
    """"page-breaks a titled section (TOC bookmark, past a hidden anchor) but flows footer-only
    breaks"
    """
    # Mirrors the generated-report shape: each section break is followed by a
    # hidden w:vanish anchor, then the section title - formatted directly (bold)
    # rather than with a Heading style, but bookmarked for the TOC (_Toc<n>).
    sect = '<w:p><w:pPr><w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
    hidden_anchor = (
        '<w:p><w:bookmarkStart w:id="9" w:name="_Part_x"/>'
        "<w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden</w:t></w:r></w:p>"
    )
    flood_title = (
        '<w:p><w:bookmarkStart w:id="2" w:name="_Toc0000000022"/>'
        '<w:r><w:rPr><w:b/></w:rPr><w:t>FLOOD MAP</w:t></w:r></w:p>'
    )
    r = import_body(
        "<w:p><w:r><w:t>COVER</w:t></w:r></w:p>"  # 1st break: cover -> body, always breaks
        + sect
        + "<w:p><w:r><w:t>letter body</w:t></w:r></w:p>"  # 2nd break: plain body follows -> flows
        + sect
        + "<w:p><w:r><w:t>just more body</w:t></w:r></w:p>"  # 3rd break: titled section follows
        + sect
        + hidden_anchor
        + flood_title
    )
    assert find_run(r.doc, "just more body").style.page_break_before is None  # footer-only -> flow
    assert find_run(r.doc, "FLOOD MAP").style.page_break_before is True  # TOC-bookmarked title
    # The hidden anchor itself flowed (no break stranded above the title).
    flood_idx = r.doc.blocks.index(find_run(r.doc, "FLOOD MAP"))  # block index
    assert flood_idx > 0
    assert para(r.doc.blocks[flood_idx - 1]).style.page_break_before is None


def test_page_breaks_a_titled_section_behind_a_continuous_break_closing_distinct() -> None:
    # The verbatim description sits at column 0: at the 4-space docstring indent it
    # is 103 chars and would trip ruff E501 (100); line-level noqa is impossible
    # inside a docstring and file-level noqa is banned for tests.
    r"""
"page-breaks a titled section that sits behind a continuous break and closes with a DISTINCT break"
    """
    # FLOOD MAP / ZONING regression: these titles are opened by a "continuous"
    # section break (so the forward pending mechanism never sees them) and their
    # section closes with a page-type break carrying distinct geometry (landscape /
    # page-number restart), which materializes as a section carrier. The
    # backward-attribution that page-breaks such a title would run only for a
    # FLOWED closing break, so a distinct one left the title stranded at the bottom
    # of the previous page.
    page_sect = '<w:p><w:pPr><w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
    cont_sect = (
        '<w:p><w:pPr><w:sectPr><w:type w:val="continuous"/>'
        '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
    )
    landscape_sect = (
        '<w:p><w:pPr><w:sectPr>'
        '<w:pgSz w:w="15840" w:h="12240" w:orient="landscape"/>'
        "</w:sectPr></w:pPr></w:p>"
    )
    hidden_anchor = (
        '<w:p><w:bookmarkStart w:id="9" w:name="_Part_y"/>'
        "<w:r><w:rPr><w:vanish/></w:rPr><w:t>hidden</w:t></w:r></w:p>"
    )
    flood_title = (
        '<w:p><w:bookmarkStart w:id="2" w:name="_Toc0000000022"/>'
        '<w:r><w:rPr><w:b/></w:rPr><w:t>FLOOD MAP</w:t></w:r></w:p>'
    )
    r = import_body(
        "<w:p><w:r><w:t>COVER</w:t></w:r></w:p>"  # cover -> body
        + page_sect
        + "<w:p><w:r><w:t>chapter body</w:t></w:r></w:p>"  # continuous opens the section
        + cont_sect
        + hidden_anchor
        + flood_title
        + "<w:p><w:r><w:t>According to the flood maps…</w:t></w:r></w:p>"
        + landscape_sect  # DISTINCT page break closes the FLOOD MAP section
        + "<w:p><w:r><w:t>after</w:t></w:r></w:p>"
    )
    assert find_run(r.doc, "FLOOD MAP").style.page_break_before is True  # titled -> new page
    # The break landed on the title, not on the flowed hidden anchor above it.
    flood_idx = r.doc.blocks.index(find_run(r.doc, "FLOOD MAP"))  # block index
    assert flood_idx > 0
    assert para(r.doc.blocks[flood_idx - 1]).style.page_break_before is None


def test_flows_a_geometry_identical_break_when_downstream_continuous_restarts_numbering() -> None:
    r"""
    "flows a geometry-identical break when only a downstream CONTINUOUS break restarts numbering"
    """
    # Effective Age table regression: a geometry-preserving Next Page break should
    # flow (footer-only churn). It was instead materialized because a *continuous*
    # break further down restarts page numbering - a property we drop with that
    # continuous break, so it can't actually bleed backward. Materializing the
    # earlier break page-broke the following content (the table pushed off its page).
    page_sect = '<w:p><w:pPr><w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
    cont_restart = (
        '<w:p><w:pPr><w:sectPr><w:type w:val="continuous"/><w:pgNumType w:start="1"/>'
        '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
    )
    r = import_body(
        "<w:p><w:r><w:t>COVER</w:t></w:r></w:p>"  # cover -> body (next break isn't the cover edge)
        + page_sect
        + "<w:p><w:r><w:t>chapter body</w:t></w:r></w:p>"  # geometry-identical -> must FLOW
        + page_sect
        + "<w:p><w:r><w:t>table stand-in</w:t></w:r></w:p>"  # must stay on the same page
        + cont_restart  # downstream continuous page-number restart (dropped)
        + "<w:p><w:r><w:t>later</w:t></w:r></w:p>"
    )
    # The geometry-identical Next Page break flowed: no section carrier materialized,
    # and the following content carries no page break.
    assert (
        any(b.kind == "paragraph" and b.style.section_break for b in r.doc.blocks) is False
    )
    assert find_run(r.doc, "table stand-in").style.page_break_before is None


def test_keeps_a_heading_with_a_closely_following_figure_so_it_isn_t_stranded_above_it() -> None:
    r"""
    "keeps a heading with a closely-following figure so it isn't stranded above it"
    """
    styles = styles_part_xml(
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/></w:style>'
    )
    fig = (
        '<w:tbl><w:tblGrid><w:gridCol w:w="6000"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>map</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    r = run_import(
        styled_docx(
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>FLOOD MAP</w:t></w:r></w:p>'
            "<w:p/>"  # blank spacer
            "<w:p><w:r><w:t>A short caption.</w:t></w:r></w:p>"
            + fig,
            styles,
        )
    )
    assert find_para(r.doc, "FLOOD MAP").style.keep_with_next is True
    assert find_para(r.doc, "A short caption.").style.keep_with_next is True


def test_does_not_keep_a_heading_with_a_figure_separated_by_real_body_text() -> None:
    r"""
    "does NOT keep a heading with a figure separated by real body text"
    """
    styles = styles_part_xml(
        '<w:style w:type="paragraph" w:styleId="Heading1">'
        '<w:name w:val="heading 1"/></w:style>'
    )
    fig = (
        '<w:tbl><w:tblGrid><w:gridCol w:w="6000"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>fig</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    long_body = "word " * 80  # ${"word ".repeat(80)} - long body paragraph (>300 chars)
    r = run_import(
        styled_docx(
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr><w:r><w:t>SECTION</w:t></w:r></w:p>'
            "<w:p><w:r><w:t>" + long_body + "</w:t></w:r></w:p>" + fig,
            styles,
        )
    )
    heading = find_para(r.doc, "SECTION")
    assert heading.style.keep_with_next is None


def test_warns_when_a_flowed_section_break_carries_its_own_header_footer() -> None:
    r"""
    "warns when a flowed section break carries its own header/footer"
    """
    r = import_body(
        '<w:p><w:pPr><w:sectPr><w:footerReference w:type="default" r:id="rF"/>'
        '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
        "<w:p><w:r><w:t>next</w:t></w:r></w:p>"
    )
    assert "section-bands-flattened" in warning_codes(r)


def test_warns_when_a_materialized_section_break_carries_its_own_header_footer() -> None:
    r = import_body(
        '<w:p><w:pPr><w:sectPr><w:footerReference w:type="default" r:id="rF"/>'
        '<w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:header="360"/></w:sectPr></w:pPr></w:p>'
        "<w:p><w:r><w:t>next</w:t></w:r></w:p>"
        '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
        '<w:pgMar w:header="720"/></w:sectPr>'
    )
    assert "section-bands-flattened" in warning_codes(r)


def test_warns_when_section_bands_are_dropped_with_distinct_doc_grid() -> None:
    r"""
    "warns when section bands are dropped with a distinct document grid"
    """
    r = import_body(
        '<w:p><w:pPr><w:sectPr><w:headerReference w:type="default" r:id="rH"/>'
        '<w:pgSz w:w="12240" w:h="15840"/>'
        '<w:docGrid w:type="default" w:linePitch="360"/>'
        "</w:sectPr></w:pPr></w:p>"
        "<w:p><w:r><w:t>next</w:t></w:r></w:p>"
    )
    assert "section-bands-flattened" in warning_codes(r)
    assert para(r.doc.blocks[0]).style.section_break is not None


def test_warns_when_continuous_section_bands_are_dropped() -> None:
    r"""
    "warns when continuous section bands are dropped"
    """
    r = import_body(
        '<w:p><w:pPr><w:sectPr><w:headerReference w:type="default" r:id="rH"/>'
        '<w:type w:val="continuous"/>'
        '<w:docGrid w:type="default" w:linePitch="360"/>'
        "</w:sectPr></w:pPr></w:p>"
        "<w:p><w:r><w:t>next</w:t></w:r></w:p>"
    )
    assert "section-bands-flattened" in warning_codes(r)
    assert para(r.doc.blocks[0]).style.section_break is not None


def test_applies_geometry_via_a_sectionbreak_on_the_section_s_last_paragraph() -> None:
    r"""
    "applies geometry via a sectionBreak on the section's last paragraph"
    """
    # Landscape mid-doc section vs the default portrait → a real new-page boundary;
    # the patch rides the paragraph that ENDS the section (OOXML semantics).

    # the run-less sectPr paragraph is blocks[0] and carries the break itself.
    r = import_body(
        '<w:p><w:pPr><w:sectPr>'
        '<w:pgSz w:w="15840" w:h="12240" w:orient="landscape"/>'
        "</w:sectPr></w:pPr></w:p>"
        "<w:p><w:r><w:t>second section</w:t></w:r></w:p>"
    )
    sb = para(r.doc.blocks[0]).style.section_break
    assert sb is not None  # optional section type
    assert sb.type == "nextPage"
    assert sb.props.page_width_px == 1056  # 15840 twips landscape
    assert sb.props.page_height_px == 816
    # engine pages via the section
    assert para(r.doc.blocks[1]).style.page_break_before is None


def test_does_not_page_break_on_continuous_section_breaks() -> None:
    r"""
    "does NOT page-break on continuous section breaks"
    """
    r = import_body(
        '<w:p><w:pPr><w:sectPr><w:type w:val="continuous"/></w:sectPr></w:pPr></w:p>'
        "<w:p><w:r><w:t>same page</w:t></w:r></w:p>"
    )
    assert para(r.doc.blocks[1]).style.page_break_before is None


def test_unwraps_content_controls_block_and_inline() -> None:
    r"""
    "unwraps content controls (block and inline)"
    """
    r = import_body(
        "<w:sdt><w:sdtContent><w:p><w:r><w:t>in control</w:t></w:r></w:p></w:sdtContent></w:sdt>"
        "<w:p><w:sdt><w:sdtContent><w:r><w:t>inline control</w:t></w:r>"
        "</w:sdtContent></w:sdt></w:p>"
    )
    assert para(r.doc.blocks[0]).runs[0].text == "in control"
    assert para(r.doc.blocks[1]).runs[0].text == "inline control"
    assert "sdt-unwrapped" in warning_codes(r)


def test_keeps_hyperlink_text_style_warns_when_the_target_rel_is_absent() -> None:
    r"""
    "keeps hyperlink text/style; warns when the target rel is absent"
    """
    # The fixture has no document.xml.rels, so r:id cannot resolve.
    r = import_body(
        '<w:p><w:hyperlink r:id="rId4" xmlns:r="x"><w:r><w:rPr><w:u/></w:rPr>'
        "<w:t>click me</w:t></w:r></w:hyperlink></w:p>"
    )
    run = para(r.doc.blocks[0]).runs[0]
    assert run.text == "click me"
    assert run.style.underline is True
    assert run.style.link is None
    assert "links-unresolved" in warning_codes(r)


def test_maps_an_in_document_hyperlink_anchor_to_name() -> None:
    r"""
    "maps an in-document hyperlink anchor to #name"
    """
    r = import_body(
        '<w:p><w:hyperlink w:anchor="_Top"><w:r><w:t>go top</w:t></w:r></w:hyperlink></w:p>'
    )
    assert para(r.doc.blocks[0]).runs[0].style.link == "#_Top"


def test_maps_highlight_and_super_subscript_run_properties() -> None:
    r"""
    "maps highlight and super/subscript run properties"
    """
    r = import_body(
        '<w:p><w:r><w:rPr><w:highlight w:val="yellow"/></w:rPr><w:t>hi</w:t></w:r>'
        '<w:r><w:rPr><w:vertAlign w:val="superscript"/></w:rPr><w:t>2</w:t></w:r>'
        '<w:r><w:rPr><w:vertAlign w:val="subscript"/></w:rPr><w:t>n</w:t></w:r></w:p>'
    )
    runs = para(r.doc.blocks[0]).runs
    assert runs[0].style.highlight_color == "#ffff00"
    assert runs[1].style.vertical_align == "super"
    assert runs[2].style.vertical_align == "sub"


def test_captures_a_body_page_field_as_a_page_token_field_object_dropping_the_instruction() -> None:
    r"""
    "captures a body PAGE field as a {page} token field object, dropping the instruction"
    """
    r = import_body(
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        "<w:r><w:instrText> PAGE </w:instrText></w:r>"
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>7</w:t></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
    )
    p = para(r.doc.blocks[0])
    # instruction dropped; result is the live token, not the stale "7"
    assert p.runs[0].text == "{page}"
    assert p.runs[0].style.field_id is not None


def test_preserves_hidden_text_w_vanish_as_a_hidden_run_not_dropped() -> None:
    r"""
    "preserves hidden text (w:vanish) as a hidden run, not dropped"
    """
    r = import_body(
        '<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>secret</w:t></w:r>'
        "<w:r><w:t>visible</w:t></w:r></w:p>"
    )
    p = para(r.doc.blocks[0])
    assert "".join(x.text for x in p.runs) == "secretvisible"  # text retained
    secret = next(x for x in p.runs if x.text == "secret")  # p.runs.find(…) !
    assert secret.style.hidden is True
    visible = next(x for x in p.runs if x.text == "visible")  # p.runs.find(…) !
    assert visible.style.hidden is None
    assert "hidden-text" not in warning_codes(r)  # not lossy


# ---------------------------------------------------------------------------
def cell(text: str, tc_pr: str = "") -> str:
    return f"<w:tc>{tc_pr}<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc>"


def test_imports_a_uniform_table() -> None:
    r"""
    "imports a uniform table"
    """
    r = import_body(
        f"<w:tbl><w:tr>{cell('a')}{cell('b')}</w:tr>"
        f"<w:tr>{cell('c')}{cell('d')}</w:tr></w:tbl>"
    )
    tbl = r.doc.blocks[0]
    assert tbl.kind == "table"
    assert len(tbl.rows) == 2
    assert len(tbl.rows[0].cells) == 2
    assert para(tbl.rows[1].cells[1].blocks[0]).runs[0].text == "d"
    assert len(r.warnings) == 0


def test_maps_gridspan_to_colspan_horizontal_merge_preserved() -> None:
    r"""
    "maps gridSpan to colSpan (horizontal merge preserved)"
    """
    spanned = cell("wide", '<w:tcPr><w:gridSpan w:val="2"/></w:tcPr>')
    r = import_body(
        f"<w:tbl><w:tr>{spanned}</w:tr><w:tr>{cell('a')}{cell('b')}</w:tr></w:tbl>"
    )
    tbl = r.doc.blocks[0]
    assert len(tbl.rows[0].cells) == 1
    assert tbl.rows[0].cells[0].col_span == 2
    assert len(tbl.rows[1].cells) == 2
    assert len(r.warnings) == 0  # faithful - not a lossy mapping


def test_maps_vertical_merges_to_rowspan_continuation_cells_dropped_html_semantics() -> None:
    r"""
    "maps vertical merges to rowSpan (continuation cells dropped, HTML semantics)"
    """
    restart = cell("tall", '<w:tcPr><w:vMerge w:val="restart"/></w:tcPr>')
    cont = "<w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p/></w:tc>"
    r = import_body(
        f"<w:tbl><w:tr>{restart}{cell('b')}</w:tr>"
        f"<w:tr>{cont}{cell('d')}</w:tr></w:tbl>"
    )
    tbl = r.doc.blocks[0]
    # Row 0: the restart cell spans 2 rows; row 1 omits its column entirely.
    assert tbl.rows[0].cells[0].row_span == 2
    assert len(tbl.rows[0].cells) == 2  # "tall" + "b"
    assert len(tbl.rows[1].cells) == 1  # only "d" (continuation dropped)
    assert para(tbl.rows[1].cells[0].blocks[0]).runs[0].text == "d"
    assert "cell-vmerge" not in warning_codes(r)


def test_derives_colfractions_from_w_tblgrid() -> None:
    r"""
    "derives colFractions from w:tblGrid"
    """
    r = import_body(
        '<w:tbl><w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="1000"/></w:tblGrid>'
        f"<w:tr>{cell('a')}{cell('b')}</w:tr></w:tbl>"
    )
    assert r.doc.blocks[0].col_fractions == (0.75, 0.25)


def test_preserves_nested_tables_one_level_deep() -> None:
    r"""
    "preserves nested tables one level deep"
    """
    inner = f"<w:tbl><w:tr>{cell('inner')}</w:tr></w:tbl>"
    r = import_body(
        "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>outer</w:t></w:r></w:p>"
        + inner
        + "</w:tc></w:tr></w:tbl>"
    )
    outer = r.doc.blocks[0]
    cell_blocks = outer.rows[0].cells[0].blocks
    assert cell_blocks[0].kind == "paragraph"
    assert cell_blocks[1].kind == "table"
    nested = cell_blocks[1]
    assert para(nested.rows[0].cells[0].blocks[0]).runs[0].text == "inner"


def test_every_cell_keeps_at_least_one_editable_paragraph() -> None:
    r"""
    "every cell keeps at least one editable paragraph"
    """
    r = import_body("<w:tbl><w:tr><w:tc></w:tc></w:tr></w:tbl>")
    tbl = r.doc.blocks[0]
    blocks = tbl.rows[0].cells[0].blocks
    assert len(blocks) == 1
    assert para(blocks[0]).runs[0].text == ""


# ---------------------------------------------------------------------------


def test_maps_sectpr_page_geometry_to_px() -> None:
    r"""
    "maps sectPr page geometry to px"
    """
    r = import_body(
        "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
        "<w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/>"
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
    )
    sec = r.doc.section
    assert sec.page_width_px == 816
    assert sec.page_height_px == 1056
    # marginPx: { top, right, bottom, left }
    assert sec.margin_px.top == 96
    assert sec.margin_px.right == 96
    assert sec.margin_px.bottom == 96
    assert sec.margin_px.left == 96


def test_defaults_the_section_when_sectpr_is_absent() -> None:
    r"""
    "defaults the section when sectPr is absent"
    """
    r = import_body("<w:p><w:r><w:t>x</w:t></w:r></w:p>")
    assert r.doc.section.page_width_px == 816


def test_maps_the_w_header_w_footer_band_distances_to_px() -> None:
    r"""
    "maps the w:header / w:footer band distances to px"
    """
    r = import_body(
        "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
        "<w:sectPr><w:pgSz w:w=\"12240\" w:h=\"15840\"/>"
        '<w:pgMar w:top="1440" w:right="1440" w:bottom="720" w:left="1440"'
        ' w:header="720" w:footer="360"/></w:sectPr>'
    )
    assert r.doc.section.header_distance_px == 48  # 720 twips
    assert r.doc.section.footer_distance_px == 24  # 360 twips


def test_yields_one_empty_paragraph_for_an_empty_body_caret_needs_a_home() -> None:
    r"""
    "yields one empty paragraph for an empty body (caret needs a home)"
    """
    r = import_body("")
    assert len(r.doc.blocks) == 1
    assert para(r.doc.blocks[0]).runs[0].text == ""


def test_locates_a_non_standard_main_part_via_content_types_xml() -> None:
    r"""
    "locates a non-standard main part via [Content_Types].xml"
    """
    data = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML.replace(
                "/word/document.xml", "/word/document2.xml"
            ),
            "word/document2.xml": document_xml("<w:p><w:r><w:t>moved</w:t></w:r></w:p>"),
        }
    )
    r = run_import(data)
    assert para(r.doc.blocks[0]).runs[0].text == "moved"


def test_falls_back_to_word_document_xml_without_content_types() -> None:
    r"""
    "falls back to word/document.xml without content types"
    """
    data = make_docx({"word/document.xml": document_xml("<w:p><w:r><w:t>ok</w:t></w:r></w:p>")})
    assert para(run_import(data).doc.blocks[0]).runs[0].text == "ok"


def test_reports_no_document_part_for_a_zip_without_a_document() -> None:
    r"""
    "reports NO_DOCUMENT_PART for a zip without a document"
    """
    data = make_docx({"hello.txt": "not a docx"})
    with pytest.raises(DocxImportError) as exc:  # try { … } catch (e)
        run_import(data)
    assert exc.value.code == "NO_DOCUMENT_PART"  # (e as ImportError).code


def test_mints_ids_that_cannot_collide_with_editor_minted_ids() -> None:
    r"""
    "mints ids that cannot collide with editor-minted ids"
    """
    r = import_body("<w:p><w:r><w:t>x</w:t></w:r></w:p>")
    for b in r.doc.blocks:
        assert re.fullmatch(r"i\d+", b.id)


# ---------------------------------------------------------------------------


