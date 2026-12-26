# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX export round-trip.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
    simple_docx,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx, write_docx_to_path
from solidwriting.formats.export_pipeline import run_export, run_export_to_path
from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    ImageAnchor,
    ImageBlock,
    PageBorderEdge,
    PageBorders,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableBorders,
)


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def exported_document_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def paras(d: Document) -> list[Paragraph]:
    return [b for b in d.blocks if isinstance(b, Paragraph)]


def text(p: Paragraph) -> str:
    return "".join(r.text for r in p.runs)


def tables(d: Document) -> list[TableBlock]:
    return [b for b in d.blocks if isinstance(b, TableBlock)]


def cell_text(b: Block) -> str:
    """
    ? text(b) : "".
    """
    return text(b) if isinstance(b, Paragraph) else ""


def _near(expected: float, digits: int) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


# ---------------------------------------------------------------------------


def test_preserves_paragraph_text_and_run_formatting() -> None:
    r"""
    "preserves paragraph text and run formatting"
    """
    a = run_import(
        simple_docx(
            '<w:p><w:r><w:rPr><w:b/><w:i/><w:color w:val="FF0000"/><w:sz w:val="48"/>'
            '<w:rFonts w:ascii="Arial"/></w:rPr><w:t>Styled</w:t></w:r>'
            '<w:r><w:t xml:space="preserve"> plain</w:t></w:r></w:p>'
        )
    ).doc
    b = round_trip(a)
    assert text(paras(b)[0]) == "Styled plain"
    styled = paras(b)[0].runs[0].style
    assert styled.bold is True
    assert styled.italic is True
    assert styled.color == "#ff0000"
    assert styled.font_size_px == 32  # 48 half-pt = 24pt = 32px
    assert styled.font_family == "Arial, serif"


def test_preserves_alignment_spacing_and_indents() -> None:
    r"""
    "preserves alignment, spacing and indents"
    """
    a = run_import(
        simple_docx(
            '<w:p><w:pPr><w:jc w:val="center"/>'
            '<w:spacing w:before="240" w:after="120" w:line="360" w:lineRule="auto"/>'
            '<w:ind w:left="720" w:right="480" w:firstLine="360"/></w:pPr>'
            "<w:r><w:t>x</w:t></w:r></w:p>"
        )
    ).doc
    s = paras(round_trip(a))[0].style
    assert s.align == "center"
    assert s.space_before_px == _near(16, 1)
    assert s.space_after_px == _near(8, 1)
    assert s.line_height == _near(1.5, 2)
    assert s.indent_left_px == _near(48, 1)
    assert s.indent_right_px == _near(32, 1)  # 480 twips = 32px
    assert s.indent_first_line_px == _near(24, 1)


def test_round_trips_paragraph_borders_wpbdr_and_paragraph_shading_wshd() -> None:
    r"""
    "round-trips paragraph borders (w:pBdr) and paragraph shading (w:shd)"
    """
    p_bdr = (
        "<w:pBdr>"
        '<w:top w:val="single" w:sz="8" w:color="1A73E8"/>'
        '<w:left w:val="single" w:sz="8" w:color="1A73E8"/>'
        '<w:bottom w:val="double" w:sz="12" w:color="1A73E8"/>'
        '<w:right w:val="dashed" w:sz="8" w:color="1A73E8"/>'
        "</w:pBdr>"
    )
    body = (
        f"<w:p><w:pPr>{p_bdr}"
        '<w:shd w:val="clear" w:color="auto" w:fill="EEF4FF"/></w:pPr>'
        "<w:r><w:t>boxed</w:t></w:r></w:p>"
    )
    a = run_import(simple_docx(body)).doc
    sa = paras(a)[0].style
    assert sa.shading == "#eef4ff"
    assert sa.borders is not None
    assert sa.borders.top is not None
    assert sa.borders.top.color == "#1a73e8"
    assert sa.borders.bottom is not None
    assert sa.borders.bottom.style == "double"
    assert sa.borders.right is not None
    assert sa.borders.right.style == "dashed"

    sb = paras(round_trip(a))[0].style
    assert sb.shading == "#eef4ff"
    assert sb.borders is not None
    assert sb.borders.top is not None
    assert sb.borders.top.color == "#1a73e8"
    assert sb.borders.top.width_px == _near(sa.borders.top.width_px, 5)
    assert sb.borders.bottom is not None
    assert sb.borders.bottom.style == "double"
    assert sb.borders.right is not None
    assert sb.borders.right.style == "dashed"
    # The left edge survives as a plain single border (no `style` key on a single edge).
    assert sb.borders.left is not None
    assert sb.borders.left.style is None
    assert sb.borders.left.color == "#1a73e8"


def test_round_trips_fixed_line_spacing_wline_rule_exact_and_atleast() -> None:
    r"""
    "round-trips fixed line spacing (w:lineRule exact and atLeast)"
    """
    a = run_import(
        simple_docx(
            '<w:p><w:pPr><w:spacing w:line="420" w:lineRule="exact"/></w:pPr>'
            "<w:r><w:t>exact</w:t></w:r></w:p>"
            '<w:p><w:pPr><w:spacing w:line="360" w:lineRule="atLeast"/></w:pPr>'
            "<w:r><w:t>atLeast</w:t></w:r></w:p>"
        )
    ).doc
    b = round_trip(a)
    exact, at_least = paras(b)[0], paras(b)[1]
    assert exact.style.line_rule == "exact"
    assert exact.style.line_height_px == _near(28, 1)  # 420 twips = 28px
    assert at_least.style.line_rule == "atLeast"
    assert at_least.style.line_height_px == _near(24, 1)  # 360 twips = 24px
    # And it survives in the serialized XML as the right rule, not "auto".
    xml = exported_document_xml(b)
    assert 'w:line="420"' in xml
    assert 'w:lineRule="exact"' in xml
    assert 'w:lineRule="atLeast"' in xml


