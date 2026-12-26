# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the native OpenDocument Text package importer."""

from __future__ import annotations

import base64
import hashlib
import io
import zipfile

import pytest
from docx_fixture import PNG_1PX
from unified_libs.math.mathml.to_latex import math_to_latex

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.odt import run_odt_import
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.metrics import char_style_to_font, swap_measure_context
from solidwriting.model.document import (
    SOFT_LINE_BREAK,
    CellBorder,
    EquationBlock,
    ImageAnchor,
    ImageBlock,
    ParaBorders,
    Paragraph,
    ParaListRef,
    RowHeight,
    RowProps,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    TableBlock,
    TablePreferredWidth,
)

_MIMETYPE = "application/vnd.oasis.opendocument.text"
_OFFICE_NS = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
_TEXT_NS = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_STYLE_NS = "urn:oasis:names:tc:opendocument:xmlns:style:1.0"
_FO_NS = "urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0"
_TABLE_NS = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_DRAW_NS = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
_XLINK_NS = "http://www.w3.org/1999/xlink"
_SVG_NS = "urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0"


def _odt_package(
    content: str,
    styles: str | None = None,
    parts: dict[str, bytes] | None = None,
) -> bytes:
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(
            "mimetype", _MIMETYPE, compress_type=zipfile.ZIP_STORED
        )
        archive.writestr("content.xml", content)
        if styles is not None:
            archive.writestr("styles.xml", styles)
        for path, data in (parts or {}).items():
            archive.writestr(path, data)
    return stream.getvalue()


def _content(body: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<office:document-content xmlns:office="{_OFFICE_NS}" '
        f'xmlns:text="{_TEXT_NS}" xmlns:style="{_STYLE_NS}" '
        f'xmlns:fo="{_FO_NS}" xmlns:table="{_TABLE_NS}" '
        f'xmlns:draw="{_DRAW_NS}" xmlns:xlink="{_XLINK_NS}" '
        f'xmlns:svg="{_SVG_NS}">'
        f"<office:body><office:text>{body}</office:text></office:body>"
        "</office:document-content>"
    )


def _styles(body: str) -> str:
    # Deliberately use aliases different from content.xml. Style properties
    # must be resolved by namespace URI, not by part-local prefix spelling.
    office_ns = _OFFICE_NS
    style_ns = _STYLE_NS
    fo_ns = _FO_NS
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<o:document-styles xmlns:o="{office_ns}" '
        f'xmlns:s="{style_ns}" xmlns:f="{fo_ns}" '
        f'xmlns:d="{_DRAW_NS}" xmlns:svg="{_SVG_NS}" '
        f'xmlns:text="{_TEXT_NS}">'
        f"{body}</o:document-styles>"
    )


def _list_styles(body: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f'<o:document-styles xmlns:o="{_OFFICE_NS}" '
        f'xmlns:s="{_STYLE_NS}" xmlns:f="{_FO_NS}" xmlns:t="{_TEXT_NS}">'
        f"{body}</o:document-styles>"
    )


