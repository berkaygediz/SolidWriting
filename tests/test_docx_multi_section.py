# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX multi-section documents."""

from __future__ import annotations

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    footer_part_xml,
    header_part_xml,
    make_docx,
    rels_xml,
    simple_docx,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import (
    ColumnsSpec,
    LineNumbering,
    Paragraph,
)


def para(b) -> Paragraph:
    assert b.kind == "paragraph"  # paragraph block
    assert isinstance(b, Paragraph)
    return b


def text(p: Paragraph) -> str:
    return "".join(r.text for r in p.runs)


def _near(expected: float, digits: int) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


# ---------------------------------------------------------------------------


def test_maps_wbr_typecolumn_to_colummbreakbefore_on_the_follower() -> None:
    r"""
    "maps w:br type=column to columnBreakBefore on the follower"
    """
    r = run_import(
        simple_docx(
            '<w:p><w:r><w:t>col1</w:t><w:br w:type="column"/><w:t>col2</w:t></w:r></w:p>'
        )
    )
    assert len(r.doc.blocks) == 2
    assert text(para(r.doc.blocks[1])) == "col2"
    assert para(r.doc.blocks[1]).style.column_break_before is True
    assert para(r.doc.blocks[0]).style.column_break_before is None


# ---------------------------------------------------------------------------


def with_sect(sect: str):
    return run_import(
        simple_docx(
            '<w:p><w:pPr><w:sectPr>'
            + sect
            + '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
            + "<w:p><w:r><w:t>next</w:t></w:r></w:p>"
        )
    )


def test_applies_a_mid_doc_column_change_via_a_sectionbreak_patch() -> None:
    r"""
    "applies a mid-doc column change via a sectionBreak patch"
    """
    r = with_sect('<w:cols w:num="2" w:space="720"/>')
    sb = para(r.doc.blocks[0]).style.section_break
    columns = sb.props.columns if sb else None  # optional columns
    assert columns == ColumnsSpec(count=2, gap_px=48)


def test_applies_a_pagenumber_restart_via_a_sectionbreak_patch() -> None:
    r"""
    "applies a page-number restart via a sectionBreak patch"
    """
    r = with_sect('<w:pgNumType w:start="1"/>')
    sb = para(r.doc.blocks[0]).style.section_break
    assert (sb.props.page_number_start if sb else None) == 1  # optional page number start


def test_carries_column_separator_and_per_column_widths_into_the_patch() -> None:
    r"""
    "carries column separator + per-column widths into the patch"
    """
    r = with_sect(
        '<w:cols w:num="2" w:sep="1" w:equalWidth="0">'
        '<w:col w:w="3000" w:space="240"/><w:col w:w="4000"/></w:cols>'
    )
    sb = para(r.doc.blocks[0]).style.section_break
    cols = sb.props.columns if sb else None  # optional columns
    assert cols is not None  # cols?
    assert cols.count == 2
    assert cols.sep is True
    assert cols.cols is not None and len(cols.cols) == 2
    assert cols.cols[0].width_px == _near(200, 0)  # 3000 twips


def test_treats_a_mid_doc_page_border_as_a_distinct_section_and_carries_it() -> None:
    r"""
    "treats a mid-doc page border as a distinct section and carries it"
    """
    r = with_sect(
        '<w:pgBorders w:offsetFrom="page"><w:top w:val="single" w:sz="12" w:space="24"'
        ' w:color="FF0000"/></w:pgBorders>'
    )
    sb = para(r.doc.blocks[0]).style.section_break
    assert (sb.type if sb else None) == "nextPage"  # optional section type
    borders = sb.props.page_borders if sb else None
    assert (borders.offset_from if borders else None) == "page"
    top = borders.top if borders else None
    assert (top.color.lower() if top else None) == "#ff0000"
    assert (top.width_px if top else None) == _near(2, 1)  # 12 eighth-pt


# ---------------------------------------------------------------------------