def test_round_trips_an_oddpag_section_break_and_line_numbering() -> None:
    """Round-trips an oddPage section break with line numbering."""
    body = (
        "<w:p><w:pPr><w:sectPr>"
        '<w:type w:val="oddPage"/>'
        '<w:lnNumType w:countBy="2" w:start="3" w:restart="newPage" w:distance="240"/>'
        '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr></w:pPr></w:p>'
        "<w:p><w:r><w:t>next</w:t></w:r></w:p>"
    )
    a = run_import(simple_docx(body)).doc
    sba = paras(a)[0].style.section_break
    assert sba is not None
    assert sba.type == "oddPage"
    ln_a = sba.props.line_numbering
    assert ln_a is not None
    assert ln_a.count_by == 2
    assert ln_a.start == 3
    assert ln_a.restart == "newPage"
    assert ln_a.distance_px == 16  # 240 twips = 16px

    # The exported sectPr re-emits the parity type and the lnNumType.
    xml = exported_document_xml(a)
    assert '<w:type w:val="oddPage"/>' in xml
    assert 'w:countBy="2"' in xml
    assert 'w:restart="newPage"' in xml

    # …and both survive the full round-trip on the model.
    sbb = paras(round_trip(a))[0].style.section_break
    assert sbb is not None
    assert sbb.type == "oddPage"
    ln_b = sbb.props.line_numbering
    assert ln_b is not None
    assert ln_b.count_by == 2
    assert ln_b.start == 3
    assert ln_b.restart == "newPage"
    assert ln_b.distance_px == _near(16, 1)


def test_round_trips_an_evenpage_start_on_the_final_body_section() -> None:
    """Round-trips an evenPage start on the final body section."""
    body = (
        "<w:p><w:r><w:t>only section</w:t></w:r></w:p>"
        '<w:sectPr><w:type w:val="evenPage"/><w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
    )
    a = run_import(simple_docx(body)).doc
    assert a.section.break_type == "evenPage"
    # The body sectPr re-emits the parity type (default nextPage stays implicit).
    assert '<w:type w:val="evenPage"/>' in exported_document_xml(a)
    assert round_trip(a).section.break_type == "evenPage"


