# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX table styling."""

from __future__ import annotations

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
    simple_docx,
    styles_part_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.units import round2
from solidwriting.model.document import CellBorder, CellBorders, CellMargin, TableBlock


def table(r) -> TableBlock:
    t = next((b for b in r.doc.blocks if b.kind == "table"), None)
    assert t is not None
    assert isinstance(t, TableBlock)
    return t


def cell(t: TableBlock, row: int, col: int):
    return t.rows[row].cells[col]


def C(text: str, tc_pr: str = "") -> str:
    return f"<w:tc>{tc_pr}<w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:tc>"


def tbl(tbl_pr: str, body: str) -> str:
    return f"<w:tbl><w:tblPr>{tbl_pr}</w:tblPr>{body}</w:tbl>"


GRID2 = (
    f'<w:tr>{C("a")}{C("b")}</w:tr>'
    f'<w:tr>{C("c")}{C("d")}</w:tr>'
)


# ---------------------------------------------------------------------------


def test_leaves_borders_absent_for_an_unstyled_table_renderers_default_grid() -> None:
    r"""
    "leaves borders absent for an unstyled table (renderer's default grid)"
    """
    r = run_import(simple_docx(f"<w:tbl>{GRID2}</w:tbl>"))
    assert cell(table(r), 0, 0).borders is None


def test_treats_an_explicit_empty_wtblborders_as_no_borders_not_the_default_grid() -> None:
    r"""
    "treats an explicit (empty) w:tblBorders as 'no borders', not the default grid"
    """
    r = run_import(simple_docx(tbl("<w:tblBorders></w:tblBorders>", GRID2)))
    # Present-but-empty borders → defined with no edges, so the renderer draws
    # nothing instead of falling back to its gray grid (matching OOXML).
    assert cell(table(r), 0, 0).borders == CellBorders()


def test_treats_an_explicit_empty_wtcborders_as_no_borders() -> None:
    r"""
    "treats an explicit (empty) w:tcBorders as 'no borders'"
    """
    body = (
        '<w:tr>'
        + C("a", "<w:tcPr><w:tcBorders></w:tcBorders></w:tcPr>")
        + f'{C("b")}</w:tr>'
    )
    r = run_import(simple_docx(f"<w:tbl>{body}</w:tbl>"))
    assert cell(table(r), 0, 0).borders == CellBorders()


def test_applies_outer_edges_from_wtblborders_only_on_the_boundary() -> None:
    r"""
    "applies outer edges from w:tblBorders only on the boundary"
    """
    borders = (
        '<w:tblBorders><w:top w:val="single" w:sz="12" w:color="FF0000"/>'
        '<w:left w:val="single" w:sz="12" w:color="FF0000"/>'
        '<w:bottom w:val="single" w:sz="12" w:color="FF0000"/>'
        '<w:right w:val="single" w:sz="12" w:color="FF0000"/></w:tblBorders>'
    )
    r = run_import(simple_docx(tbl(borders, GRID2)))
    t = table(r)
    # Top-left cell: top + left are outer (set), bottom + right are interior (no
    # insideH/insideV defined → absent).
    assert cell(t, 0, 0).borders == CellBorders(
        top=CellBorder(color="#ff0000", width_px=2),
        left=CellBorder(color="#ff0000", width_px=2),
    )
    # Bottom-right cell: bottom + right outer.
    br = cell(t, 1, 1).borders
    assert br is not None  # borders!
    assert br.bottom == CellBorder(color="#ff0000", width_px=2)  # bottom border
    assert br.right == CellBorder(color="#ff0000", width_px=2)  # right border
    assert br.top is None


def test_applies_interior_edges_from_insideh_insidev() -> None:
    r"""
    "applies interior edges from insideH/insideV"
    """
    borders = (
        "<w:tblBorders><w:insideH w:val=\"single\" w:sz=\"6\"/>"
        "<w:insideV w:val=\"single\" w:sz=\"6\"/></w:tblBorders>"
    )
    r = run_import(simple_docx(tbl(borders, GRID2)))
    t = table(r)
    # Top-left: bottom (interior H) and right (interior V) set; top/left absent.
    assert cell(t, 0, 0).borders == CellBorders(
        bottom=CellBorder(color="#000000", width_px=1),
        right=CellBorder(color="#000000", width_px=1),
    )


def test_a_cell_wtcborders_nil_suppresses_an_edge_the_table_would_draw() -> None:
    r"""
    "a cell w:tcBorders nil suppresses an edge the table would draw"
    """
    borders = "<w:tblBorders><w:insideV w:val=\"single\" w:sz=\"8\"/></w:tblBorders>"
    tc_nil = '<w:tcPr><w:tcBorders><w:right w:val="nil"/></w:tcBorders></w:tcPr>'
    body = f'<w:tr>{C("a", tc_nil)}{C("b")}</w:tr>'
    r = run_import(simple_docx(tbl(borders, body)))
    # Cell explicitly nils its right edge → omitted despite the table's insideV.
    cb = cell(table(r), 0, 0).borders
    assert cb is not None  # borders!
    assert cb.right is None


def test_maps_double_dashed_border_styles() -> None:
    r"""
    "maps double/dashed border styles"
    """
    borders = (
        '<w:tblBorders><w:top w:val="double" w:sz="8"/>'
        '<w:bottom w:val="dashed" w:sz="8"/></w:tblBorders>'
    )
    r = run_import(simple_docx(tbl(borders, GRID2)))
    top = cell(table(r), 0, 0).borders.top
    assert top is not None and top.style == "double"  # top border style
    bottom = cell(table(r), 1, 0).borders.bottom
    assert bottom is not None and bottom.style == "dashed"  # bottom border style


# ---------------------------------------------------------------------------