def numbered_follows(first_sect: str, second_sect: str):
    """
    Given the first and second section, build the document.
    """
    return run_import(
        simple_docx(
            "<w:p><w:r><w:t>intro</w:t></w:r></w:p>"
            f"<w:p><w:pPr><w:sectPr>{first_sect}</w:sectPr></w:pPr></w:p>"
            "<w:p><w:r><w:t>numbered</w:t></w:r></w:p>"
            f"<w:p><w:pPr><w:sectPr>{second_sect}</w:sectPr></w:pPr></w:p>"
            "<w:p><w:r><w:t>tail</w:t></w:r></w:p>"
            '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
        )
    )


def breaks_of(r) -> list[Paragraph]:
    return [
        b
        for b in r.doc.blocks
        if b.kind == "paragraph" and b.style.section_break  # the section break is present
    ]


def test_keeps_a_geometrypreserving_break_before_a_linenumbered_section() -> None:
    r"""
    "keeps a geometry-preserving break before a line-numbered section"
    """
    r = numbered_follows(
        '<w:type w:val="nextPage"/>',
        '<w:lnNumType w:countBy="1" w:restart="newPage"/><w:type w:val="nextPage"/>',
    )
    breaks = breaks_of(r)
    # The first break is NOT distinct on its own (same geometry, plain Next Page),
    # but must survive so the intro keeps its own UNnumbered section.
    assert len(breaks) == 2
    assert breaks[0].style.section_break.props.line_numbering is None
    assert breaks[1].style.section_break.props.line_numbering == LineNumbering(
        count_by=1, restart="newPage"
    )


def test_keeps_a_geometrypreserving_break_before_a_pagenumber_restart() -> None:
    r"""
    "keeps a geometry-preserving break before a page-number restart"
    """
    r = numbered_follows('<w:type w:val="nextPage"/>', '<w:pgNumType w:start="1"/>')
    breaks = breaks_of(r)
    assert len(breaks) == 2
    assert breaks[0].style.section_break.props.page_number_start is None
    assert breaks[1].style.section_break.props.page_number_start == 1


def test_keeps_the_final_break_when_the_body_section_itself_is_linenumbered() -> None:
    r"""
    "keeps the final break when the body section itself is line-numbered"
    """
    # No later in-paragraph break follows, so the 'following section' is the body
    # sectPr - its line numbering must not bleed back onto the intro.
    r = run_import(
        simple_docx(
            "<w:p><w:r><w:t>intro</w:t></w:r></w:p>"
            '<w:p><w:pPr><w:sectPr><w:type w:val="nextPage"/></w:sectPr></w:pPr></w:p>'
            "<w:p><w:r><w:t>numbered body</w:t></w:r></w:p>"
            '<w:sectPr><w:lnNumType w:countBy="1"/><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
        )
    )
    assert r.doc.section.line_numbering == LineNumbering(count_by=1)
    breaks = breaks_of(r)
    assert len(breaks) == 1
    assert breaks[0].style.section_break.props.line_numbering is None


def test_still_flows_a_geometrypreserving_break_when_neither_section_is_numbered() -> None:
    r"""
    "still flows a geometry-preserving break when neither section is numbered"
    """
    # Guard: the fix must NOT make every plain Next Page break page-breaking -
    # footer-only breaks with matching own-properties continue to flow.
    r = numbered_follows('<w:type w:val="nextPage"/>', '<w:type w:val="nextPage"/>')
    # Only the body section remains; neither in-paragraph break is materialized.
    assert len(breaks_of(r)) == 0


def test_keeps_a_geometrypreserving_break_with_own_header_footer_distances() -> None:
    r = numbered_follows(
        '<w:pgMar w:header="360" w:footer="900"/><w:type w:val="nextPage"/>',
        '<w:type w:val="nextPage"/>',
    )
    breaks = breaks_of(r)
    assert len(breaks) == 1
    patch = breaks[0].style.section_break.props
    assert patch.header_distance_px == 24
    assert patch.footer_distance_px == 60