def test_round_trips_table_cell_margins_wtcmar_top_bottom_must_survive() -> None:
    r"""
    "round-trips table cell margins (w:tcMar) - top/bottom must survive"
    """
    # Regression: the writer would drop cell margins, so top/bottom re-imported as
    # OOXML's default 0 - shrinking every row and drifting page count by ~5%.
    body = (
        "<w:tbl><w:tblPr><w:tblCellMar>"
        '<w:top w:w="100" w:type="dxa"/><w:bottom w:w="100" w:type="dxa"/>'
        '<w:left w:w="108" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr>'
        '<w:tblGrid><w:gridCol w:w="5000"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    a = run_import(simple_docx(body)).doc
    ma = tables(a)[0].rows[0].cells[0].margin
    assert ma is not None
    assert ma.top == _near(6.67, 1)  # 100 twips
    mb = tables(round_trip(a))[0].rows[0].cells[0].margin
    assert mb is not None
    assert mb.top == _near(6.67, 1)
    assert mb.bottom == _near(6.67, 1)
    assert mb.left == _near(7.2, 1)


def test_reemits_table_level_borders_shading_cell_margins_at_tblpr_level() -> None:
    r"""
    "re-emits table-level borders / shading / cell-margins at tblPr level"
    """
    # w:tblBorders (incl. the interior insideH/insideV edges), w:tblPr/w:shd and
    # w:tblCellMar are parsed as table-WIDE defaults. They must survive a
    # OOXML→edit→OOXML cycle at the table level, not only as the resolved per-cell
    # copies - otherwise the table-level defaults are lost and every cell is bloated.
    tbl_borders = (
        "<w:tblBorders>"
        '<w:top w:val="single" w:sz="12" w:color="1A73E8"/>'
        '<w:left w:val="single" w:sz="12" w:color="1A73E8"/>'
        '<w:bottom w:val="single" w:sz="12" w:color="1A73E8"/>'
        '<w:right w:val="single" w:sz="12" w:color="1A73E8"/>'
        '<w:insideH w:val="dashed" w:sz="6" w:color="34A853"/>'
        '<w:insideV w:val="dashed" w:sz="6" w:color="34A853"/></w:tblBorders>'
    )
    cell_mar = (
        '<w:tblCellMar><w:top w:w="120" w:type="dxa"/><w:left w:w="150" w:type="dxa"/>'
        '<w:bottom w:w="120" w:type="dxa"/><w:right w:w="150" w:type="dxa"/></w:tblCellMar>'
    )
    body = (
        f"<w:tbl><w:tblPr>{tbl_borders}"
        '<w:shd w:val="clear" w:color="auto" w:fill="EEF5FF"/>'
        f"{cell_mar}</w:tblPr>"
        '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:tc><w:p><w:r><w:t>c</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>d</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    a = run_import(simple_docx(body)).doc
    ta = tables(a)[0]
    # Import captures the table-level defaults on the model.
    assert ta.default_borders is not None
    assert ta.default_borders.top is not None
    assert ta.default_borders.top.color == "#1a73e8"
    assert ta.default_borders.inside_h is not None
    assert ta.default_borders.inside_h.style == "dashed"
    assert ta.default_borders.inside_v is not None
    assert ta.default_borders.inside_v.color == "#34a853"
    assert ta.default_shading == "#eef5ff"
    assert ta.default_cell_margin is not None
    assert ta.default_cell_margin.left == _near(10, 1)  # 150 twips = 10px
    assert ta.default_cell_margin.top == _near(8, 1)  # 120 twips = 8px

    # The exported tblPr carries the three table-level elements (not only per-cell).
    xml = exported_document_xml(a)
    tbl_pr = xml[xml.index("<w:tblPr>") : xml.index("</w:tblPr>")]
    assert "<w:tblBorders>" in tbl_pr
    assert "w:insideH" in tbl_pr
    assert "w:insideV" in tbl_pr
    assert 'w:fill="eef5ff"' in tbl_pr
    assert "<w:tblCellMar>" in tbl_pr

    # …and they survive the full round-trip on the model.
    tb = tables(round_trip(a))[0]
    assert tb.default_borders is not None
    assert tb.default_borders.top is not None
    assert tb.default_borders.top.color == "#1a73e8"
    assert tb.default_borders.inside_v is not None
    assert tb.default_borders.inside_v.color == "#34a853"
    assert tb.default_borders.inside_h is not None
    assert tb.default_borders.inside_h.style == "dashed"
    assert tb.default_shading == "#eef5ff"
    assert tb.default_cell_margin is not None
    assert tb.default_cell_margin.top == _near(8, 1)
    assert tb.default_cell_margin.left == _near(10, 1)


def test_preserves_a_table_with_gridspan_vmerge_borders_and_shading() -> None:
    r"""
    "preserves a table with gridSpan, vMerge, borders and shading"
    """
    border = (
        "<w:tcBorders>"
        '<w:top w:val="single" w:sz="12" w:color="0000FF"/>'
        '<w:bottom w:val="single" w:sz="12" w:color="0000FF"/>'
        '<w:left w:val="single" w:sz="12" w:color="0000FF"/>'
        '<w:right w:val="single" w:sz="12" w:color="0000FF"/></w:tcBorders>'
    )
    body = (
        "<w:tbl>"
        '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
        "<w:tr><w:tc><w:tcPr>"
        '<w:gridSpan w:val="2"/><w:shd w:fill="FFFF00"/></w:tcPr>'
        "<w:p><w:r><w:t>span2</w:t></w:r></w:p></w:tc></w:tr>"
        '<w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/>'
        f"{border}</w:tcPr><w:p><w:r><w:t>owner</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>r2c2</w:t></w:r></w:p></w:tc></w:tr>"
        '<w:tr><w:tc><w:tcPr><w:vMerge w:val="continue"/></w:tcPr><w:p/></w:tc>'
        "<w:tc><w:p><w:r><w:t>r3c2</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    a = run_import(simple_docx(body)).doc
    b = round_trip(a)
    ta = tables(a)[0]
    tb = tables(b)[0]
    assert len(tb.rows) == len(ta.rows)
    # row 0: a single cell spanning 2 columns, shaded yellow
    assert tb.rows[0].cells[0].col_span == 2
    assert tb.rows[0].cells[0].shading == "#ffff00"
    # row 1 col 1: rowSpan owner with blue borders
    owner = tb.rows[1].cells[0]
    assert owner.row_span == 2
    assert owner.borders is not None
    assert owner.borders.top is not None
    assert owner.borders.top.color == "#0000ff"
    assert cell_text(owner.blocks[0]) == "owner"
    # the continue row drops its merged cell (one cell present)
    assert len(tb.rows[2].cells) == 1


def test_preserves_an_explicit_no_borders_table_does_not_revert_to_the_default_grid() -> None:
    r"""
    "preserves an explicit no-borders table (does not revert to the default grid)"
    """
    # An author's explicit "no borders" - empty <w:tblBorders/> - imports to a
    # present-but-empty CellBorders {} so the renderer suppresses its gray
    # default grid. The export must keep that intent or the table reopens gray.
    body = (
        "<w:tbl><w:tblPr><w:tblBorders/></w:tblPr>"
        '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    a = run_import(simple_docx(body)).doc
    cell_a = tables(a)[0].rows[0].cells[0]
    assert cell_a.borders is not None  # imported as "borders specified, none drawn"
    # The explicit (empty) w:tblBorders container is kept at table level too, so the
    # "no borders" declaration round-trips at tblPr - not just per-cell.
    assert tables(a)[0].default_borders == TableBorders()  
    b = round_trip(a)
    cell_b = tables(b)[0].rows[0].cells[0]
    # Must stay defined (empty) - None would draw the gray default grid.
    assert cell_b.borders is not None
    assert cell_b.borders.top is None
    assert tables(b)[0].default_borders == TableBorders()  


def test_mirrors_a_vertical_merges_borders_onto_its_continue_cells() -> None:
    r"""
    "mirrors a vertical merge's borders onto its continue cells (OOXML draws the
    merged box)"
    """
    # A rowSpan owner carries the merged region's full borders, but OOXML renders
    # a merged cell's sides/bottom from its CONTINUE cells, not the restart cell.
    # A 2x2 table, fully bordered, with col 0 merged down both rows.
    border = (
        "<w:tblBorders>"
        '<w:top w:val="single" w:sz="8" w:color="000000"/>'
        '<w:left w:val="single" w:sz="8" w:color="000000"/>'
        '<w:bottom w:val="single" w:sz="8" w:color="000000"/>'
        '<w:right w:val="single" w:sz="8" w:color="000000"/>'
        '<w:insideH w:val="single" w:sz="8" w:color="000000"/>'
        '<w:insideV w:val="single" w:sz="8" w:color="000000"/></w:tblBorders>'
    )
    body = (
        f"<w:tbl><w:tblPr>{border}</w:tblPr>"
        '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
        '<w:tr><w:tc><w:tcPr><w:vMerge w:val="restart"/></w:tcPr>'
        "<w:p><w:r><w:t>m</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr>"
        '<w:tr><w:tc><w:tcPr><w:vMerge w:val="continue"/></w:tcPr><w:p/></w:tc>'
        "<w:tc><w:p><w:r><w:t>c</w:t></w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    a = run_import(simple_docx(body)).doc
    xml = exported_document_xml(a)
    # Isolate the synthesized continue cell.
    cont = xml[xml.index('<w:vMerge w:val="continue"/>') :]
    tc_borders = cont[cont.index("<w:tcBorders>") : cont.index("</w:tcBorders>")]
    assert "<w:left" in tc_borders  # side borders repeat on the band
    assert "<w:right" in tc_borders
    assert "<w:bottom" in tc_borders  # final band owns the region's bottom
    assert "<w:top" not in tc_borders  # interior to the merge


def test_preserves_a_combined_colspan_rowspan_merge_without_inflating_rowspan() -> None:
    r"""
    "preserves a combined colSpan+rowSpan merge without inflating rowSpan"
    """
    # One cell spanning 2 cols AND 2 rows. The continue band must round-trip as a
    # single gridSpan'd cell - one continue PER COLUMN would make the importer
    # bump the owner's rowSpan once per column (2 -> 3), drifting the model.
    body = (
        "<w:tbl>"
        '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
        '<w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/><w:vMerge w:val="restart"/></w:tcPr>'
        "<w:p><w:r><w:t>big</w:t></w:r></w:p></w:tc></w:tr>"
        '<w:tr><w:tc><w:tcPr><w:gridSpan w:val="2"/><w:vMerge w:val="continue"/></w:tcPr>'
        "<w:p/></w:tc></w:tr></w:tbl>"
    )
    a = run_import(simple_docx(body)).doc
    owner = tables(a)[0].rows[0].cells[0]
    assert owner.col_span == 2
    assert owner.row_span == 2
    b = round_trip(a)
    owner_b = tables(b)[0].rows[0].cells[0]
    assert owner_b.col_span == 2
    assert owner_b.row_span == 2  # not 3 - the continue band stayed one cell
    assert len(tables(b)[0].rows) == 2


def test_preserves_list_membership_and_marker_format() -> None:
    r"""
    "preserves list membership and marker format"
    """
    numbering = (
        '<?xml version="1.0"?><w:numbering '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/>'
        '<w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/>'
        '<w:pPr><w:ind w:left="720" w:hanging="360"/></w:pPr></w:lvl></w:abstractNum>'
        '<w:num w:numId="3"><w:abstractNumId w:val="0"/></w:num></w:numbering>'
    )
    docx = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                "<w:p><w:pPr><w:numPr><w:ilvl w:val=\"0\"/><w:numId w:val=\"3\"/>"
                "</w:numPr></w:pPr><w:r><w:t>item</w:t></w:r></w:p>"
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId1", type=REL_TYPES.numbering, target="numbering.xml")]
            ),
            "word/numbering.xml": numbering,
        }
    )
    a = run_import(docx).doc
    b = round_trip(a)
    p = paras(b)[0]
    assert p.style.list is not None
    list_id = p.style.list.list_id
    lst = (b.lists or {}).get(list_id)
    assert lst is not None
    assert lst.levels[0].format == "decimal"


def test_preserves_a_list_on_a_paragraph_inside_a_table_cell() -> None:
    r"""
    "preserves a list on a paragraph INSIDE a table cell"
    """
    numbering = (
        '<?xml version="1.0"?><w:numbering '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:abstractNum w:abstractNumId="0"><w:lvl w:ilvl="0"><w:start w:val="1"/>'
        '<w:numFmt w:val="decimal"/><w:lvlText w:val="%1."/></w:lvl></w:abstractNum>'
        '<w:num w:numId="3"><w:abstractNumId w:val="0"/></w:num></w:numbering>'
    )
    docx = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                "<w:tbl><w:tblGrid><w:gridCol w:w=\"6000\"/></w:tblGrid>"
                '<w:tr><w:tc><w:p><w:pPr><w:numPr><w:ilvl w:val="0"/>'
                '<w:numId w:val="3"/></w:numPr></w:pPr><w:r><w:t>cell item</w:t></w:r>'
                "</w:p></w:tc></w:tr></w:tbl>"
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId1", type=REL_TYPES.numbering, target="numbering.xml")]
            ),
            "word/numbering.xml": numbering,
        }
    )
    a = run_import(docx).doc
    cell_para_a = tables(a)[0].rows[0].cells[0].blocks[0]
    flag_a = isinstance(cell_para_a, Paragraph) and cell_para_a.style.list
    assert flag_a is not None  # imported onto the cell paragraph
    b = round_trip(a)
    cell_para_b = tables(b)[0].rows[0].cells[0].blocks[0]
    flag_b = isinstance(cell_para_b, Paragraph) and cell_para_b.style.list
    assert flag_b is not None  # and survives export → re-import
    assert isinstance(cell_para_b, Paragraph)
    assert cell_para_b.style.list is not None
    list_id = cell_para_b.style.list.list_id
    lst = (b.lists or {}).get(list_id)
    assert lst is not None
    assert lst.levels[0].format == "decimal"
    assert cell_text(cell_para_b) == "cell item"