def test_maps_cell_shd_fill() -> None:
    r"""
    "maps cell shd fill"
    """
    body = (
        "<w:tr>"
        + C("a", '<w:tcPr><w:shd w:val="clear" w:fill="FFFF00"/></w:tcPr>')
        + f'{C("b")}</w:tr>'
    )
    r = run_import(simple_docx(f"<w:tbl>{body}</w:tbl>"))
    t = table(r)
    assert cell(t, 0, 0).shading == "#ffff00"
    assert cell(t, 0, 1).shading is None


def test_cell_shd_overrides_table_shd() -> None:
    r"""
    "cell shd overrides table shd"
    """
    tbl_pr = '<w:shd w:val="clear" w:fill="EEEEEE"/>'
    body = (
        "<w:tr>"
        + C("a", '<w:tcPr><w:shd w:val="clear" w:fill="FFFF00"/></w:tcPr>')
        + f'{C("b")}</w:tr>'
    )
    r = run_import(simple_docx(tbl(tbl_pr, body)))
    t = table(r)
    assert cell(t, 0, 0).shading == "#ffff00"  # cell wins
    assert cell(t, 0, 1).shading == "#eeeeee"  # table fallback


def test_ignores_autoclear_shading_with_no_fill() -> None:
    r"""
    "ignores auto/clear shading with no fill"
    """
    body = "<w:tr>" + C("a", '<w:tcPr><w:shd w:val="clear" w:fill="auto"/></w:tcPr>') + "</w:tr>"
    r = run_import(simple_docx(f"<w:tbl>{body}</w:tbl>"))
    assert cell(table(r), 0, 0).shading is None


# ---------------------------------------------------------------------------


def test_resolves_borders_from_a_referenced_table_style() -> None:
    r"""
    "resolves borders from a referenced table style"
    """
    styles = styles_part_xml(
        """<w:style w:type="table" w:styleId="TableGrid">
         <w:name w:val="Table Grid"/>
         <w:tblPr><w:tblBorders>
           <w:top w:val="single" w:sz="4"/><w:left w:val="single" w:sz="4"/>
           <w:bottom w:val="single" w:sz="4"/><w:right w:val="single" w:sz="4"/>
           <w:insideH w:val="single" w:sz="4"/><w:insideV w:val="single" w:sz="4"/>
         </w:tblBorders></w:tblPr>
       </w:style>"""
    )
    docx = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(tbl('<w:tblStyle w:val="TableGrid"/>', GRID2)),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rS", type=REL_TYPES.styles, target="styles.xml")]
            ),
            "word/styles.xml": styles,
        }
    )
    r = run_import(docx)
    t = table(r)
    # Every cell gridded: top-left has all four (outer top/left, interior bottom/right).
    tl = cell(t, 0, 0).borders
    assert tl is not None  # the table-level border object exists
    assert tl.top is not None and tl.top.width_px == round2(4 / 6)  # round(4 / 6)
    assert tl.left is not None  # left border exists
    assert tl.bottom is not None  # bottom border exists
    assert tl.right is not None  # right border exists
    # Direct table borders override the style (none here), cell overrides table.
    br = cell(t, 1, 1).borders
    assert br is not None and br.bottom is not None




# ---------------------------------------------------------------------------


def mar(sides: dict[str, int]) -> str:
    inner = "".join(f'<w:{s} w:w="{w}" w:type="dxa"/>' for s, w in sides.items())
    return f"<w:tcMar>{inner}</w:tcMar>"


def test_falls_back_to_word_defaults_0_vertical_72px_horizontal_when_nothing_is_set() -> None:
    r"""
    "falls back to OOXML defaults (0 vertical, ~7.2px horizontal) when nothing is set"
    """
    r = run_import(simple_docx(f"<w:tbl>{GRID2}</w:tbl>"))
    assert cell(table(r), 0, 0).margin == CellMargin(top=0, right=7.2, bottom=0, left=7.2)


def test_resolves_a_cells_wtcmar_per_side_defaulting_the_sides_it_omits() -> None:
    r"""
    "resolves a cell's w:tcMar per side, defaulting the sides it omits"
    """
    # The report's tables specify only top/bottom = 40 twips (≈2.67px).
    body = (
        "<w:tr>"
        + C("a", f"<w:tcPr>{mar({'top': 40, 'bottom': 40})}</w:tcPr>")
        + f'{C("b")}</w:tr>'
    )
    r = run_import(simple_docx(f"<w:tbl>{body}</w:tbl>"))
    assert cell(table(r), 0, 0).margin == CellMargin(
        top=2.67, right=7.2, bottom=2.67, left=7.2
    )


def test_cascades_cell_wtcmar_over_table_wtblcellmar_over_the_default_per_side() -> None:
    r"""
    "cascades cell w:tcMar over table w:tblCellMar over the default, per side"
    """
    tbl_pr = (
        '<w:tblCellMar><w:top w:w="120" w:type="dxa"/><w:bottom w:w="120" w:type="dxa"/>'
        '<w:left w:w="200" w:type="dxa"/><w:right w:w="200" w:type="dxa"/></w:tblCellMar>'
    )
    body = "<w:tr>" + C("a", f"<w:tcPr>{mar({'top': 40})}</w:tcPr>") + f'{C("b")}</w:tr>'
    r = run_import(simple_docx(tbl(tbl_pr, body)))
    t = table(r)
    # Cell overrides only top (40→2.67); bottom/left/right inherit the table's tblCellMar.
    assert cell(t, 0, 0).margin == CellMargin(top=2.67, right=13.33, bottom=8, left=13.33)
    # The sibling cell with no tcMar takes the table's tblCellMar on every side.
    assert cell(t, 0, 1).margin == CellMargin(top=8, right=13.33, bottom=8, left=13.33)