def test_separates_a_section_before_the_next_one_changes_header_footer_distances() -> None:
    r = run_import(
        simple_docx(
            "<w:p><w:r><w:t>intro</w:t></w:r></w:p>"
            '<w:p><w:pPr><w:sectPr><w:type w:val="nextPage"/>'
            '<w:pgMar w:header="720" w:footer="720"/></w:sectPr></w:pPr></w:p>'
            "<w:p><w:r><w:t>middle</w:t></w:r></w:p>"
            '<w:p><w:pPr><w:sectPr><w:type w:val="nextPage"/>'
            '<w:pgMar w:header="360" w:footer="900"/></w:sectPr></w:pPr></w:p>'
            "<w:p><w:r><w:t>tail</w:t></w:r></w:p>"
            '<w:sectPr><w:pgMar w:header="720" w:footer="720"/>'
            '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
        )
    )
    breaks = breaks_of(r)
    assert len(breaks) == 2
    first = breaks[0].style.section_break.props
    second = breaks[1].style.section_break.props
    assert first.header_distance_px == 48
    assert first.footer_distance_px == 48
    assert second.header_distance_px == 24
    assert second.footer_distance_px == 60


def test_flows_repeated_geometrypreserving_breaks_with_matching_band_distances() -> None:
    r = run_import(
        simple_docx(
            "<w:p><w:r><w:t>intro</w:t></w:r></w:p>"
            '<w:p><w:pPr><w:sectPr><w:type w:val="nextPage"/>'
            '<w:pgMar w:header="720" w:footer="720"/></w:sectPr></w:pPr></w:p>'
            "<w:p><w:r><w:t>middle</w:t></w:r></w:p>"
            '<w:p><w:pPr><w:sectPr><w:type w:val="nextPage"/>'
            '<w:pgMar w:header="720" w:footer="720"/></w:sectPr></w:pPr></w:p>'
            "<w:p><w:r><w:t>tail</w:t></w:r></w:p>"
            '<w:sectPr><w:pgMar w:header="720" w:footer="720"/>'
            '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
        )
    )
    assert len(breaks_of(r)) == 0


# ---------------------------------------------------------------------------


def ref_default(kind: str, id: str) -> str:
    return f'<w:{kind}Reference w:type="default" r:id="{id}"/>'


def ref_first(kind: str, id: str) -> str:
    return f'<w:{kind}Reference w:type="first" r:id="{id}"/>'


def ref_even(kind: str, id: str) -> str:
    return f'<w:{kind}Reference w:type="even" r:id="{id}"/>'


REFS = {"default": ref_default, "first": ref_first, "even": ref_even}


def docx_variants(opts: dict) -> bytes:
    """
    Build a docx whose body sectPr references several header parts, with optional
    w:titlePg and a settings.xml that may enable even/odd.
    """
    title_pg = "<w:titlePg/>" if opts.get("title_pg") else ""
    sect = (
        f'<w:sectPr>{opts["refs"]}{title_pg}<w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
    )
    doc_rels = [RelSpec(id="rS", type=REL_TYPES.settings, target="settings.xml")]
    doc_rels += [
        RelSpec(
            id=p["id"],
            type=REL_TYPES.header if "header" in p["target"] else REL_TYPES.footer,
            target=p["target"],
        )
        for p in opts["part_rels"]
    ]
    even_odd = "<w:evenAndOddHeadersAndFooters/>" if opts.get("even_and_odd") else ""
    settings = (
        '<?xml version="1.0"?><w:settings '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"{even_odd}</w:settings>"
    )
    parts = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(f"<w:p><w:r><w:t>body</w:t></w:r></w:p>{sect}"),
        "word/_rels/document.xml.rels": rels_xml(doc_rels),
        "word/settings.xml": settings,
    }
    parts.update(opts["parts"])
    return make_docx(parts)


# ---------------------------------------------------------------------------


def test_maps_the_firstpage_header_only_when_wtitlepg_is_set() -> None:
    r"""
    "maps the first-page header only when w:titlePg is set"
    """
    opts = {
        "refs": REFS["default"]("header", "rH0") + REFS["first"]("header", "rH1"),
        "parts": {
            "word/header0.xml": header_part_xml("<w:p><w:r><w:t>main head</w:t></w:r></w:p>"),
            "word/header1.xml": header_part_xml("<w:p><w:r><w:t>title head</w:t></w:r></w:p>"),
        },
        "part_rels": [
            {"id": "rH0", "target": "header0.xml"},
            {"id": "rH1", "target": "header1.xml"},
        ],
    }
    with_title = run_import(docx_variants({**opts, "title_pg": True}))
    header = with_title.doc.section.header
    assert header is not None  # header!
    assert text(para(header[0])) == "main head"
    header_first = with_title.doc.section.header_first
    assert header_first is not None  # headerFirst!
    assert text(para(header_first[0])) == "title head"

    no_title = run_import(docx_variants(opts))
    assert no_title.doc.section.header_first is None