def test_preserves_per_section_page_geometry() -> None:
    r"""
    "preserves per-section page geometry"
    """
    # A4 (11906 x 16838 twips) body section.
    a = run_import(
        simple_docx(
            "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
            '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
            '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
        )
    ).doc
    b = round_trip(a)
    assert b.section.page_width_px == _near(a.section.page_width_px, 0)
    assert b.section.page_height_px == _near(a.section.page_height_px, 0)


def test_round_trips_header_footer_band_distances_not_clobbered_to_720() -> None:
    r"""
    "round-trips header/footer band distances (w:header/w:footer not clobbered
    to 720)"
    """
    # Regression: the writer hardcoded w:header/w:footer="720", dropping real distances.
    a = run_import(
        simple_docx(
            "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
            '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
            '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"'
            ' w:header="1080" w:footer="900"/></w:sectPr>'
        )
    ).doc
    assert a.section.header_distance_px == _near(72, 0)  # 1080 twips
    assert a.section.footer_distance_px == _near(60, 0)  # 900 twips
    b = round_trip(a)
    assert b.section.header_distance_px == _near(72, 0)
    assert b.section.footer_distance_px == _near(60, 0)


def test_round_trips_landscape_orientation_emits_worient_keeps_w_gt_h() -> None:
    r"""
    "round-trips landscape orientation (emits w:orient, keeps w > h)"
    """
    a = run_import(
        simple_docx(
            "<w:p><w:r><w:t>x</w:t></w:r></w:p>"
            '<w:sectPr><w:pgSz w:w="15840" w:h="12240" w:orient="landscape"/></w:sectPr>'
        )
    ).doc
    assert a.section.page_width_px > a.section.page_height_px
    assert 'w:orient="landscape"' in exported_document_xml(a)
    b = round_trip(a)
    assert b.section.page_width_px == _near(a.section.page_width_px, 0)
    assert b.section.page_height_px == _near(a.section.page_height_px, 0)
    assert b.section.page_width_px > b.section.page_height_px