def test_odt_import_maps_text_and_basic_formatting() -> None:
    content = _content(
        '<text:p text:style-name="Body">Hello '
        '<text:span text:style-name="Strong">Ωmega</text:span>'
        '<text:s text:c="2"/></text:p>'
        '<text:h text:outline-level="2">Heading</text:h>'
    )
    styles = _styles(
        '<o:styles>'
        '<s:style s:name="Strong" s:family="text">'
        '<s:text-properties f:font-weight="bold" f:font-size="18pt"/>'
        "</s:style>"
        '<s:style s:name="Body" s:family="paragraph">'
        '<s:paragraph-properties f:text-align="center" f:margin-top="2mm"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    paragraph = result.doc.blocks[0]
    heading = result.doc.blocks[1]
    assert isinstance(paragraph, Paragraph)
    assert isinstance(heading, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == "Hello Ωmega  "
    assert next(run for run in paragraph.runs if run.text == "Ωmega").style.bold
    assert (
        next(run for run in paragraph.runs if run.text == "Ωmega").style.font_size_px
        == 24
    )
    assert paragraph.style.align == "center"
    assert paragraph.style.space_before_px == pytest.approx(2 * 96 / 25.4)
    assert heading.style.outline_level == 1
    assert result.warnings == ()


def test_odt_import_uses_additive_paragraph_spacing() -> None:
    content = _content(
        '<text:p text:style-name="First">FIRST</text:p>'
        '<text:p text:style-name="Second">SECOND</text:p>'
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="First" s:family="paragraph">'
        '<s:paragraph-properties f:line-height="125%" '
        'f:margin-bottom="0.318cm"/>'
        "</s:style>"
        '<s:style s:name="Second" s:family="paragraph">'
        '<s:paragraph-properties f:line-height="115%" '
        'f:margin-top="0.212cm"/>'
        "</s:style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    assert result.doc.compat_do_not_use_html_paragraph_auto_spacing is True
    placed = create_layout_engine().layout(result.doc).pages[0].blocks
    first, second = placed
    margin_px = (0.318 + 0.212) * 96 / 2.54
    assert second.y == pytest.approx(
        first.y + first.lines[0].height + margin_px
    )


def test_odt_import_maps_footnote_and_endnote_bodies() -> None:
    content = _content(
        "<text:p>Text "
        '<text:note text:id="f1" text:note-class="footnote">'
        "<text:note-citation>1</text:note-citation><text:note-body>"
        "<text:p>Footnote body</text:p><text:p>Second paragraph</text:p>"
        "</text:note-body></text:note>"
        " and "
        '<text:note text:id="e1" text:note-class="endnote">'
        "<text:note-citation>2</text:note-citation><text:note-body>"
        "<text:p>Endnote body</text:p>"
        "</text:note-body></text:note>.</text:p>"
    )

    result = run_odt_import(_odt_package(content))

    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == "Text 1 and 2."
    footnote = next(run for run in paragraph.runs if run.style.footnote_ref)
    endnote = next(run for run in paragraph.runs if run.style.endnote_ref)
    assert footnote.style.footnote_ref == "fnf1"
    assert endnote.style.endnote_ref == "ene1"
    assert footnote.style.vertical_align == endnote.style.vertical_align == "super"
    assert result.doc.footnotes is not None
    assert result.doc.endnotes is not None
    assert [
        "".join(run.text for run in note.runs)
        for note in result.doc.footnotes[footnote.style.footnote_ref]
    ] == ["Footnote body", "Second paragraph"]
    assert [
        "".join(run.text for run in note.runs)
        for note in result.doc.endnotes[endnote.style.endnote_ref]
    ] == ["Endnote body"]
    assert result.warnings == ()


def test_odt_import_maps_paragraph_break_controls() -> None:
    content = _content(
        '<text:p text:style-name="PageBreak">page</text:p>'
        '<text:p text:style-name="ColumnBreak">column</text:p>'
        '<text:p text:style-name="Keep">keep</text:p>'
        '<text:p text:style-name="AllowSplit">split</text:p>'
        '<text:p text:style-name="Unsupported">unsupported</text:p>'
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="PageBreak" s:family="paragraph">'
        '<s:paragraph-properties f:break-before="page"/></s:style>'
        '<s:style s:name="ColumnBreak" s:family="paragraph">'
        '<s:paragraph-properties f:break-before="column"/></s:style>'
        '<s:style s:name="Keep" s:family="paragraph">'
        '<s:paragraph-properties f:keep-together="always"/></s:style>'
        '<s:style s:name="AllowSplit" s:family="paragraph">'
        '<s:paragraph-properties f:keep-together="auto"/></s:style>'
        '<s:style s:name="Unsupported" s:family="paragraph">'
        '<s:paragraph-properties f:break-before="odd-page" '
        'f:keep-together="3"/></s:style>'
        "</o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    paragraphs = [block for block in result.doc.blocks if isinstance(block, Paragraph)]
    assert paragraphs[0].style.page_break_before is True
    assert paragraphs[0].style.column_break_before is None
    assert paragraphs[1].style.page_break_before is None
    assert paragraphs[1].style.column_break_before is True
    assert paragraphs[2].style.keep_lines_together is True
    assert paragraphs[3].style.keep_lines_together is False
    assert paragraphs[4].style.page_break_before is None
    assert paragraphs[4].style.column_break_before is None
    assert paragraphs[4].style.keep_lines_together is None
    assert {warning.code for warning in result.warnings} == {
        "odt-paragraph-break-unsupported",
        "odt-paragraph-keep-unsupported",
    }


def test_odt_import_maps_inline_line_break_to_soft_break() -> None:
    result = run_odt_import(
        _odt_package(_content("<text:p>before<text:line-break/>after</text:p>"))
    )

    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == (
        f"before{SOFT_LINE_BREAK}after"
    )
    assert result.warnings == ()


def test_odt_import_maps_single_level_bullet_and_number_lists() -> None:
    content = _content(
        '<text:list text:style-name="Bullets">'
        "<text:list-item><text:p>Bullet one</text:p></text:list-item>"
        "<text:list-item><text:p>Bullet two</text:p></text:list-item>"
        "</text:list>"
        '<text:list text:style-name="Numbers">'
        "<text:list-item><text:p>Number one</text:p></text:list-item>"
        "<text:list-item><text:p>Number two</text:p></text:list-item>"
        "</text:list>"
    )
    styles = _list_styles(
        "<o:automatic-styles>"
        '<t:list-style s:name="Bullets">'
        '<t:list-level-style-bullet t:level="1" t:bullet-char="◦">'
        '<s:list-level-properties t:space-before="30pt" '
        't:min-label-width="12pt"/>'
        "</t:list-level-style-bullet>"
        "</t:list-style>"
        '<t:list-style s:name="Numbers">'
        '<t:list-level-style-number t:level="1" s:num-format="1" '
        's:num-prefix="(" s:num-suffix=")" t:start-value="3">'
        "</t:list-level-style-number>"
        "</t:list-style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    paragraphs = [block for block in result.doc.blocks if isinstance(block, Paragraph)]
    assert [paragraph.runs[0].text for paragraph in paragraphs] == [
        "Bullet one",
        "Bullet two",
        "Number one",
        "Number two",
    ]
    bullet_refs = [paragraph.style.list for paragraph in paragraphs[:2]]
    number_refs = [paragraph.style.list for paragraph in paragraphs[2:]]
    assert all(isinstance(ref, ParaListRef) for ref in bullet_refs + number_refs)
    assert bullet_refs[0] == bullet_refs[1]
    assert number_refs[0] == number_refs[1]
    assert bullet_refs[0] is not None and number_refs[0] is not None
    assert bullet_refs[0].list_id != number_refs[0].list_id
    assert result.doc.lists is not None
    bullet_level = result.doc.lists[bullet_refs[0].list_id].levels[0]
    number_level = result.doc.lists[number_refs[0].list_id].levels[0]
    assert bullet_level.bullet_char == "◦"
    assert bullet_level.indent_left_px == pytest.approx(30 * 96 / 72)
    assert bullet_level.hanging_px == pytest.approx(12 * 96 / 72)
    assert number_level.format == "decimal"
    assert number_level.text == "(%1)"
    assert number_level.start == 3
    assert result.warnings == ()


def test_odt_import_warns_and_flattens_nested_lists() -> None:
    content = _content(
        '<text:list text:style-name="Bullets">'
        "<text:list-item><text:p>Outer</text:p>"
        '<text:list text:style-name="Bullets">'
        "<text:list-item><text:p>Inner</text:p></text:list-item>"
        "</text:list></text:list-item></text:list>"
    )
    styles = _list_styles(
        "<o:automatic-styles>"
        '<t:list-style s:name="Bullets">'
        '<t:list-level-style-bullet t:level="1" t:bullet-char="•"/>'
        "</t:list-style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    paragraphs = [block for block in result.doc.blocks if isinstance(block, Paragraph)]
    assert [paragraph.runs[0].text for paragraph in paragraphs] == ["Outer", "Inner"]
    assert paragraphs[0].style.list is not None
    assert paragraphs[0].style.list.level == 0
    assert paragraphs[1].style.list is not None
    assert paragraphs[1].style.list.level == 1
    assert result.warnings == ()


def test_odt_import_maps_tables_and_page_dimensions() -> None:
    content = _content(
        "<table:table>"
        '<table:table-row table:number-rows-repeated="2">'
        '<table:table-cell table:number-columns-repeated="2">'
        "<text:p>cell</text:p>"
        "</table:table-cell>"
        "</table:table-row>"
        "</table:table>"
    )
    styles = _styles(
        '<o:automatic-styles>'
        '<s:page-layout s:name="Layout">'
        '<s:page-layout-properties f:page-width="21cm" f:page-height="29.7cm" '
        'f:margin-top="0cm" f:margin-right="1cm" f:margin-bottom="2cm" '
        'f:margin-left="3cm"/>'
        '<s:header-footer-properties f:margin-bottom="0.8cm" '
        'f:margin-top="0.7cm"/>'
        "</s:page-layout>"
        "</o:automatic-styles>"
        '<o:master-styles><s:master-page s:name="Standard" '
        's:page-layout-name="Layout"/></o:master-styles>'
    )

    result = run_odt_import(_odt_package(content, styles))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert len(table.rows) == 2
    assert all(len(row.cells) == 2 for row in table.rows)
    assert len({cell.id for row in table.rows for cell in row.cells}) == 4
    paragraph_ids = {
        block.id
        for row in table.rows
        for cell in row.cells
        for block in cell.blocks
    }
    assert len(paragraph_ids) == 4
    assert result.doc.section.page_width_px == pytest.approx(21 * 96 / 2.54)
    assert result.doc.section.page_height_px == pytest.approx(29.7 * 96 / 2.54)
    assert result.doc.section.margin_px.top == 0
    assert result.doc.section.margin_px.left == pytest.approx(3 * 96 / 2.54)
    assert result.doc.section.header_distance_px == pytest.approx(0.8 * 96 / 2.54)
    assert result.doc.section.footer_distance_px == pytest.approx(0.7 * 96 / 2.54)


def test_odt_import_preserves_repeated_table_header_rows() -> None:
    content = _content(
        "<table:table>"
        "<table:table-header-rows>"
        "<table:table-row>"
        "<table:table-cell><text:p>Header A</text:p></table:table-cell>"
        "<table:table-cell><text:p>Header B</text:p></table:table-cell>"
        "</table:table-row>"
        "</table:table-header-rows>"
        "<table:table-row>"
        "<table:table-cell><text:p>Body A</text:p></table:table-cell>"
        "<table:table-cell><text:p>Body B</text:p></table:table-cell>"
        "</table:table-row>"
        "</table:table>"
    )

    result = run_odt_import(_odt_package(content))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert len(table.rows) == 2
    assert table.rows[0].props == RowProps(repeat_header=True)
    assert table.rows[1].props is None
    assert result.warnings == ()


def test_odt_import_maps_libreoffice_page_layout_band_spacing() -> None:
    content = _content("<text:p>Body</text:p>")
    styles = _styles(
        '<o:automatic-styles><s:page-layout s:name="Layout">'
        '<s:page-layout-properties f:page-width="21cm" f:page-height="29.7cm" '
        'f:margin-top="0.9cm" f:margin-bottom="1.111cm"/>'
        '<s:header-style><s:header-footer-properties f:min-height="1.005cm" '
        'f:margin-bottom="0.905cm" s:dynamic-spacing="true"/></s:header-style>'
        '<s:footer-style><s:header-footer-properties f:min-height="1.217cm" '
        'f:margin-top="1.117cm" s:dynamic-spacing="true"/></s:footer-style>'
        "</s:page-layout></o:automatic-styles>"
        '<o:master-styles><s:master-page s:name="Standard" '
        's:page-layout-name="Layout"/></o:master-styles>'
    )

    result = run_odt_import(_odt_package(content, styles))

    assert result.doc.section.margin_px.top == pytest.approx(
        (0.9 + 1.005) * 96 / 2.54
    )
    assert result.doc.section.margin_px.bottom == pytest.approx(
        (1.111 + 1.217) * 96 / 2.54
    )
    assert result.doc.section.header_distance_px == pytest.approx(0.905 * 96 / 2.54)
    assert result.doc.section.footer_distance_px == pytest.approx(1.117 * 96 / 2.54)


def test_odt_import_preserves_merged_table_cells() -> None:
    content = _content(
        "<table:table>"
        "<table:table-row>"
        '<table:table-cell table:number-columns-spanned="2">'
        "<text:p>horizontal</text:p></table:table-cell>"
        "<table:covered-table-cell/>"
        '<table:table-cell table:number-rows-spanned="2">'
        "<text:p>vertical</text:p></table:table-cell>"
        "</table:table-row>"
        "<table:table-row>"
        "<table:table-cell><text:p>left</text:p></table:table-cell>"
        "<table:table-cell><text:p>middle</text:p></table:table-cell>"
        "<table:covered-table-cell/>"
        "<table:table-cell><text:p>right</text:p></table:table-cell>"
        "</table:table-row>"
        "</table:table>"
    )

    result = run_odt_import(_odt_package(content))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert len(table.rows) == 2
    assert [len(row.cells) for row in table.rows] == [2, 3]
    horizontal, vertical = table.rows[0].cells
    assert horizontal.col_span == 2
    assert vertical.row_span == 2
    assert [
        "".join(run.text for run in cell.blocks[0].runs)
        for cell in (*table.rows[0].cells, *table.rows[1].cells)
    ] == ["horizontal", "vertical", "left", "middle", "right"]
    assert result.warnings == ()


def test_odt_import_retains_rows_fully_covered_by_vertical_merges() -> None:
    content = _content(
        "<table:table>"
        "<table:table-row>"
        '<table:table-cell table:number-columns-spanned="2" '
        'table:number-rows-spanned="3"><text:p>merged</text:p></table:table-cell>'
        "<table:covered-table-cell/>"
        "</table:table-row>"
        "<table:table-row>"
        "<table:covered-table-cell/><table:covered-table-cell/>"
        "</table:table-row>"
        "<table:table-row>"
        "<table:covered-table-cell/><table:covered-table-cell/>"
        "</table:table-row>"
        "</table:table>"
    )

    result = run_odt_import(_odt_package(content))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert [len(row.cells) for row in table.rows] == [1, 0, 0]
    assert table.rows[0].cells[0].col_span == 2
    assert table.rows[0].cells[0].row_span == 3
    assert result.warnings == ()


def test_odt_import_maps_table_column_widths_and_row_heights() -> None:
    content = _content(
        '<table:table><table:table-column table:style-name="wide"/>'
        '<table:table-column table:style-name="narrow"/>'
        '<table:table-row table:style-name="minimum">'
        "<table:table-cell><text:p>A</text:p></table:table-cell>"
        "<table:table-cell><text:p>B</text:p></table:table-cell>"
        "</table:table-row></table:table>"
        '<table:table><table:table-column table:style-name="relative" '
        'table:number-columns-repeated="2"/>'
        "<table:table-row><table:table-cell><text:p>C</text:p></table:table-cell>"
        "<table:table-cell><text:p>D</text:p></table:table-cell>"
        "</table:table-row></table:table>"
        '<table:table><table:table-row table:style-name="exact">'
        "<table:table-cell><text:p>E</text:p></table:table-cell>"
        "</table:table-row></table:table>"
        '<table:table><table:table-column table:style-name="wide"/>'
        '<table:table-column table:style-name="relative"/>'
        "<table:table-row><table:table-cell><text:p>F</text:p></table:table-cell>"
        "<table:table-cell><text:p>G</text:p></table:table-cell>"
        "</table:table-row></table:table>"
    )
    styles = _styles(
        '<s:style s:name="wide" s:family="table-column">'
        '<s:table-column-properties s:column-width="2in"/>'
        "</s:style>"
        '<s:style s:name="narrow" s:family="table-column">'
        '<s:table-column-properties s:column-width="1in"/>'
        "</s:style>"
        '<s:style s:name="relative" s:family="table-column">'
        '<s:table-column-properties s:rel-column-width="3*"/>'
        "</s:style>"
        '<s:style s:name="minimum" s:family="table-row">'
        '<s:table-row-properties s:min-row-height="1.5in"/>'
        "</s:style>"
        '<s:style s:name="exact" s:family="table-row">'
        '<s:table-row-properties s:row-height="0.75in"/>'
        "</s:style>"
    )

    result = run_odt_import(_odt_package(content, styles))

    absolute, relative, exact, mixed = result.doc.blocks
    assert isinstance(absolute, TableBlock)
    assert absolute.col_fractions == pytest.approx((2 / 3, 1 / 3))
    assert absolute.rows[0].props is not None
    assert absolute.rows[0].props.height == RowHeight(144, "atLeast")
    assert isinstance(relative, TableBlock)
    assert relative.col_fractions == pytest.approx((0.5, 0.5))
    assert isinstance(exact, TableBlock)
    assert exact.rows[0].props is not None
    assert exact.rows[0].props.height == RowHeight(72, "exact")
    assert isinstance(mixed, TableBlock)
    assert mixed.col_fractions is None
    assert [warning.code for warning in result.warnings] == [
        "odt-table-column-width-unsupported"
    ]


def test_odt_import_maps_table_width_alignment_and_indent() -> None:
    content = _content(
        '<style:style style:name="absolute" style:family="table">'
        '<style:table-properties style:width="10.0069in" '
        'fo:margin-left="-0.0785in" table:align="left"/>'
        "</style:style>"
        '<style:style style:name="percentage" style:family="table">'
        '<style:table-properties style:width="80%" table:align="center"/>'
        "</style:style>"
        '<table:table table:style-name="absolute">'
        "<table:table-row><table:table-cell><text:p>A</text:p>"
        "</table:table-cell></table:table-row></table:table>"
        '<table:table table:style-name="percentage">'
        "<table:table-row><table:table-cell><text:p>B</text:p>"
        "</table:table-cell></table:table-row></table:table>"
    )

    result = run_odt_import(_odt_package(content))

    absolute, percentage = result.doc.blocks
    assert isinstance(absolute, TableBlock)
    assert absolute.preferred_width == TablePreferredWidth(
        "px",
        pytest.approx(10.0069 * 96),
    )
    assert absolute.align == "left"
    assert absolute.indent_px == pytest.approx(-0.0785 * 96)
    assert isinstance(percentage, TableBlock)
    assert percentage.preferred_width == TablePreferredWidth("pct", 80)
    assert percentage.align == "center"
    assert result.warnings == ()


def test_odt_import_maps_table_cell_style_properties() -> None:
    content = _content(
        '<table:table><table:table-row><table:table-cell '
        'table:style-name="Cell"><text:p>styled cell</text:p>'
        "</table:table-cell></table:table-row></table:table>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="Cell" s:family="table-cell">'
        '<s:table-cell-properties f:background-color="#ffeecc" '
        'f:border-top="0.75pt solid #123456" f:border-bottom="0.5pt dashed #abcdef" '
        'f:padding="2pt" f:padding-left="4pt" s:vertical-align="middle"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    cell = table.rows[0].cells[0]
    assert cell.shading == "#ffeecc"
    assert cell.margin is not None
    assert cell.margin.top == pytest.approx(2 * 96 / 72)
    assert cell.margin.right == pytest.approx(2 * 96 / 72)
    assert cell.margin.bottom == pytest.approx(2 * 96 / 72)
    assert cell.margin.left == pytest.approx(4 * 96 / 72)
    assert cell.v_align == "center"
    assert cell.borders is not None
    assert cell.borders.top == CellBorder("#123456", 1.0, "single")
    assert cell.borders.right is None
    assert cell.borders.bottom is not None
    assert cell.borders.bottom.color == "#abcdef"
    assert cell.borders.bottom.width_px == pytest.approx(2 / 3)
    assert cell.borders.bottom.style == "dashed"
    assert result.warnings == ()


def test_odt_import_maps_horizontal_and_vertical_cell_writing_modes() -> None:
    content = _content(
        "<table:table><table:table-row>"
        '<table:table-cell table:style-name="Horizontal"><text:p>normal</text:p>'
        "</table:table-cell>"
        '<table:table-cell table:style-name="Vertical"><text:p>vertical</text:p>'
        "</table:table-cell>"
        '<table:table-cell table:style-name="Unsupported"><text:p>other</text:p>'
        "</table:table-cell>"
        "</table:table-row></table:table>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="Horizontal" s:family="table-cell">'
        '<s:table-cell-properties s:writing-mode="lr-tb"/></s:style>'
        '<s:style s:name="Vertical" s:family="table-cell">'
        '<s:table-cell-properties s:writing-mode="tb-rl"/></s:style>'
        '<s:style s:name="Unsupported" s:family="table-cell">'
        '<s:table-cell-properties s:writing-mode="rl-tb"/></s:style>'
        "</o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert [cell.text_direction for cell in table.rows[0].cells] == [
        "lrTb",
        "tbRl",
        None,
    ]
    assert [warning.code for warning in result.warnings] == [
        "odt-table-cell-format-unsupported"
    ]


def test_odt_import_warns_for_unmodeled_double_border_line_widths() -> None:
    content = _content(
        "<table:table><table:table-row><table:table-cell "
        'table:style-name="DoubleBorder"><text:p>border</text:p>'
        "</table:table-cell></table:table-row></table:table>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="DoubleBorder" s:family="table-cell">'
        '<s:table-cell-properties f:border="9pt double #ffffff" '
        's:border-line-width="0.0347in 0.0347in 0.0556in"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    border = table.rows[0].cells[0].borders
    assert border is not None
    assert border.top == CellBorder("#ffffff", 12.0, "double")
    assert [warning.code for warning in result.warnings] == [
        "odt-table-cell-format-unsupported"
    ]


def test_odt_import_warns_for_unmodeled_vertical_glyph_orientation() -> None:
    content = _content(
        "<table:table><table:table-row><table:table-cell "
        'table:style-name="Vertical"><text:p>vertical</text:p>'
        "</table:table-cell></table:table-row></table:table>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="Vertical" s:family="table-cell">'
        '<s:table-cell-properties s:writing-mode="tb-rl" '
        's:glyph-orientation-vertical="0"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert table.rows[0].cells[0].text_direction == "tbRl"
    assert [warning.code for warning in result.warnings] == [
        "odt-table-cell-format-unsupported"
    ]


def test_odt_import_warns_for_unsupported_content() -> None:
    content = _content(
        "<text:p>before<draw:frame><draw:image/></draw:frame>after"
        "<text:note/></text:p>"
    )

    result = run_odt_import(_odt_package(content))

    assert [warning.code for warning in result.warnings] == [
        "odt-drawing-skipped",
        "odt-notes-skipped",
    ]
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == "beforeafter"


def test_odt_import_maps_supported_character_anchored_text_frame() -> None:
    content = _content(
        '<text:p><draw:frame draw:name="label" draw:style-name="TextFrame" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="0.5in" draw:z-index="4">'
        "<draw:text-box><text:p>Frame label</text:p>"
        "<text:p>second line</text:p></draw:text-box></draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="TextFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        's:run-through="foreground" d:fill="none" d:stroke="none"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    assert len(result.doc.blocks) == 2
    anchor_paragraph, frame = result.doc.blocks
    assert isinstance(anchor_paragraph, Paragraph)
    assert isinstance(frame, ShapeBlock)
    assert anchor_paragraph.runs[0].text == ""
    assert frame.geometry.preset == "rect"
    assert (frame.width_px, frame.height_px) == pytest.approx((192, 48))
    assert frame.text is not None
    assert [paragraph.runs[0].text for paragraph in frame.text.blocks] == [
        "Frame label",
        "second line",
    ]
    assert frame.anchor == ImageAnchor(
        behind=False,
        offset_x_px=24,
        offset_y_px=48,
        rel_from_h="character",
        rel_from_v="paragraph",
        z=4,
    )
    assert result.warnings == ()


def test_odt_import_maps_solid_text_frame_fill_and_border() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="DecoratedFrame" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="0.5in">'
        "<draw:text-box><text:p>Decorated label</text:p></draw:text-box>"
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="DecoratedFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        's:run-through="background" f:background-color="#ffffff" '
        's:background-transparency="0%" '
        'f:border="0.0102in solid #000000"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    frame = result.doc.blocks[1]
    assert isinstance(frame, ShapeBlock)
    assert frame.fill == ShapeFillSolid("#ffffff")
    assert frame.stroke == ShapeStrokeSolid("#000000", 0.7344)
    assert result.warnings == ()


def test_odt_import_maps_draw_solid_frame_fill() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="DrawFillFrame" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="0.5in">'
        "<draw:text-box><text:p>Draw fill label</text:p></draw:text-box>"
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="DrawFillFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        's:run-through="foreground" d:fill="solid" '
        'd:fill-color="#aabbcc" d:opacity="100%" d:stroke="none"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    frame = result.doc.blocks[1]
    assert isinstance(frame, ShapeBlock)
    assert frame.fill == ShapeFillSolid("#aabbcc")
    assert isinstance(frame.stroke, ShapeStrokeNone)
    assert result.warnings == ()


def test_odt_import_preserves_text_frame_padding_with_solid_decoration() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="PaddedFrame" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="0.5in">'
        "<draw:text-box><text:p>Padded label</text:p></draw:text-box>"
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="PaddedFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        's:background-transparency="0%" f:background-color="#ffffff" '
        'f:border="0.0102in solid #000000" f:padding-left="0.1in"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    frame = result.doc.blocks[1]
    assert isinstance(frame, ShapeBlock)
    assert frame.fill == ShapeFillSolid("#ffffff")
    assert frame.stroke == ShapeStrokeSolid("#000000", 0.7344)
    assert frame.text is not None
    assert frame.text.insets_px == pytest.approx((9.6, None, None, None))
    assert result.warnings == ()


def test_odt_import_maps_parallel_character_anchored_text_frame() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="ParallelFrame" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="0.5in">'
        "<draw:text-box><text:p>Parallel label</text:p></draw:text-box>"
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="ParallelFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="parallel" '
        's:run-through="background" d:fill="none" d:stroke="none"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    frame = result.doc.blocks[1]
    assert isinstance(frame, ShapeBlock)
    assert frame.wrap == "square"
    assert frame.anchor is not None and frame.anchor.behind
    assert frame.text is not None
    assert frame.text.blocks[0].runs[0].text == "Parallel label"
    assert result.warnings == ()


def test_odt_import_maps_in_flow_rect_custom_shape_text() -> None:
    content = _content(
        '<text:p><draw:custom-shape text:anchor-type="as-char" '
        'draw:style-name="TextShape" svg:width="2in" svg:height="1in">'
        "<text:p>First line</text:p><text:p>Second line</text:p>"
        "<draw:enhanced-geometry draw:type=\"ooxml-rect\"/>"
        "</draw:custom-shape></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="TextShape" s:family="graphic">'
        '<s:graphic-properties d:fill="solid" d:fill-color="#b6d7a8" '
        'd:stroke="solid" svg:stroke-width="0.05cm" '
        'svg:stroke-color="#38761d"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    assert len(result.doc.blocks) == 1
    shape = result.doc.blocks[0]
    assert isinstance(shape, ShapeBlock)
    assert shape.anchor is None
    assert shape.geometry.preset == "rect"
    assert (shape.width_px, shape.height_px) == pytest.approx((192, 96))
    assert shape.fill == ShapeFillSolid("#b6d7a8")
    assert isinstance(shape.stroke, ShapeStrokeSolid)
    assert shape.stroke.color == "#38761d"
    assert shape.stroke.width_pt == pytest.approx(0.05 * 96 / 2.54 * 0.75)
    assert shape.text is not None
    assert [paragraph.runs[0].text for paragraph in shape.text.blocks] == [
        "First line",
        "Second line",
    ]
    assert result.warnings == ()


@pytest.mark.parametrize(
    ("alignment", "text", "normalized"),
    [("center", "Father", True), ("left", "Father", False), ("center", " ", False)],
)
def test_odt_import_word_fits_centered_parallel_transparent_frames(
    alignment: str,
    text: str,
    normalized: bool,
) -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="PaddedParallelFrame" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="0.5in">'
        f'<draw:text-box><text:p text:style-name="FrameText">{text}</text:p>'
        "</draw:text-box></draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="PaddedParallelFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="parallel" '
        's:run-through="foreground" f:background-color="#ffffff" '
        's:background-transparency="100%" f:padding-left="0.1in" '
        'f:padding-right="0.1in" d:fill="none" d:stroke="none"/>'
        "</s:style>"
        f'<s:style s:name="FrameText" s:family="paragraph">'
        f'<s:paragraph-properties f:text-align="{alignment}"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    frame = result.doc.blocks[1]
    assert isinstance(frame, ShapeBlock)
    assert frame.text is not None
    run = frame.text.blocks[0].runs[0]
    if normalized:
        context = PdfMeasureContext()
        context.font = char_style_to_font(run.style)
        expected_width = context.measure_text(run.text).width + 19.2
        assert frame.width_px == pytest.approx(expected_width)
        assert frame.width_px < 2 * 96
        assert frame.fill == ShapeFillSolid("#ffffff")
        assert "odt-text-frame-width-normalized" in {
            warning.code for warning in result.warnings
        }
        assert "odt-word-text-frame-fill-normalized" in {
            warning.code for warning in result.warnings
        }
    else:
        assert frame.width_px == pytest.approx(2 * 96)
        assert frame.fill == ShapeFillNone()
        assert "odt-text-frame-width-normalized" not in {
            warning.code for warning in result.warnings
        }
        assert "odt-word-text-frame-fill-normalized" not in {
            warning.code for warning in result.warnings
        }
    assert "odt-text-frame-format-flattened" not in {
        warning.code for warning in result.warnings
    }


@pytest.mark.parametrize(("right_padding", "normalized"), [("0.1in", True), ("0.15in", False)])
def test_odt_import_word_fits_empty_white_bordered_text_frames(
    right_padding: str,
    normalized: bool,
) -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="EmptyFrame" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="0.5in">'
        '<draw:text-box><text:p text:style-name="EmptyText"></text:p>'
        "</draw:text-box></draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="EmptyFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        'f:background-color="#ffffff" s:background-transparency="0%" '
        'f:border="0.0102in solid #000000" f:padding-left="0.1in" '
        f'f:padding-right="{right_padding}"/>'
        "</s:style>"
        '<s:style s:name="EmptyText" s:family="paragraph"/>'
        "</o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    frame = result.doc.blocks[1]
    assert isinstance(frame, ShapeBlock)
    assert frame.fill == ShapeFillSolid("#ffffff")
    assert frame.stroke == ShapeStrokeSolid("#000000", 0.7344)
    if normalized:
        assert frame.width_px == pytest.approx(20.5 * 96 / 72)
        assert "odt-text-frame-width-normalized" in {
            warning.code for warning in result.warnings
        }
    else:
        assert frame.width_px == pytest.approx(2 * 96)
        assert "odt-text-frame-width-normalized" not in {
            warning.code for warning in result.warnings
        }
    assert "odt-text-frame-format-flattened" not in {
        warning.code for warning in result.warnings
    }


@pytest.mark.parametrize(
    ("padding", "expected", "warns"),
    [
        ('f:padding="1pt 2pt 3pt 4pt" f:padding-left="0pt"',
         (0, 4 / 3, 8 / 3, 4), False),
        ('f:padding="2pt" f:padding-right="-1pt"',
         (8 / 3, 8 / 3, 8 / 3, 8 / 3), True),
        ('f:padding="nanpt" f:padding-top="0pt"',
         (None, 0, None, None), True),
        ('f:margin-left="2pt"', None, True),
        ('', None, False),
    ],
)
def test_odt_import_frame_insets_shorthand_overrides(
    padding: str, expected: tuple[float | None, ...] | None, warns: bool,
) -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="InsetsFrame" text:anchor-type="char" '
        'svg:x="0pt" svg:y="0pt" svg:width="100pt" svg:height="30pt">'
        '<draw:text-box><text:p>Label</text:p></draw:text-box></draw:frame></text:p>'
    )
    styles = _styles(
        '<o:automatic-styles><s:style s:name="InsetsFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        f's:vertical-rel="paragraph" s:wrap="run-through" {padding}/>'
        '</s:style></o:automatic-styles>'
    )
    result = run_odt_import(_odt_package(content, styles))
    frame = result.doc.blocks[1]
    assert isinstance(frame, ShapeBlock) and frame.text is not None
    if expected is None:
        assert frame.text.insets_px is None
    else:
        assert frame.text.insets_px == pytest.approx(expected)
    assert ("odt-text-frame-format-flattened" in {
        warning.code for warning in result.warnings
    }) is warns


def test_odt_import_frame_padding_inheritance() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="Child" text:anchor-type="char" '
        'svg:x="0pt" svg:y="0pt" svg:width="100pt" svg:height="30pt">'
        '<draw:text-box><text:p>Label</text:p></draw:text-box></draw:frame></text:p>'
    )
    styles = _styles(
        '<o:automatic-styles><s:style s:name="Parent" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        'f:padding-left="9pt" f:padding-right="8pt"/>'
        '</s:style><s:style s:name="Child" s:family="graphic" '
        's:parent-style-name="Parent"><s:graphic-properties '
        'f:padding="2pt" f:padding-right="-1pt"/>'
        '</s:style></o:automatic-styles>'
    )
    result = run_odt_import(_odt_package(content, styles))
    frame = result.doc.blocks[1]
    assert isinstance(frame, ShapeBlock) and frame.text is not None
    assert frame.text.insets_px == pytest.approx((8 / 3,) * 4)
    assert "odt-text-frame-format-flattened" in {
        warning.code for warning in result.warnings
    }


def test_odt_import_preserves_text_around_supported_character_anchored_text_frame() -> None:
    content = _content(
        '<text:p>Emergency <draw:frame draw:style-name="TextFrame" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="0.5in">'
        "<draw:text-box><text:p>Dial 911</text:p></draw:text-box>"
        "</draw:frame> contacts</text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="TextFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        's:run-through="foreground" d:fill="none" d:stroke="none"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    assert len(result.doc.blocks) == 2
    anchor_paragraph, frame = result.doc.blocks
    assert isinstance(anchor_paragraph, Paragraph)
    assert isinstance(frame, ShapeBlock)
    assert "".join(run.text for run in anchor_paragraph.runs) == (
        "Emergency  contacts"
    )
    assert frame.text is not None
    assert frame.text.blocks[0].runs[0].text == "Dial 911"
    assert [warning.code for warning in result.warnings] == [
        "odt-text-frame-order-flattened"
    ]


def test_odt_import_keeps_supported_frames_beside_unsupported_drawings() -> None:
    content = _content(
        "<text:p><text:span>Before </text:span><draw:connector/>"
        '<draw:frame draw:style-name="TextFrame" text:anchor-type="char" '
        'svg:x="0.25in" svg:y="0.5in" svg:width="2in" svg:height="0.5in">'
        "<draw:text-box><text:p>Frame label</text:p></draw:text-box>"
        "</draw:frame> after</text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="TextFrame" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        's:run-through="foreground" d:fill="none" d:stroke="none"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    assert len(result.doc.blocks) == 2
    paragraph, shape = result.doc.blocks
    assert isinstance(paragraph, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == "Before  after"
    assert isinstance(shape, ShapeBlock)
    assert shape.text is not None
    assert shape.text.blocks[0].runs[0].text == "Frame label"
    assert [warning.code for warning in result.warnings] == [
        "odt-drawing-skipped",
        "odt-text-frame-order-flattened",
    ]


def test_odt_import_warns_when_character_anchored_image_is_flattened() -> None:
    content = _content(
        '<text:p><draw:frame text:anchor-type="char" svg:x="1in" svg:y="2in" '
        'svg:width="2in" svg:height="1in" draw:z-index="4">'
        '<draw:image xlink:href="Pictures/sample.png" draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )

    result = run_odt_import(
        _odt_package(content, parts={"Pictures/sample.png": PNG_1PX})
    )

    image = result.doc.blocks[0]
    assert isinstance(image, ImageBlock)
    assert (image.width_px, image.height_px) == pytest.approx((192.0, 96.0))
    assert image.anchor is None
    assert [warning.code for warning in result.warnings] == [
        "odt-image-anchor-flattened"
    ]


def test_odt_import_uses_raster_when_frame_has_vector_original_and_raster_fallback() -> None:
    """A frame with an SVG original plus a PNG fallback imports the PNG."""
    content = _content(
        '<text:p><draw:frame text:anchor-type="as-char" '
        'svg:width="2in" svg:height="1in">'
        '<draw:image xlink:href="Pictures/vector.svg"/>'
        '<draw:image xlink:href="Pictures/sample.png"/>'
        "</draw:frame></text:p>"
    )

    result = run_odt_import(
        _odt_package(
            content,
            parts={"Pictures/sample.png": PNG_1PX, "Pictures/vector.svg": b"<svg/>"},
        )
    )

    assert [w.code for w in result.warnings if w.code == "odt-drawing-skipped"] == []
    images = [b for b in result.doc.blocks if isinstance(b, ImageBlock)]
    inline = [
        r for b in result.doc.blocks if isinstance(b, Paragraph) for r in b.runs
        if r.style.inline_image is not None
    ]
    assert images or inline


def test_odt_import_maps_character_anchored_image() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="CharacterImage" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="1in" draw:z-index="4">'
        '<draw:image xlink:href="Pictures/sample.png" '
        'draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="CharacterImage" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        's:run-through="background" f:padding="0.01in" '
        'f:wrap-option="no-wrap" d:shadow-offset-x="0.1in" '
        'svg:x="0in" svg:y="0in" text:anchor-type="paragraph"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(content, styles, {"Pictures/sample.png": PNG_1PX})
    )

    assert len(result.doc.blocks) == 1
    image = result.doc.blocks[0]
    assert isinstance(image, ImageBlock)
    assert (image.width_px, image.height_px) == pytest.approx((192.0, 96.0))
    assert image.src == f"data:image/png;base64,{base64.b64encode(PNG_1PX).decode()}"
    assert image.anchor == ImageAnchor(
        behind=True,
        offset_x_px=24.0,
        offset_y_px=48.0,
        rel_from_h="character",
        rel_from_v="paragraph",
        z=4,
    )
    assert [warning.code for warning in result.warnings] == [
        "odt-image-format-flattened"
    ]


def test_odt_import_maps_character_page_anchored_image() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="CharacterPageImage" '
        'text:anchor-type="char" svg:x="0.25in" svg:y="0.5in" '
        'svg:width="2in" svg:height="1in">'
        '<draw:image xlink:href="Pictures/sample.png" '
        'draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="CharacterPageImage" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="page" s:wrap="run-through" '
        's:run-through="background"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(content, styles, {"Pictures/sample.png": PNG_1PX})
    )

    image = result.doc.blocks[0]
    assert isinstance(image, ImageBlock)
    assert image.anchor == ImageAnchor(
        behind=True,
        offset_x_px=24.0,
        offset_y_px=48.0,
        rel_from_h="character",
        rel_from_v="page",
    )
    assert result.warnings == ()


def test_odt_import_maps_exact_page_positioned_image_anchor() -> None:
    content = _content(
        '<text:p><draw:frame draw:name="watermark" draw:style-name="PageImage" '
        'text:anchor-type="page" svg:x="1.25in" svg:y="2.5in" '
        'svg:width="2in" svg:height="1in" draw:z-index="7">'
        '<draw:image xlink:href="Pictures/sample.png" draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="PageImage" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="page" s:vertical-pos="from-top" '
        's:vertical-rel="page" s:wrap="run-through" '
        's:run-through="background"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(content, styles, {"Pictures/sample.png": PNG_1PX})
    )

    image = result.doc.blocks[0]
    assert isinstance(image, ImageBlock)
    assert (image.width_px, image.height_px) == pytest.approx((192.0, 96.0))
    assert image.anchor == ImageAnchor(
        behind=True,
        offset_x_px=120.0,
        offset_y_px=240.0,
        rel_from_h="page",
        rel_from_v="page",
        z=7,
    )
    assert image.wrap is None
    assert result.warnings == ()


def test_odt_import_warns_for_unmapped_page_positioned_image() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="ParagraphImage" '
        'text:anchor-type="page" svg:x="1in" svg:y="2in" '
        'svg:width="2in" svg:height="1in">'
        '<draw:image xlink:href="Pictures/sample.png" draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="ParagraphImage" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="page" s:wrap="run-through" '
        's:run-through="foreground"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(content, styles, {"Pictures/sample.png": PNG_1PX})
    )

    image = result.doc.blocks[0]
    assert isinstance(image, ImageBlock)
    assert image.anchor is None
    assert [warning.code for warning in result.warnings] == [
        "odt-image-anchor-flattened"
    ]


def test_odt_import_rejects_page_image_frame_with_additional_child() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="PageImage" '
        'text:anchor-type="page" svg:x="1in" svg:y="2in" '
        'svg:width="2in" svg:height="1in" draw:z-index="7">'
        '<draw:image xlink:href="Pictures/sample.png" draw:mime-type="image/png"/>'
        "<draw:text-box><text:p>not in flow</text:p></draw:text-box>"
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="PageImage" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="page" s:vertical-pos="from-top" '
        's:vertical-rel="page" s:wrap="run-through" '
        's:run-through="background"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(content, styles, {"Pictures/sample.png": PNG_1PX})
    )

    assert len(result.doc.blocks) == 1
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert "".join(run.text for run in paragraph.runs) == ""
    assert [warning.code for warning in result.warnings] == [
        "odt-drawing-skipped"
    ]


def test_run_import_dispatches_odt_packages() -> None:
    result = run_import(_odt_package(_content("<text:p>through pipeline</text:p>")))

    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.runs[0].text == "through pipeline"


def test_odt_import_maps_safe_image_only_paragraph() -> None:
    content = _content(
        '<text:p text:style-name="ImageParagraph">'
        '<draw:frame text:anchor-type="as-char" '
        'svg:width="2in" svg:height="1in"><draw:image '
        'xlink:href="Pictures/sample.png" draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="ImageParagraph" s:family="paragraph">'
        '<s:paragraph-properties f:line-height="115%"/>'
        "</s:style></o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(
            content,
            styles,
            {"Pictures/sample.png": PNG_1PX},
        )
    )

    assert len(result.doc.blocks) == 1
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.style.line_height == pytest.approx(1.15)
    assert paragraph.style.text_alignment == "top"
    assert len(paragraph.runs) == 1
    assert paragraph.runs[0].text == "\uFFFC"
    image = paragraph.runs[0].style.inline_image
    assert image is not None
    assert image.width_px == pytest.approx(192.0)
    assert image.height_px == pytest.approx(96.0)
    assert image.src.startswith("data:image/png;base64,")
    assert base64.b64decode(image.src.split(",", maxsplit=1)[1]) == PNG_1PX
    line = create_layout_engine().layout(result.doc).pages[0].blocks[0].lines[0]
    assert line.ascent == pytest.approx(image.height_px)
    assert not any(warning.code == "odt-drawing-skipped" for warning in result.warnings)


def test_odt_import_preserves_inline_image_in_mixed_paragraph() -> None:
    content = _content(
        '<text:p>before<draw:frame text:anchor-type="as-char" '
        'svg:width="0.6in" svg:height="0.6in"><draw:image '
        'xlink:href="Pictures/sample.png" draw:mime-type="image/png"/>'
        "</draw:frame>after</text:p>"
    )

    result = run_import(
        _odt_package(content, parts={"Pictures/sample.png": PNG_1PX}),
        opts=RunImportOpts(collect_media_bytes=True),
    )

    assert len(result.doc.blocks) == 1
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert [run.text for run in paragraph.runs] == ["before", "\uFFFC", "after"]
    image = paragraph.runs[1].style.inline_image
    assert image is not None
    media_id = hashlib.sha256(PNG_1PX).hexdigest()
    assert image.src == f"sw-media:{media_id}"
    assert image.media_id == media_id
    assert image.width_px == pytest.approx(57.6)
    assert image.height_px == pytest.approx(57.6)
    assert len(result.media) == 1
    assert result.media[0].bytes == PNG_1PX
    assert not any(
        warning.code == "odt-text-frame-order-flattened"
        for warning in result.warnings
    )


def test_odt_import_preserves_as_char_image_with_description() -> None:
    content = _content(
        '<text:p><draw:frame text:anchor-type="as-char" '
        'svg:width="0.6in" svg:height="0.6in">'
        '<draw:image xlink:href="Pictures/sample.png" '
        'draw:mime-type="image/png"/>'
        "<svg:desc>red green blue color block image</svg:desc>"
        "</draw:frame></text:p>"
    )

    result = run_import(
        _odt_package(content, parts={"Pictures/sample.png": PNG_1PX}),
        opts=RunImportOpts(collect_media_bytes=True),
    )

    assert len(result.doc.blocks) == 1
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.style.text_alignment == "top"
    assert len(paragraph.runs) == 1
    assert paragraph.runs[0].text == "\uFFFC"
    image = paragraph.runs[0].style.inline_image
    assert image is not None
    assert image.width_px == pytest.approx(57.6)
    assert image.height_px == pytest.approx(57.6)
    assert image.media_id == hashlib.sha256(PNG_1PX).hexdigest()
    assert len(result.media) == 1
    assert result.media[0].bytes == PNG_1PX
    assert not any(
        warning.code == "odt-drawing-skipped" for warning in result.warnings
    )


def test_odt_import_aligns_image_only_as_char_to_top_line() -> None:
    content = _content(
        '<text:p text:style-name="ImageParagraph"><draw:frame '
        'draw:style-name="ImageFrame" text:anchor-type="as-char" '
        'svg:width="2in" svg:height="1in"><draw:image '
        'xlink:href="Pictures/sample.png" draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="ImageParagraph" s:family="paragraph">'
        '<s:paragraph-properties f:line-height="115%" '
        'f:margin-bottom="0.212cm"/>'
        "</s:style>"
        '<s:style s:name="Graphics" s:family="graphic">'
        '<s:graphic-properties s:vertical-pos="top" '
        's:vertical-rel="paragraph"/>'
        "</s:style>"
        '<s:style s:name="ImageFrame" s:family="graphic" '
        's:parent-style-name="Graphics">'
        "<s:graphic-properties/>"
        "</s:style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(
            content,
            styles,
            {"Pictures/sample.png": PNG_1PX},
        )
    )

    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.style.line_height == pytest.approx(1.15)
    assert paragraph.style.space_after_px == pytest.approx(8.0125984)
    assert paragraph.style.text_alignment == "top"
    assert any(
        warning.code == "odt-as-char-image-alignment-normalized"
        for warning in result.warnings
    )
    assert len(paragraph.runs) == 1
    assert paragraph.runs[0].text == "\uFFFC"
    image = paragraph.runs[0].style.inline_image
    assert image is not None

    line = create_layout_engine().layout(result.doc).pages[0].blocks[0].lines[0]
    assert line.ascent == pytest.approx(image.height_px)
    assert line.height == pytest.approx(image.height_px)


def test_odt_import_does_not_treat_math_object_fallback_as_picture() -> None:
    content = _content(
        '<text:p><draw:frame text:anchor-type="as-char" '
        'svg:width="0.6in" svg:height="0.6in">'
        '<draw:object xlink:href="./Object 1"/>'
        '<draw:image xlink:href="Pictures/fallback.png" '
        'draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )

    result = run_import(
        _odt_package(content, parts={"Pictures/fallback.png": PNG_1PX}),
        opts=RunImportOpts(collect_media_bytes=True),
    )

    assert not any(isinstance(block, ImageBlock) for block in result.doc.blocks)
    assert result.media == ()


def test_odt_import_maps_embedded_display_math_object() -> None:
    content = _content(
        '<text:p><draw:frame text:anchor-type="as-char">'
        '<draw:object xlink:href="./Object 1"/>'
        '<draw:image xlink:href="Pictures/fallback.png" '
        'draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )
    mathml = (
        '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
        "<mrow><mi>x</mi><mo>=</mo><mn>1</mn></mrow></math>"
    )

    result = run_import(
        _odt_package(
            content,
            parts={
                "Object 1/content.xml": mathml.encode("utf-8"),
                "Pictures/fallback.png": PNG_1PX,
            },
        ),
        opts=RunImportOpts(collect_media_bytes=True),
    )

    assert len(result.doc.blocks) == 1
    equation = result.doc.blocks[0]
    assert isinstance(equation, EquationBlock)
    assert equation.equation.display is True
    assert math_to_latex(equation.equation.root) == "x = 1"
    assert not any(isinstance(block, ImageBlock) for block in result.doc.blocks)
    assert result.media == ()
    assert result.media_urls == ()
    assert not any(
        warning.code == "odt-drawing-skipped" for warning in result.warnings
    )


def test_odt_import_skips_empty_embedded_math_object() -> None:
    content = _content(
        '<text:p><draw:frame text:anchor-type="as-char">'
        '<draw:object xlink:href="./Object 1"/>'
        '<draw:image xlink:href="Pictures/fallback.png" '
        'draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )

    result = run_import(
        _odt_package(
            content,
            parts={
                "Object 1/content.xml": (
                    b'<math xmlns="http://www.w3.org/1998/Math/MathML"/>'
                ),
                "Pictures/fallback.png": PNG_1PX,
            },
        ),
        opts=RunImportOpts(collect_media_bytes=True),
    )

    assert not any(
        isinstance(block, EquationBlock | ImageBlock) for block in result.doc.blocks
    )
    assert result.media == ()
    assert "odt-math-object-skipped" in {
        warning.code for warning in result.warnings
    }
    assert "odt-drawing-skipped" in {warning.code for warning in result.warnings}


def test_odt_import_bounds_embedded_math_object_bytes() -> None:
    content = _content(
        '<text:p><draw:frame text:anchor-type="as-char">'
        '<draw:object xlink:href="./Object 1"/>'
        "</draw:frame></text:p>"
    )

    result = run_odt_import(
        _odt_package(
            content,
            parts={"Object 1/content.xml": b"x" * (4 * 1024 * 1024 + 1)},
        )
    )

    assert not any(isinstance(block, EquationBlock) for block in result.doc.blocks)
    assert "odt-math-object-limit" in {warning.code for warning in result.warnings}
    assert "odt-drawing-skipped" in {warning.code for warning in result.warnings}


@pytest.mark.parametrize(
    "href",
    [
        "../Object 1",
        "/Object 1",
        "//server/Object%201",
        "file:///Object%201",
        "./Object 1?view=1",
        "./Object 1#fragment",
        ".\\Object 1",
        "./Object%201%00",
        "./Object%201/../Object%202",
    ],
)
def test_odt_import_rejects_unsafe_embedded_math_object(href: str) -> None:
    content = _content(
        '<text:p><draw:frame text:anchor-type="as-char">'
        f'<draw:object xlink:href="{href}"/>'
        '<draw:image xlink:href="Pictures/fallback.png" '
        'draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )
    mathml = (
        '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
        "<mi>unsafe</mi></math>"
    )

    result = run_import(
        _odt_package(
            content,
            parts={
                "Object 1/content.xml": mathml.encode("utf-8"),
                "Object 2/content.xml": mathml.encode("utf-8"),
                "Pictures/fallback.png": PNG_1PX,
            },
        ),
        opts=RunImportOpts(collect_media_bytes=True),
    )

    assert not any(
        isinstance(block, EquationBlock | ImageBlock) for block in result.doc.blocks
    )
    assert result.media == ()
    assert "odt-math-object-skipped" in {
        warning.code for warning in result.warnings
    }
    assert "odt-drawing-skipped" in {
        warning.code for warning in result.warnings
    }


def test_odt_pipeline_registers_image_media_for_editor() -> None:
    content = _content(
        '<text:p><draw:frame text:anchor-type="as-char" '
        'svg:width="2in" svg:height="1in"><draw:image '
        'xlink:href="Pictures/sample.png" draw:mime-type="image/png"/>'
        "</draw:frame></text:p>"
    )

    result = run_import(
        _odt_package(content, parts={"Pictures/sample.png": PNG_1PX}),
        opts=RunImportOpts(collect_media_bytes=True),
    )

    assert len(result.doc.blocks) == 1
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.style.text_alignment == "top"
    assert len(paragraph.runs) == 1
    assert paragraph.runs[0].text == "\uFFFC"
    image = paragraph.runs[0].style.inline_image
    assert image is not None
    media_id = hashlib.sha256(PNG_1PX).hexdigest()
    assert image.src == f"sw-media:{media_id}"
    assert image.media_id == media_id
    assert len(result.media) == 1
    assert result.media[0].src == image.src
    assert result.media[0].bytes == PNG_1PX
    assert result.media[0].mime == "image/png"
    assert result.media_urls == ()


def test_odt_import_rejects_unsafe_image_href() -> None:
    content = _content(
        '<text:p><draw:frame text:anchor-type="as-char">'
        '<draw:image xlink:href="Pictures/%2e%2e/secret.png"/>'
        "</draw:frame></text:p>"
    )

    result = run_odt_import(
        _odt_package(content, parts={"Pictures/secret.png": PNG_1PX})
    )

    assert not any(isinstance(block, ImageBlock) for block in result.doc.blocks)
    assert any(warning.code == "odt-drawing-skipped" for warning in result.warnings)


def test_odt_import_maps_paragraph_shading_and_borders() -> None:
    content = _content(
        '<text:p text:style-name="Decorated">decorated</text:p>'
        '<text:p text:style-name="Cleared">cleared</text:p>'
    )
    styles = _styles(
        "<o:styles>"
        '<s:style s:name="Decorated" s:family="paragraph">'
        '<s:paragraph-properties f:background-color="#ffeecc" '
        'f:border="0.75pt solid #123456" f:border-right="none" '
        'f:border-bottom="0.5pt dashed #abcdef"/>'
        "</s:style>"
        '<s:style s:name="Cleared" s:family="paragraph">'
        '<s:paragraph-properties f:background-color="transparent" '
        'f:border="none"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    decorated, cleared = result.doc.blocks
    assert isinstance(decorated, Paragraph)
    assert decorated.style.shading == "#ffeecc"
    assert decorated.style.borders == ParaBorders(
        top=CellBorder("#123456", 1.0, "single"),
        right=None,
        bottom=CellBorder("#abcdef", 2 / 3, "dashed"),
        left=CellBorder("#123456", 1.0, "single"),
    )
    assert isinstance(cleared, Paragraph)
    assert cleared.style.shading_cleared is True
    assert cleared.style.borders_cleared is True
    assert result.warnings == ()


def test_odt_import_reads_fo_font_family_when_font_name_is_absent() -> None:
    content = _content(
        '<text:p><text:span text:style-name="T1">plain</text:span>'
        '<text:span text:style-name="T2">quoted</text:span></text:p>'
    )
    styles = _styles(
        "<o:styles>"
        '<s:style s:name="T1" s:family="text">'
        '<s:text-properties f:font-family="Arial" f:font-size="11pt"/>'
        "</s:style>"
        '<s:style s:name="T2" s:family="text">'
        """<s:text-properties f:font-family="'Liberation Sans', Arial"/>"""
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    assert len(result.doc.blocks) == 1
    paragraph = result.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert [(run.text, run.style.font_family) for run in paragraph.runs] == [
        ("plain", "Arial"),
        ("quoted", "Liberation Sans, Arial"),
    ]


def test_odt_import_fo_font_family_overrides_inherited_style_font_name() -> None:
    content = _content(
        '<text:p text:style-name="ArialPara">arial</text:p>'
        '<text:p text:style-name="GeorgiaChild">georgia</text:p>'
    )
    styles = _styles(
        "<o:styles>"
        '<s:default-style s:family="paragraph">'
        '<s:text-properties s:font-name="Times New Roman" f:font-size="12pt"/>'
        "</s:default-style>"
        '<s:style s:name="ArialPara" s:family="paragraph">'
        '<s:text-properties f:font-family="Arial"/>'
        "</s:style>"
        '<s:style s:name="GeorgiaChild" s:family="paragraph" '
        's:parent-style-name="ArialPara">'
        '<s:text-properties s:font-name="Georgia"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    first, second = result.doc.blocks
    assert isinstance(first, Paragraph)
    assert isinstance(second, Paragraph)
    assert first.runs[0].style.font_family == "Arial"
    assert second.runs[0].style.font_family == "Georgia"


def test_odt_import_custom_shape_text_wraps_with_fo_font_family() -> None:
    content = _content(
        "<text:p>"
        '<draw:custom-shape text:anchor-type="as-char" draw:style-name="gr1" '
        'svg:width="5.081cm" svg:height="2.541cm">'
        '<text:p><text:span text:style-name="T1">'
        "SHAPE TEXT \u2014 two lines"
        "</text:span></text:p>"
        '<draw:enhanced-geometry draw:type="ooxml-rect"/>'
        "</draw:custom-shape>"
        "</text:p>"
    )
    styles = _styles(
        "<o:styles>"
        '<s:default-style s:family="paragraph">'
        '<s:text-properties s:font-name="Times New Roman" f:font-size="12pt"/>'
        "</s:default-style>"
        '<s:style s:name="T1" s:family="text">'
        '<s:text-properties f:font-family="Arial" f:font-size="11pt" '
        'f:font-weight="bold"/>'
        "</s:style>"
        '<s:style s:name="gr1" s:family="graphic">'
        '<s:graphic-properties f:padding-left="0.254cm" '
        'f:padding-right="0.254cm" f:padding-top="0.127cm" '
        'f:padding-bottom="0.127cm"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    shapes = [b for b in result.doc.blocks if isinstance(b, ShapeBlock)]
    assert len(shapes) == 1
    shape = shapes[0]
    assert shape.text is not None
    first_para = shape.text.blocks[0]
    assert isinstance(first_para, Paragraph)
    assert first_para.runs[0].style.font_family == "Arial"

    prev_ctx = swap_measure_context(PdfMeasureContext())
    try:
        layout = create_layout_engine().layout(result.doc)
    finally:
        swap_measure_context(prev_ctx)
    placed_shapes = [
        block.shape
        for page in layout.pages
        for block in page.blocks
        if block.shape is not None
    ]
    assert len(placed_shapes) == 1
    text_box = placed_shapes[0].text
    assert text_box is not None
    assert len(text_box.blocks) == 1
    assert len(text_box.blocks[0].lines) == 2
    line_texts = [
        "".join(frag.text for frag in line.fragments)
        for line in text_box.blocks[0].lines
    ]
    assert line_texts == ["SHAPE TEXT \u2014 two ", "lines"]


def test_odt_import_custom_shape_maps_padding_vertical_align_and_wrap() -> None:
    content = _content(
        "<text:p>"
        '<draw:custom-shape text:anchor-type="as-char" draw:style-name="grTop" '
        'svg:width="6.35cm" svg:height="3.175cm">'
        "<text:p>top</text:p>"
        '<draw:enhanced-geometry draw:type="ooxml-rect"/>'
        "</draw:custom-shape>"
        "</text:p>"
        "<text:p>"
        '<draw:custom-shape text:anchor-type="as-char" draw:style-name="grBot" '
        'svg:width="6.35cm" svg:height="3.175cm">'
        "<text:p>bottom</text:p>"
        '<draw:enhanced-geometry draw:type="ooxml-rect"/>'
        "</draw:custom-shape>"
        "</text:p>"
    )
    styles = _styles(
        "<o:styles>"
        '<s:style s:name="grTop" s:family="graphic">'
        '<s:graphic-properties d:textarea-vertical-align="top" '
        'f:padding-top="0.508cm" f:padding-right="0.254cm" '
        'f:padding-bottom="0.127cm" f:padding-left="0.762cm" '
        'f:wrap-option="no-wrap"/>'
        "</s:style>"
        '<s:style s:name="grBot" s:family="graphic">'
        '<s:graphic-properties d:textarea-vertical-align="bottom" '
        'f:padding="0.254cm" f:wrap-option="wrap"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    top_shape, bot_shape = result.doc.blocks
    assert isinstance(top_shape, ShapeBlock)
    assert top_shape.text is not None
    assert top_shape.text.vertical_anchor == "t"
    assert top_shape.text.wrap_none is True
    assert top_shape.text.insets_px == pytest.approx((28.8, 19.2, 9.6, 4.8))

    assert isinstance(bot_shape, ShapeBlock)
    assert bot_shape.text is not None
    assert bot_shape.text.vertical_anchor == "b"
    assert bot_shape.text.wrap_none is False
    assert bot_shape.text.insets_px == pytest.approx((9.6, 9.6, 9.6, 9.6))
    assert result.warnings == ()


def test_odt_import_custom_shape_warns_on_invalid_vertical_align_or_wrap() -> None:
    content = _content(
        "<text:p>"
        '<draw:custom-shape text:anchor-type="as-char" draw:style-name="grBad" '
        'svg:width="6.35cm" svg:height="3.175cm">'
        "<text:p>bad</text:p>"
        '<draw:enhanced-geometry draw:type="ooxml-rect"/>'
        "</draw:custom-shape>"
        "</text:p>"
    )
    styles = _styles(
        "<o:styles>"
        '<s:style s:name="grBad" s:family="graphic">'
        '<s:graphic-properties d:textarea-vertical-align="justify" '
        'f:wrap-option="unknown"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    shape = result.doc.blocks[0]
    assert isinstance(shape, ShapeBlock)
    assert shape.text is not None
    assert shape.text.vertical_anchor == "ctr"
    assert shape.text.wrap_none is False
    assert any(
        w.code == "odt-custom-shape-format-flattened" for w in result.warnings
    )


def test_odt_import_resolves_font_face_decl_aliases() -> None:
    content = _content(
        '<text:p text:style-name="PSerif">serif</text:p>'
        '<text:p text:style-name="PMono">mono</text:p>'
        '<text:p text:style-name="PUnknown">unknown</text:p>'
    )
    styles = _styles(
        "<o:font-face-decls>"
        """<s:font-face s:name="SerifAlias" svg:font-family="'Times New Roman'"/>"""
        """<s:font-face s:name="MonoAlias" svg:font-family="'Courier New', monospace"/>"""
        "</o:font-face-decls>"
        "<o:styles>"
        '<s:style s:name="PSerif" s:family="paragraph">'
        '<s:text-properties s:font-name="SerifAlias" f:font-size="12pt"/>'
        "</s:style>"
        '<s:style s:name="PMono" s:family="paragraph">'
        '<s:text-properties s:font-name="MonoAlias" f:font-size="12pt"/>'
        "</s:style>"
        '<s:style s:name="PUnknown" s:family="paragraph">'
        '<s:text-properties s:font-name="UndeclaredFace" f:font-size="12pt"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    p_serif, p_mono, p_unknown = result.doc.blocks
    assert isinstance(p_serif, Paragraph)
    assert isinstance(p_mono, Paragraph)
    assert isinstance(p_unknown, Paragraph)
    assert p_serif.runs[0].style.font_family == "Times New Roman"
    assert p_mono.runs[0].style.font_family == "Courier New, monospace"
    assert p_unknown.runs[0].style.font_family == "UndeclaredFace"


def test_odt_import_maps_paragraph_and_parallel_page_image_anchors() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="frPara" text:anchor-type="paragraph" '
        'svg:x="0.5in" svg:y="0.25in" svg:width="1in" svg:height="0.5in">'
        '<draw:image xlink:href="Pictures/sample.png"/>'
        "</draw:frame></text:p>"
        '<text:p><draw:frame draw:style-name="frPage" text:anchor-type="page" '
        'text:anchor-page-number="1" svg:x="4in" svg:y="4in" '
        'svg:width="1in" svg:height="0.5in">'
        '<draw:image xlink:href="Pictures/sample.png"/>'
        "</draw:frame></text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="frPara" s:family="graphic">'
        '<s:graphic-properties s:wrap="parallel" s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph"/>'
        "</s:style>"
        '<s:style s:name="frPage" s:family="graphic">'
        '<s:graphic-properties s:wrap="parallel" s:horizontal-pos="from-left" '
        's:horizontal-rel="page" s:vertical-pos="from-top" '
        's:vertical-rel="page"/>'
        "</s:style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(content, styles, {"Pictures/sample.png": PNG_1PX})
    )

    images = [b for b in result.doc.blocks if isinstance(b, ImageBlock)]
    assert len(images) == 2
    para_img, page_img = images
    assert para_img.wrap == "square"
    assert para_img.anchor == ImageAnchor(
        behind=False,
        offset_x_px=48.0,
        offset_y_px=24.0,
        rel_from_h="column",
        rel_from_v="paragraph",
        z=None,
    )
    assert page_img.wrap == "square"
    assert page_img.anchor == ImageAnchor(
        behind=False,
        offset_x_px=384.0,
        offset_y_px=384.0,
        rel_from_h="page",
        rel_from_v="page",
        z=None,
    )
    assert not any(
        w.code == "odt-image-anchor-flattened" for w in result.warnings
    )


def test_liberation_serif_and_sans_resolve_to_metric_clones() -> None:
    from solidwriting.layout.clones import clone_family_for

    assert clone_family_for("Liberation Serif") == ("Tinos", False)
    assert clone_family_for("LiberationSerif") == ("Tinos", False)
    assert clone_family_for("Liberation Sans") == ("Arimo", False)
    assert clone_family_for("LiberationSans") == ("Arimo", False)


def test_odt_import_paragraph_anchored_image_aligns_to_anchor_paragraph_top() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="frPara" text:anchor-type="paragraph" '
        'svg:x="0.5in" svg:y="0.25in" svg:width="1in" svg:height="0.5in">'
        '<draw:image xlink:href="Pictures/sample.png"/>'
        "</draw:frame>Anchored text line</text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="frPara" s:family="graphic">'
        '<s:graphic-properties s:wrap="parallel" s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph"/>'
        "</s:style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(content, styles, {"Pictures/sample.png": PNG_1PX})
    )

    assert isinstance(result.doc.blocks[0], ImageBlock)
    assert isinstance(result.doc.blocks[1], Paragraph)
    layout = create_layout_engine().layout(result.doc)
    placed = layout.pages[0].blocks
    para_pb = next(b for b in placed if b.block_id == result.doc.blocks[1].id)
    img_pb = next(b for b in placed if b.block_id == result.doc.blocks[0].id)
    assert img_pb.y == pytest.approx(para_pb.y + 24.0)


def test_odt_import_proportional_line_height_uses_top_text_alignment() -> None:
    content = _content(
        '<text:p text:style-name="P125">Proportional</text:p>'
        '<text:p text:style-name="P100">Single</text:p>'
        '<text:p text:style-name="PExact">Exact</text:p>'
    )
    styles = _styles(
        "<o:styles>"
        '<s:style s:name="P125" s:family="paragraph">'
        '<s:paragraph-properties f:line-height="125%"/>'
        "</s:style>"
        '<s:style s:name="P100" s:family="paragraph">'
        '<s:paragraph-properties f:line-height="100%"/>'
        "</s:style>"
        '<s:style s:name="PExact" s:family="paragraph">'
        '<s:paragraph-properties f:line-height="18pt"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    p125, p100, p_exact = result.doc.blocks
    assert isinstance(p125, Paragraph)
    assert isinstance(p100, Paragraph)
    assert isinstance(p_exact, Paragraph)
    assert p125.style.text_alignment == "top"
    assert p100.style.text_alignment is None
    assert p_exact.style.text_alignment is None


def test_odt_import_custom_shape_carries_enclosing_paragraph_margins() -> None:
    content = _content(
        '<text:p text:style-name="PShape">'
        '<draw:custom-shape text:anchor-type="as-char" svg:width="2in" svg:height="1in">'
        "<text:p>box</text:p>"
        '<draw:enhanced-geometry draw:type="ooxml-rect"/>'
        "</draw:custom-shape>"
        "</text:p>"
        "<text:p>After</text:p>"
    )
    styles = _styles(
        "<o:styles>"
        '<s:style s:name="PShape" s:family="paragraph">'
        '<s:paragraph-properties f:margin-top="0cm" f:margin-bottom="0.529cm"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    shape, after = result.doc.blocks
    assert isinstance(shape, ShapeBlock)
    assert isinstance(after, Paragraph)
    assert shape.space_before_px == pytest.approx(0.0)
    assert shape.space_after_px == pytest.approx(0.529 * 96 / 2.54)

    layout = create_layout_engine().layout(result.doc)
    shape_pb, after_pb = layout.pages[0].blocks
    # Starts at ODF default top margin (2 cm = 75.59 px) with no synthetic ATOMIC_GAP before it.
    default_top = 2.0 * 96 / 2.54
    assert shape_pb.y == pytest.approx(default_top)
    assert after_pb.y == pytest.approx(default_top + shape.height_px + shape.space_after_px)


def test_odt_import_omitted_table_cell_padding_defaults_to_zero() -> None:
    content = _content(
        "<table:table>"
        "<table:table-column/>"
        "<table:table-row>"
        "<table:table-cell><text:p>Cell</text:p></table:table-cell>"
        "</table:table-row>"
        "</table:table>"
    )

    result = run_odt_import(_odt_package(content))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    cell = table.rows[0].cells[0]
    assert cell.margin is not None
    assert (
        cell.margin.top,
        cell.margin.right,
        cell.margin.bottom,
        cell.margin.left,
    ) == (0.0, 0.0, 0.0, 0.0)


def test_odt_import_applies_table_cell_text_properties_to_cell_paragraphs() -> None:
    content = _content(
        "<table:table>"
        "<table:table-column/>"
        "<table:table-row>"
        '<table:table-cell table:style-name="BoldCell">'
        "<text:p>Inherited</text:p>"
        '<text:p text:style-name="PlainPara">Overridden</text:p>'
        "</table:table-cell>"
        "</table:table-row>"
        "</table:table>"
    )
    styles = _styles(
        "<o:styles>"
        '<s:style s:name="BoldCell" s:family="table-cell">'
        '<s:text-properties f:font-family="Arial" f:font-weight="bold" '
        'f:color="#1f4e79"/>'
        "</s:style>"
        '<s:style s:name="PlainPara" s:family="paragraph">'
        '<s:text-properties f:font-weight="normal"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    cell = table.rows[0].cells[0]
    inherited, overridden = cell.blocks
    assert isinstance(inherited, Paragraph)
    assert isinstance(overridden, Paragraph)
    assert inherited.runs[0].style.font_family == "Arial"
    assert inherited.runs[0].style.bold is True
    assert inherited.runs[0].style.color == "#1f4e79"
    assert overridden.runs[0].style.font_family == "Arial"
    assert overridden.runs[0].style.bold is False
    assert overridden.runs[0].style.color == "#1f4e79"


def test_odt_import_custom_shape_adds_proportional_line_height_leading() -> None:
    content = _content(
        '<text:p text:style-name="PShape">'
        '<draw:custom-shape text:anchor-type="as-char" svg:width="2in" svg:height="1in">'
        "<text:p>box</text:p>"
        '<draw:enhanced-geometry draw:type="ooxml-rect"/>'
        "</draw:custom-shape>"
        "</text:p>"
    )
    styles = _styles(
        "<o:styles>"
        '<s:default-style s:family="paragraph">'
        '<s:text-properties f:font-size="12pt"/>'
        "</s:default-style>"
        '<s:style s:name="PShape" s:family="paragraph">'
        '<s:paragraph-properties f:margin-top="0cm" f:margin-bottom="0cm" '
        'f:line-height="125%"/>'
        "</s:style>"
        "</o:styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    shape = result.doc.blocks[0]
    assert isinstance(shape, ShapeBlock)
    # 0.25 * (16 px * 1.15) = 4.6 px = 3.45 pt
    assert shape.space_after_px == pytest.approx(4.6)


def test_odt_import_maps_next_style_master_page_first_band() -> None:
    content = _content("<text:p>Body</text:p>")
    styles = _styles(
        "<o:master-styles>"
        '<s:master-page s:name="First_20_Page" s:next-style-name="Standard">'
        "<s:header><text:p>FIRST H</text:p></s:header>"
        "<s:footer><text:p>FIRST F</text:p></s:footer>"
        "</s:master-page>"
        '<s:master-page s:name="Standard">'
        "<s:header><text:p>ODD H</text:p></s:header>"
        "<s:header-left><text:p>EVEN H</text:p></s:header-left>"
        "<s:footer><text:p>ODD F</text:p></s:footer>"
        "<s:footer-left><text:p>EVEN F</text:p></s:footer-left>"
        "</s:master-page>"
        "</o:master-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    sec = result.doc.section
    assert sec.header_first is not None
    assert sec.header_first[0].runs[0].text == "FIRST H"
    assert sec.footer_first is not None
    assert sec.footer_first[0].runs[0].text == "FIRST F"
    assert sec.header is not None
    assert sec.header[0].runs[0].text == "ODD H"
    assert sec.header_even is not None
    assert sec.header_even[0].runs[0].text == "EVEN H"
    assert sec.footer is not None
    assert sec.footer[0].runs[0].text == "ODD F"
    assert sec.footer_even is not None
    assert sec.footer_even[0].runs[0].text == "EVEN F"


def test_odt_import_warns_on_multipage_anchor_and_non_leading_header_rows() -> None:
    content = _content(
        '<text:p><draw:frame draw:style-name="frPage2" text:anchor-type="page" '
        'text:anchor-page-number="2" svg:x="1in" svg:y="1in" '
        'svg:width="1in" svg:height="0.5in">'
        '<draw:image xlink:href="Pictures/sample.png"/>'
        "</draw:frame></text:p>"
        "<table:table>"
        "<table:table-column/>"
        "<table:table-row>"
        "<table:table-cell><text:p>Body first</text:p></table:table-cell>"
        "</table:table-row>"
        "<table:table-header-rows>"
        "<table:table-row>"
        "<table:table-cell><text:p>Mid header</text:p></table:table-cell>"
        "</table:table-row>"
        "</table:table-header-rows>"
        "</table:table>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="frPage2" s:family="graphic">'
        '<s:graphic-properties s:wrap="parallel" s:horizontal-pos="from-left" '
        's:horizontal-rel="page" s:vertical-pos="from-top" s:vertical-rel="page"/>'
        "</s:style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(
        _odt_package(content, styles, {"Pictures/sample.png": PNG_1PX})
    )

    codes = {w.code for w in result.warnings}
    assert "odt-image-anchor-flattened" in codes
    assert "odt-table-row-format-unsupported" in codes


def test_odt_import_maps_table_row_keep_together_and_collapsing_border_model() -> None:
    content = _content(
        '<table:table table:style-name="Tbl">'
        '<table:table-column table:style-name="Col"/>'
        '<table:table-row table:style-name="RowKeep">'
        "<table:table-cell><text:p>Kept</text:p></table:table-cell>"
        "</table:table-row>"
        "</table:table>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="Tbl" s:family="table">'
        '<s:table-properties s:width="4in" table:align="left" '
        'table:border-model="collapsing"/>'
        "</s:style>"
        '<s:style s:name="Col" s:family="table-column">'
        '<s:table-column-properties s:column-width="4in"/>'
        "</s:style>"
        '<s:style s:name="RowKeep" s:family="table-row">'
        '<s:table-row-properties f:keep-together="always"/>'
        "</s:style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert table.rows[0].props is not None
    assert table.rows[0].props.cant_split is True
    assert result.warnings == ()


def test_odt_paragraph_anchored_text_frame_precedes_anchor_paragraph() -> None:
    """Paragraph-anchored ODT text frames must precede their anchor paragraph so
    layout anchors them at the paragraph top instead of shifting them down by
    the anchor paragraph's height."""
    content = _content(
        "<text:p>"
        '<draw:frame draw:style-name="Fr1" text:anchor-type="paragraph" '
        'svg:width="2in" svg:height="0.5in" svg:x="1in" svg:y="0.5in">'
        "<draw:text-box><text:p>Framed text</text:p></draw:text-box>"
        "</draw:frame>"
        "Anchor line"
        "</text:p>"
    )
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="Fr1" s:family="graphic">'
        '<s:graphic-properties s:horizontal-pos="from-left" '
        's:horizontal-rel="paragraph" s:vertical-pos="from-top" '
        's:vertical-rel="paragraph" s:wrap="run-through" '
        's:run-through="foreground" d:fill="none" d:stroke="none"/>'
        "</s:style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    assert len(result.doc.blocks) == 2
    assert isinstance(result.doc.blocks[0], ShapeBlock)
    assert result.doc.blocks[0].anchor is not None
    assert result.doc.blocks[0].anchor.rel_from_v == "paragraph"
    assert isinstance(result.doc.blocks[1], Paragraph)
    assert "".join(r.text for r in result.doc.blocks[1].runs) == "Anchor line"


def test_odt_empty_paragraph_preserves_non_default_font_size_height() -> None:
    """Empty ODT spacer paragraphs with small/large fo:font-size must pin their
    line height so the layout engine does not inflate them to 12pt (16px)."""
    content = _content('<text:p text:style-name="Spacer3pt"/>')
    styles = _styles(
        "<o:automatic-styles>"
        '<s:style s:name="Spacer3pt" s:family="paragraph">'
        '<s:text-properties f:font-size="3pt"/>'
        "</s:style>"
        "</o:automatic-styles>"
    )

    result = run_odt_import(_odt_package(content, styles))

    para = result.doc.blocks[0]
    assert isinstance(para, Paragraph)
    assert para.style.line_rule == "exact"
    assert para.style.line_height_px is not None
    assert para.style.line_height_px < 6.0


def test_odt_settings_add_para_table_spacing_false_collapses_margins() -> None:
    """When ODT settings.xml sets AddParaTableSpacing=false, paragraph spacing
    collapses like Word instead of adding margin-bottom + margin-top."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "mimetype",
            "application/vnd.oasis.opendocument.text",
            compress_type=zipfile.ZIP_STORED,
        )
        zf.writestr("content.xml", _content("<text:p>Hello</text:p>"))
        zf.writestr(
            "settings.xml",
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<office:document-settings '
            'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
            'xmlns:config="urn:oasis:names:tc:opendocument:xmlns:config:1.0">'
            "<office:settings>"
            '<config:config-item-set config:name="ooo:configuration-settings">'
            '<config:config-item config:name="AddParaTableSpacing" '
            'config:type="boolean">false</config:config-item>'
            "</config:config-item-set>"
            "</office:settings>"
            "</office:document-settings>",
        )

    result = run_odt_import(buf.getvalue())

    assert result.doc.compat_do_not_use_html_paragraph_auto_spacing is False


def test_odt_continuous_multicolumn_section_emits_section_break_and_balances_columns() -> None:
    """An ODT <text:section> with multi-column <style:columns> emits continuous
    SectionBreaks and rolls over within the column band on the same page."""
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        "<office:automatic-styles>"
        '<style:style style:name="Sect2Col" style:family="section">'
        "<style:section-properties>"
        '<style:columns fo:column-count="2" fo:column-gap="0.5cm"/>'
        "</style:section-properties>"
        "</style:style>"
        "</office:automatic-styles>"
        "<office:body><office:text>"
        "<text:p>Banner title</text:p>"
        '<text:section text:style-name="Sect2Col" text:name="Cols">'
        "<text:p>Left column item one</text:p>"
        "<text:p>Left column item two</text:p>"
        "<text:p>Right column item three</text:p>"
        "<text:p>Right column item four</text:p>"
        "</text:section>"
        "<text:p>Footer note</text:p>"
        "</office:text></office:body></office:document-content>"
    )
    result = run_odt_import(_odt_package(content))
    breaks = [
        b.style.section_break
        for b in result.doc.blocks
        if isinstance(b, Paragraph) and b.style.section_break is not None
    ]
    assert any(sb.type == "continuous" for sb in breaks)
    assert any(
        getattr(sb.props.columns, "count", None) == 2 for sb in breaks
    )
    assert result.doc.section.break_type == "continuous"


def test_odt_master_page_switch_emits_next_page_section_break() -> None:
    """Switching style:master-page-name mid-document emits a nextPage SectionBreak
    carrying the previous master page's geometry."""
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-styles '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0">'
        "<office:automatic-styles>"
        '<style:page-layout style:name="pm1">'
        '<style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm" '
        'fo:margin-top="2cm" fo:margin-bottom="2cm" fo:margin-left="2cm" fo:margin-right="2cm"/>'
        "</style:page-layout>"
        '<style:page-layout style:name="pm2">'
        '<style:page-layout-properties fo:page-width="29.7cm" fo:page-height="21cm" '
        'fo:margin-top="1cm" fo:margin-bottom="1cm" fo:margin-left="1cm" fo:margin-right="1cm"/>'
        "</style:page-layout>"
        "</office:automatic-styles>"
        "<office:master-styles>"
        '<style:master-page style:name="Standard" style:page-layout-name="pm1"/>'
        '<style:master-page style:name="Landscape" style:page-layout-name="pm2"/>'
        "</office:master-styles>"
        "</office:document-styles>"
    )
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        "<office:automatic-styles>"
        '<style:style style:name="P1" style:family="paragraph" style:master-page-name="Standard"/>'
        '<style:style style:name="P2" style:family="paragraph" style:master-page-name="Landscape"/>'
        "</office:automatic-styles>"
        "<office:body><office:text>"
        '<text:p text:style-name="P1">Portrait page</text:p>'
        '<text:p text:style-name="P2">Landscape page</text:p>'
        "</office:text></office:body></office:document-content>"
    )
    result = run_odt_import(_odt_package(content, styles))
    p1 = result.doc.blocks[0]
    assert isinstance(p1, Paragraph)
    assert p1.style.section_break is not None
    assert p1.style.section_break.type == "nextPage"
    assert p1.style.section_break.props.page_width_px is not None
    assert p1.style.section_break.props.page_height_px is not None
    assert p1.style.section_break.props.page_width_px < p1.style.section_break.props.page_height_px
    assert result.doc.section.page_width_px > result.doc.section.page_height_px


def test_odt_table_prefers_column_width_alongside_rel_column_width_without_warning() -> None:
    """When an ODT column carries both style:column-width and style:rel-column-width,
    the importer uses the absolute width without emitting a lossy warning."""
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        "<office:automatic-styles>"
        '<style:style style:name="T1.A" style:family="table-column">'
        '<style:table-column-properties style:column-width="4cm" style:rel-column-width="1*"/>'
        "</style:style>"
        '<style:style style:name="T1.B" style:family="table-column">'
        '<style:table-column-properties style:column-width="12cm" style:rel-column-width="3*"/>'
        "</style:style>"
        "</office:automatic-styles>"
        "<office:body><office:text>"
        '<table:table table:name="T1">'
        '<table:table-column table:style-name="T1.A"/>'
        '<table:table-column table:style-name="T1.B"/>'
        "<table:table-row>"
        "<table:table-cell><text:p>Left</text:p></table:table-cell>"
        "<table:table-cell><text:p>Right</text:p></table:table-cell>"
        "</table:table-row></table:table>"
        "</office:text></office:body></office:document-content>"
    )
    result = run_odt_import(_odt_package(content))
    assert not any(w.code == "odt-table-column-width-unsupported" for w in result.warnings)
    tbl = next(b for b in result.doc.blocks if isinstance(b, TableBlock))
    assert tbl.col_fractions is not None
    assert tbl.col_fractions[0] == pytest.approx(0.25, abs=0.01)
    assert tbl.col_fractions[1] == pytest.approx(0.75, abs=0.01)


def test_odt_floating_image_accepts_loext_mime_type_and_draw_fill_none_without_warning() -> None:
    """LibreOffice loext:mime-type on draw:image and inherited draw:fill-color with
    draw:fill='none' do not trigger lossy ODT import warnings."""
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
        'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" '
        'xmlns:loext="urn:org:documentfoundation:names:experimental:office:xmlns:loext:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        "<office:automatic-styles>"
        '<style:style style:name="fr1" style:family="graphic">'
        '<style:graphic-properties style:wrap="parallel" style:horizontal-pos="from-left" '
        'style:horizontal-rel="page" style:vertical-pos="from-top" style:vertical-rel="page" '
        'draw:fill="none" draw:fill-color="#729fcf"/>'
        "</style:style>"
        "</office:automatic-styles>"
        "<office:body><office:text>"
        "<text:p>"
        '<draw:frame draw:style-name="fr1" text:anchor-type="page" '
        'svg:width="2cm" svg:height="2cm" svg:x="1cm" svg:y="1cm">'
        '<draw:image xlink:href="Pictures/pic.png" loext:mime-type="image/png"/>'
        "</draw:frame>"
        "</text:p>"
        "<text:p>Body text</text:p>"
        "</office:text></office:body></office:document-content>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        zf.writestr("content.xml", content)
        zf.writestr("Pictures/pic.png", PNG_1PX)
    result = run_odt_import(buf.getvalue())
    assert not result.warnings
    assert any(isinstance(b, ImageBlock) for b in result.doc.blocks)