def test_maps_the_evenpage_footer_only_when_settings_enable_evenodd() -> None:
    r"""
    "maps the even-page footer only when settings enable even/odd"
    """
    opts = {
        "refs": REFS["default"]("footer", "rF0") + REFS["even"]("footer", "rF1"),
        "parts": {
            "word/footer0.xml": footer_part_xml("<w:p><w:r><w:t>odd foot</w:t></w:r></w:p>"),
            "word/footer1.xml": footer_part_xml("<w:p><w:r><w:t>even foot</w:t></w:r></w:p>"),
        },
        "part_rels": [
            {"id": "rF0", "target": "footer0.xml"},
            {"id": "rF1", "target": "footer1.xml"},
        ],
    }
    on = run_import(docx_variants({**opts, "even_and_odd": True}))
    footer = on.doc.section.footer
    assert footer is not None  # footer!
    assert text(para(footer[0])) == "odd foot"
    footer_even = on.doc.section.footer_even
    assert footer_even is not None  # footerEven!
    assert text(para(footer_even[0])) == "even foot"

    off = run_import(docx_variants(opts))
    assert off.doc.section.footer_even is None


def test_docx_mid_section_header_footer_roundtrip() -> None:
    from solidwriting.formats.export_pipeline import run_export
    from solidwriting.model.document import (
        CharStyle,
        Document,
        PageMargins,
        Paragraph,
        ParaStyle,
        Run,
        SectionBreak,
        SectionPatch,
        SectionProps,
    )

    char = CharStyle("Calibri", 16, False, False, False, False, "#000000")
    pstyle = ParaStyle("left", 1.15, 0, 8, 0, 0)
    sec = SectionProps(816, 1056, PageMargins(96, 96, 96, 96))
    doc = Document(
        section=SectionProps(
            816,
            1056,
            PageMargins(96, 96, 96, 96),
            header=(Paragraph("hs2", 0, (Run("SECTION 2 HEADER", char),), pstyle),),
            footer=(Paragraph("fs2", 0, (Run("SECTION 2 FOOTER", char),), pstyle),),
        ),
        blocks=(
            Paragraph(
                "p1",
                0,
                (Run("Section 1 body", char),),
                ParaStyle(
                    "left",
                    1.15,
                    0,
                    8,
                    0,
                    0,
                    section_break=SectionBreak(
                        type="nextPage",
                        props=SectionPatch(
                            page_width_px=sec.page_width_px,
                            page_height_px=sec.page_height_px,
                            header=(
                                Paragraph(
                                    "hs1", 0, (Run("SECTION 1 HEADER", char),), pstyle
                                ),
                            ),
                            footer=(
                                Paragraph(
                                    "fs1", 0, (Run("SECTION 1 FOOTER", char),), pstyle
                                ),
                            ),
                        ),
                    ),
                ),
            ),
            Paragraph("p2", 0, (Run("Section 2 body", char),), pstyle),
        ),
    )

    exported = run_export(doc, "docx")
    reimported = run_import(exported.bytes)
    assert "section-bands-flattened" not in {w.code for w in reimported.warnings}
    p1 = para(reimported.doc.blocks[0])
    assert p1.style.section_break is not None
    sb_props = p1.style.section_break.props
    assert sb_props.header is not None
    assert text(para(sb_props.header[0])) == "SECTION 1 HEADER"
    assert sb_props.footer is not None
    assert text(para(sb_props.footer[0])) == "SECTION 1 FOOTER"
    assert reimported.doc.section.header is not None
    assert text(para(reimported.doc.section.header[0])) == "SECTION 2 HEADER"