def test_round_trips_column_separator_and_per_column_widths() -> None:
    r"""
    "round-trips column separator + per-column widths (w:sep, w:col)"
    """
    a = run_import(
        simple_docx(
            "<w:p><w:r><w:t>x</w:t></w:r></w:p><w:sectPr>"
            '<w:cols w:num="2" w:sep="1" w:equalWidth="0">'
            '<w:col w:w="3000" w:space="240"/><w:col w:w="4000"/></w:cols></w:sectPr>'
        )
    ).doc
    assert a.section.columns is not None
    assert a.section.columns.sep is True
    assert a.section.columns.cols is not None
    assert len(a.section.columns.cols) == 2
    b = round_trip(a)
    assert b.section.columns is not None
    assert b.section.columns.count == 2
    assert b.section.columns.sep is True
    assert b.section.columns.cols is not None
    assert len(b.section.columns.cols) == 2
    assert b.section.columns.cols[0].width_px == _near(200, 0)  # 3000 twips
    assert b.section.columns.cols[1].width_px == _near(266.67, 0)  # 4000 twips


def test_round_trips_page_color_wbackground() -> None:
    r"""
    "round-trips page color (w:background)"
    """
    a = run_import(simple_docx("<w:p><w:r><w:t>x</w:t></w:r></w:p>")).doc
    a = replace(a, section=replace(a.section, page_color_hex="#ffcc00"))
    assert "w:background" in exported_document_xml(a)
    b = round_trip(a)
    assert b.section.page_color_hex is not None
    assert b.section.page_color_hex.lower() == "#ffcc00"


def test_round_trips_page_borders_wpgborders() -> None:
    r"""
    "round-trips page borders (w:pgBorders)"
    """
    a = run_import(simple_docx("<w:p><w:r><w:t>x</w:t></w:r></w:p>")).doc
    edge = PageBorderEdge(style="single", width_px=2, color="#ff0000")
    a = replace(
        a,
        section=replace(
            a.section,
            page_borders=PageBorders(
                offset_from="page", top=edge, right=edge, bottom=edge, left=edge
            ),
        ),
    )
    b = round_trip(a)
    pb = b.section.page_borders
    assert pb is not None
    assert pb.offset_from == "page"
    assert pb.top is not None
    assert pb.top.style == "single"
    assert pb.top.color.lower() == "#ff0000"
    assert pb.top.width_px == _near(2, 1)


def test_preserves_external_and_in_document_hyperlinks() -> None:
    r"""
    "preserves external and in-document hyperlinks"
    """
    docx = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                '<w:p><w:hyperlink r:id="rId9"><w:r><w:t>ext</w:t></w:r></w:hyperlink></w:p>'
                '<w:p><w:hyperlink w:anchor="mark"><w:r><w:t>jump</w:t></w:r>'
                "</w:hyperlink></w:p>"
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [
                    RelSpec(
                        id="rId9",
                        type=REL_TYPES.hyperlink,
                        target="https://example.com/",
                        external=True,
                    )
                ]
            ),
        }
    )
    b = round_trip(run_import(docx).doc)
    assert paras(b)[0].runs[0].style.link == "https://example.com/"
    assert paras(b)[1].runs[0].style.link == "#mark"


def test_preserves_footnotes() -> None:
    r"""
    "preserves footnotes"
    """
    footnotes = (
        '<?xml version="1.0"?><w:footnotes '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:footnote w:id="2"><w:p><w:r><w:t>the note</w:t></w:r></w:p></w:footnote>'
        "</w:footnotes>"
    )
    docx = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                "<w:p><w:r><w:t>body</w:t></w:r>"
                '<w:r><w:footnoteReference w:id="2"/></w:r></w:p>'
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId1", type=REL_TYPES.footnotes, target="footnotes.xml")]
            ),
            "word/footnotes.xml": footnotes,
        }
    )
    a = run_import(docx).doc
    b = round_trip(a)
    ref_run = next((r for r in paras(b)[0].runs if r.style.footnote_ref), None)
    assert ref_run is not None
    note_id = ref_run.style.footnote_ref
    assert note_id is not None
    entries = (b.footnotes or {}).get(note_id)
    got = text(entries[0]) if entries else None
    assert got == "the note"


def test_preserves_endnotes() -> None:
    r"""
    "preserves endnotes"
    """
    endnotes = (
        '<?xml version="1.0"?><w:endnotes '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:endnote w:id="2"><w:p><w:r><w:t>the endnote</w:t></w:r></w:p></w:endnote>'
        "</w:endnotes>"
    )
    docx = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                "<w:p><w:r><w:t>body</w:t></w:r>"
                '<w:r><w:endnoteReference w:id="2"/></w:r></w:p>'
            ),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId1", type=REL_TYPES.endnotes, target="endnotes.xml")]
            ),
            "word/endnotes.xml": endnotes,
        }
    )
    a = run_import(docx).doc
    b = round_trip(a)
    ref_run = next((r for r in paras(b)[0].runs if r.style.endnote_ref), None)
    assert ref_run is not None
    note_id = ref_run.style.endnote_ref
    assert note_id is not None
    entries = (b.endnotes or {}).get(note_id)
    got = text(entries[0]) if entries else None
    assert got == "the endnote"


def test_preserves_an_embedded_image_through_a_supplied_bytes_map() -> None:
    r"""
    "preserves an embedded image through a supplied bytes map"
    """
    # 1x1 PNG.
    doc = Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        ),
        blocks=(
            ImageBlock(
                id="img1",
                revision=0,
                src="sw-image:fake",
                width_px=96,
                height_px=96,
                align="center",
            ),
        ),
    )
    result = write_docx(doc, {"sw-image:fake": PNG_1PX})
    assert not any(w.code == "image-unresolved" for w in result.warnings)  # find → None
    b = run_import(result.bytes).doc
    img = next((bl for bl in b.blocks if bl.kind == "image"), None)
    assert img is not None
    assert isinstance(img, ImageBlock)
    assert img.width_px == _near(96, 0)


def test_round_trips_a_behind_text_anchored_wrapnone_background_image_as_wpanchor() -> None:
    r"""
    "round-trips a behind-text anchored (wrapNone) background image as wp:anchor"
    """
    char = CharStyle(
        font_family="Georgia",
        font_size_px=16,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000",
    )
    para_style = ParaStyle(
        align="left",
        line_height=1.2,
        space_before_px=0,
        space_after_px=0,
        indent_first_line_px=0,
        indent_left_px=0,
    )
    doc = Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        ),
        blocks=(
            ImageBlock(
                id="bg",
                revision=0,
                src="sw-image:fake",
                width_px=816,
                height_px=1056,
                align="left",
                anchor=ImageAnchor(
                    behind=True,
                    offset_x_px=-98,
                    offset_y_px=-238,
                    rel_from_h="margin",
                    rel_from_v="paragraph",
                    decorative=True,
                    z=42,
                ),
            ),
            Paragraph(
                id="p1",
                revision=0,
                runs=(Run(text="PARTY INVITATION", style=char),),
                style=para_style,
            ),
        ),
    )
    result = write_docx(doc, {"sw-image:fake": PNG_1PX})
    # Exported as a floating anchor, not inline.
    with zipfile.ZipFile(io.BytesIO(result.bytes)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
    assert "wp:anchor" in xml
    assert 'behindDoc="1"' in xml
    assert "wp:wrapNone" in xml
    assert "wp:inline" not in xml
    # Re-import keeps the anchor + the body text.
    b = run_import(result.bytes).doc
    img = next((bl for bl in b.blocks if bl.kind == "image"), None)
    assert isinstance(img, ImageBlock)
    anchor = img.anchor
    assert anchor is not None
    assert anchor.behind is True
    assert anchor.offset_x_px == _near(-98, 0)
    assert anchor.offset_y_px == _near(-238, 0)
    assert anchor.rel_from_h == "margin"
    assert anchor.rel_from_v == "paragraph"
    assert anchor.z == 42  # relativeHeight round-trips the stacking order
    assert img.wrap is None
    assert any(bl.kind == "paragraph" for bl in b.blocks) is True


def test_preserves_bookmarks() -> None:
    r"""
    "preserves bookmarks"
    """
    docx = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(
                '<w:bookmarkStart w:id="1" w:name="target"/>'
                "<w:p><w:r><w:t>anchored</w:t></w:r></w:p>"
                '<w:bookmarkEnd w:id="1"/>'
            ),
        }
    )
    a = run_import(docx).doc
    b = round_trip(a)
    assert "target" in (b.bookmarks or {})  # bookmarks default to empty


def test_round_trips_a_bookmarks_character_range_start_and_end_offsets() -> None:
    r"""
    "round-trips a bookmark's character range (start and end offsets)"
    """
    a = run_import(
        simple_docx(
            '<w:p><w:bookmarkStart w:id="3" w:name="bm"/><w:r><w:t>hello world</w:t>'
            '</w:r><w:bookmarkEnd w:id="3"/></w:p>'
        )
    ).doc
    ra = (a.bookmarks or {})["bm"]
    assert ra.start.offset == 0
    assert ra.end.offset == 11  # after "hello world"
    assert ra.start.block_id == paras(a)[0].id
    b = round_trip(a)
    rb = (b.bookmarks or {})["bm"]
    assert rb.start.offset == 0
    assert rb.end.offset == 11
    assert rb.start.block_id == paras(b)[0].id


def test_round_trips_an_imported_toc_field_as_a_live_field_with_the_preserved_instruction() -> None:
    r"""
    "round-trips an imported TOC field as a LIVE field with the preserved
    instruction"
    """
    # A real OOXML TOC: outer TOC field wrapping HYPERLINK+PAGEREF entries, with the
    # headings carrying _Toc bookmarks. Import flattens+marks the entries; export
    # must re-emit a live TOC field with the SAME instruction (not a hardcoded one).

    def entry(anchor: str, label: str, page: str) -> str:
        return (
            f'<w:hyperlink w:anchor="{anchor}"><w:r><w:t>{label}</w:t></w:r>'
            "<w:r><w:tab/></w:r>"
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r><w:instrText xml:space="preserve"> PAGEREF {anchor} \\h </w:instrText>'
            "</w:r>"
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            f"<w:r><w:t>{page}</w:t></w:r>"
            '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
            "</w:hyperlink>"
        )

    def head(anchor: str, label: str) -> str:
        bm_id = re.sub(r"\D", "", anchor)
        return (
            '<w:p><w:pPr><w:pStyle w:val="Heading1"/></w:pPr>'
            f'<w:bookmarkStart w:id="{bm_id}" w:name="{anchor}"/>'
            f"<w:r><w:t>{label}</w:t></w:r>"
            f'<w:bookmarkEnd w:id="{bm_id}"/></w:p>'
        )

    body = (
        '<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> TOC \\o "1-5" \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        + entry("_Toc1", "Chapter One", "3")
        + "</w:p>"
        + "<w:p>"
        + entry("_Toc2", "Chapter Two", "5")
        + '<w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        + head("_Toc1", "Chapter One")
        + head("_Toc2", "Chapter Two")
    )

    a = run_import(simple_docx(body)).doc
    assert a.toc_instruction is not None
    assert 'TOC \\o "1-5"' in a.toc_instruction  # captured verbatim
    marked = [x for x in a.blocks if isinstance(x, Paragraph) and x.style.toc_entry]
    assert len(marked) == 2  # marked

    xml = exported_document_xml(a)
    assert 'TOC \\o "1-5"' in xml  # preserved instruction re-emitted (not default \z \u)
    assert "PAGEREF _Toc1" in xml  # live field, not flattened text
    assert 'w:anchor="_Toc1"' in xml  # \h hyperlink


def test_tags_a_toc_entrys_runs_with_its_target_anchor_nested_hyperlink_pageref() -> None:
    r"""
    "tags a TOC entry's runs with its target anchor (nested HYPERLINK + PAGEREF)"
    """
    # OOXML writes a TOC entry as a HYPERLINK field wrapping the label and a nested
    # PAGEREF field for the page number - neither is a w:hyperlink element. The
    # importer must still surface the "_Toc1" target as an in-document link so
    # "recalculate TOC" can map the entry to its heading.
    entry = (
        "<w:p>"
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> HYPERLINK \\l "_Toc1" </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>Chapter One</w:t></w:r><w:r><w:tab/></w:r>"
        '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
        '<w:r><w:instrText xml:space="preserve"> PAGEREF _Toc1 \\h </w:instrText></w:r>'
        '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        "<w:r><w:t>7</w:t></w:r>"
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        "</w:p>"
    )
    a = run_import(simple_docx(entry)).doc
    p = paras(a)[0]
    assert text(p) == "Chapter One\t7"
    assert any(r.style.link == "#_Toc1" for r in p.runs) is True
    # Survives a round-trip (links re-emit as w:hyperlink w:anchor).
    b = round_trip(a)
    assert any(r.style.link == "#_Toc1" for r in paras(b)[0].runs) is True


def test_emits_footer_page_pages_as_live_page_numpages_fields_body_tokens_stay_literal() -> None:
    r"""
    "emits footer {page}/{pages} as live PAGE/NUMPAGES fields (body tokens stay
    literal)"
    """
    char = CharStyle(
        font_family="Georgia",
        font_size_px=16,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000",
    )
    para_style = ParaStyle(
        align="left",
        line_height=1.2,
        space_before_px=0,
        space_after_px=0,
        indent_first_line_px=0,
        indent_left_px=0,
    )
    footer_para = Paragraph(
        id="f1",
        revision=0,
        runs=(Run(text="Page {page} of {pages}", style=char),),
        style=para_style,
    )
    body_para = Paragraph(
        id="p1",
        revision=0,
        runs=(Run(text="body {page}", style=char),),
        style=para_style,
    )
    doc = Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
            footer=(footer_para,),
        ),
        blocks=(body_para,),
    )
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        names = zf.namelist()
        footer_name = next(
            (n for n in names if re.fullmatch(r"word/footer\d+\.xml", n)), None
        )
        assert footer_name is not None
        footer_xml = zf.read(footer_name).decode("utf-8")
        body_xml = zf.read("word/document.xml").decode("utf-8")

    # Footer tokens -> live fields.
    assert "PAGE \\* MERGEFORMAT" in footer_xml
    assert "NUMPAGES \\* MERGEFORMAT" in footer_xml

    # Body tokens stay literal text (symmetric with import, which only tokenizes bands).
    assert "w:fldSimple" not in body_xml
    assert "body {page}" in body_xml

    # The footer re-imports with the tokens intact, so layout still substitutes per page.
    b = run_import(write_docx(doc).bytes).doc
    footer_text = "".join(
        text(bl) for bl in (b.section.footer or []) if isinstance(bl, Paragraph)
    )
    assert footer_text == "Page {page} of {pages}"


def test_round_trips_hidden_text_wvanish_instead_of_dropping_it() -> None:
    r"""
    "round-trips hidden text (w:vanish) instead of dropping it"
    """
    a = run_import(
        simple_docx(
            '<w:p><w:r><w:rPr><w:vanish/></w:rPr><w:t>secret</w:t></w:r>'
            "<w:r><w:t>shown</w:t></w:r></w:p>"
        )
    ).doc
    # exporter must emit w:vanish for the hidden run
    assert "<w:vanish" in exported_document_xml(a)
    b = round_trip(a)
    p = paras(b)[0]
    secret = next(r for r in p.runs if r.text == "secret")
    assert secret.style.hidden is True
    shown = next(r for r in p.runs if r.text == "shown")
    assert shown.style.hidden is None


def test_produces_an_archive_the_importer_reads_without_error() -> None:
    r"""
    "produces an archive the importer reads without error"
    """
    a = run_import(simple_docx("<w:p><w:r><w:t>hello</w:t></w:r></w:p>")).doc
    result = write_docx(a)
    data = result.bytes
    # PK zip magic
    assert data[0] == 0x50
    assert data[1] == 0x4B
    assert result.warnings == ()  
    assert len(paras(run_import(data).doc)) > 0


def test_streams_document_xml_to_a_path_without_changing_the_archive(
    tmp_path: Path,
) -> None:
    """The disk writer must be byte-identical to the in-memory writer.

    ``write_docx_to_path`` streams ``word/document.xml`` into the zip entry so
    a huge document never exists as one Python string plus an in-memory zip.
    The archive still has to be exactly what the old writer produced, including
    the header/footer parts that ``add_band`` mints while the body streams.
    """
    a = run_import(simple_docx("<w:p><w:r><w:t>hello</w:t></w:r></w:p>")).doc
    body_para = paras(a)[0]
    footer = Paragraph(
        id="footer",
        revision=0,
        runs=(Run(text="Page {page} of {pages}", style=body_para.runs[0].style),),
        style=body_para.style,
    )
    a = replace(a, section=replace(a.section, footer=(footer,)))

    memory = write_docx(a)
    path = tmp_path / "streamed.docx"
    disk = write_docx_to_path(a, path)

    assert disk.path == str(path)
    assert disk.bytes_written == path.stat().st_size
    assert disk.warnings == ()

    with (
        zipfile.ZipFile(io.BytesIO(memory.bytes)) as mem_zip,
        zipfile.ZipFile(path) as disk_zip,
    ):
        assert set(disk_zip.namelist()) == set(mem_zip.namelist())
        for name in mem_zip.namelist():
            assert disk_zip.read(name) == mem_zip.read(name), name
        assert any(
            re.fullmatch(r"word/footer\d+\.xml", name)
            for name in disk_zip.namelist()
        )

    b = run_import(path.read_bytes()).doc
    assert text(paras(b)[0]) == "hello"
    footer_text = "".join(
        text(block) for block in (b.section.footer or ()) if isinstance(block, Paragraph)
    )
    assert footer_text == "Page {page} of {pages}"


def test_run_export_to_path_matches_the_in_memory_export(tmp_path: Path) -> None:
    """The UI save path must produce the same archive as the old exporter."""
    a = run_import(simple_docx("<w:p><w:r><w:t>hello</w:t></w:r></w:p>")).doc
    memory = run_export(a, "docx")
    path = tmp_path / "exported.docx"
    disk = run_export_to_path(a, "docx", path)

    assert disk.path == str(path)
    assert disk.bytes_written == path.stat().st_size
    with (
        zipfile.ZipFile(io.BytesIO(memory.bytes)) as mem_zip,
        zipfile.ZipFile(path) as disk_zip,
    ):
        assert set(disk_zip.namelist()) == set(mem_zip.namelist())
        for name in mem_zip.namelist():
            assert disk_zip.read(name) == mem_zip.read(name), name

    with pytest.raises(ValueError, match="DOCX and DOCM only"):
        run_export_to_path(a, "pdf", path)
