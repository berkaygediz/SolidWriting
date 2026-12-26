# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table, row, and cell XML emission."""

from __future__ import annotations

from dataclasses import dataclass

from unified_libs.xml.write import el

from solidwriting.formats.docx._document_writer.blocks import emit_blocks
from solidwriting.formats.docx._document_writer.context import PartCtx
from solidwriting.formats.docx.mappings import border_edge_xml
from solidwriting.formats.docx.schema_order import TCPR_ORDER, order_children
from solidwriting.formats.docx.style_props import shd_clear_xml, shd_fill_xml
from solidwriting.formats.docx.units import _round_half_up
from solidwriting.formats.export_units import px_to_twips
from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    CellMargin,
    RowProps,
    TableBlock,
    TableBorders,
    TableCell,
    TableCondOverrides,
    TableRow,
)


def borders_xml(tag: str, b: CellBorders | TableBorders) -> str:
    # CT_TblBorders / CT_TcBorders share the top/left/bottom/right prefix; the two
    # interior edges (insideH/insideV) follow and exist only on table-level borders.
    inner = (
        border_edge_xml("top", b.top)
        + border_edge_xml("left", b.left)
        + border_edge_xml("bottom", b.bottom)
        + border_edge_xml("right", b.right)
        + border_edge_xml("insideH", getattr(b, "inside_h", None))
        + border_edge_xml("insideV", getattr(b, "inside_v", None))
    )
    # Always emit the element when a borders object is present, even with no edges:
    # an empty <w:tcBorders/> is the author's explicit "no borders".
    return el(tag, None, inner)


def cell_xml(cell: TableCell, ctx: PartCtx, v_merge_restart: bool = False) -> str:
    pr: list[str] = []
    # w:tcW preferred width (precedes w:gridSpan per CT_TcPr). pct: px holds the
    # 0..1 fraction of the table width → fiftieths of a percent.
    if cell.preferred_width is not None:
        w = cell.preferred_width
        if w.type == "pct":
            pr.append(el("w:tcW", {"w:w": _round_half_up(w.px * 5000), "w:type": "pct"}))
        else:
            pr.append(el("w:tcW", {"w:w": px_to_twips(w.px), "w:type": "dxa"}))
    if cell.col_span and cell.col_span > 1:
        pr.append(el("w:gridSpan", {"w:val": cell.col_span}))
    # vMerge restart opens a vertical merge whose continue cells are synthesized in
    # the rows below (see table_xml). gridSpan precedes vMerge per CT_TcPr.
    if v_merge_restart:
        pr.append(el("w:vMerge", {"w:val": "restart"}))
    # A concrete fill wins; else an explicit clear.
    if cell.shading:
        pr.append(shd_fill_xml(cell.shading))
    elif cell.shading_cleared:
        pr.append(shd_clear_xml())
    if cell.borders is not None:
        pr.append(borders_xml("w:tcBorders", cell.borders))
    # w:noWrap (CT_OnOff) precedes w:tcMar per CT_TcPr.
    if cell.no_wrap:
        pr.append(el("w:noWrap"))
    # Cell padding (w:tcMar) - all four sides, or the importer shrinks every row.
    if cell.margin is not None:
        m = cell.margin
        pr.append(
            el(
                "w:tcMar",
                None,
                el("w:top", {"w:w": px_to_twips(m.top), "w:type": "dxa"})
                + el("w:left", {"w:w": px_to_twips(m.left), "w:type": "dxa"})
                + el("w:bottom", {"w:w": px_to_twips(m.bottom), "w:type": "dxa"})
                + el("w:right", {"w:w": px_to_twips(m.right), "w:type": "dxa"}),
            )
        )
    # w:textDirection + w:tcFitText follow w:tcMar and precede w:vAlign per CT_TcPr.
    if cell.text_direction:
        pr.append(el("w:textDirection", {"w:val": cell.text_direction}))
    if cell.fit_text:
        pr.append(el("w:tcFitText"))
    # w:vAlign - "top" is the default, so only center/bottom are emitted.
    if cell.v_align in ("center", "bottom"):
        pr.append(el("w:vAlign", {"w:val": cell.v_align}))
    # w:hideMark is the LAST child of CT_TcPr.
    if cell.hide_mark:
        pr.append(el("w:hideMark"))
    # w:cellIns / w:cellDel / w:cellMerge - the verbatim tracked-change blob,
    # emitted after w:hideMark and ranked by its first tag (cellIns).
    if cell.cell_mark_xml:
        pr.append(cell.cell_mark_xml)
    # w:cnfStyle -- conditional-formatting style id, verbatim; ranked before
    # w:tcW by the TCPR order.
    if cell.cnf_style:
        pr.append(el("w:cnfStyle", {"w:val": cell.cnf_style}))
    # OOXML enforces CT_TcPr's xsd:sequence.
    if cell.cell_change_xml:
        pr.append(cell.cell_change_xml)
    tc_pr = el("w:tcPr", None, "".join(order_children(pr, TCPR_ORDER)))
    # A cell must contain at least one paragraph.
    content = emit_blocks(cell.blocks, 0, ctx) if len(cell.blocks) > 0 else el("w:p")
    return el("w:tc", None, tc_pr + content)


@dataclass(slots=True)
class PendingMerge:

    remaining: int
    span: int
    borders: CellBorders | None


def continue_cell_xml(m: PendingMerge) -> str:
    pr: list[str] = []
    # gridSpan precedes vMerge per CT_TcPr.
    if m.span > 1:
        pr.append(el("w:gridSpan", {"w:val": m.span}))
    pr.append(el("w:vMerge", {"w:val": "continue"}))
    if m.borders is not None:
        is_final_band = m.remaining == 1  # last continue row owns the bottom edge
        edges: list[tuple[str, CellBorder | None]] = [
            ("left", m.borders.left),
            ("right", m.borders.right),
            ("bottom", m.borders.bottom if is_final_band else None),
        ]
        if any(e is not None for _, e in edges):
            b = CellBorders(
                top=None,
                right=m.borders.right,
                bottom=m.borders.bottom if is_final_band else None,
                left=m.borders.left,
            )
            pr.append(borders_xml("w:tcBorders", b))
    return el(
        "w:tc",
        None,
        el("w:tcPr", None, "".join(order_children(pr, TCPR_ORDER))) + el("w:p"),
    )


def row_prex_xml(props: RowProps | None) -> str:
    """
    ``w:tblPrEx`` carries the TABLE properties this row overrides. CT_Row puts
    it BEFORE ``w:trPr``, so it must be concatenated ahead of :func:`row_pr_xml`.
    It is re-emitted verbatim - only w:tblBorders is decoded, for rendering.
    """
    if props is None or not props.tbl_prex_xml:
        return ""
    return props.tbl_prex_xml


def _gap_width_xml(tag: str, w) -> str:
    """Emit a CT_TblWidth for the row gap widths (w:wBefore/w:wAfter).

    Follows the table-level conventions: pct carries the 0..100 percent
    directly as fiftieths of a percent; absolute widths are dxa (px_to_twips).
    """

    if w.type == "pct":
        return el(tag, {"w:w": _round_half_up(w.value * 50), "w:type": "pct"})
    return el(tag, {"w:w": px_to_twips(w.value), "w:type": "dxa"})


def row_gap_xml(row: TableRow) -> str:
    """Row gap elements (w:gridBefore/After, w:wBefore/wAfter), CT_TrPrBase order."""

    out: list[str] = []
    if row.grid_before is not None:
        out.append(el("w:gridBefore", {"w:val": row.grid_before}))
    if row.grid_after is not None:
        out.append(el("w:gridAfter", {"w:val": row.grid_after}))
    if row.grid_before_width is not None:
        out.append(_gap_width_xml("w:wBefore", row.grid_before_width))
    if row.grid_after_width is not None:
        out.append(_gap_width_xml("w:wAfter", row.grid_after_width))
    return "".join(out)


def row_pr_xml(props: RowProps | None, row: TableRow | None = None) -> str:
    pr: list[str] = []
    # CT_TrPrBase: row gaps precede cantSplit/trHeight/tblHeader.
    if row is not None:
        out = row_gap_xml(row)
        if out:
            pr.append(out)
    if props is None:
        return el("w:trPr", None, "".join(pr)) if pr else ""
    if props.cant_split:
        pr.append(el("w:cantSplit"))
    if props.height is not None:
        pr.append(
            el(
                "w:trHeight",
                {"w:val": px_to_twips(props.height.value), "w:hRule": props.height.rule},
            )
        )
    if props.repeat_header:
        pr.append(el("w:tblHeader"))
    # w:trPrChange is the LAST child of CT_TrPr.
    if props.row_change_xml:
        pr.append(props.row_change_xml)
    return el("w:trPr", None, "".join(pr)) if pr else ""


def table_xml(table: TableBlock, ctx: PartCtx) -> str:
    col_count = max(
        [1]
        + [
            (row.grid_before or 0)
            + sum(c.col_span or 1 for c in row.cells)
            + (row.grid_after or 0)
            for row in table.rows
        ],
    )
    fractions = table.col_fractions or tuple(1 / col_count for _ in range(col_count))
    fraction_total = sum(fractions) or 1.0
    # A fixed-layout table with an absolute (dxa) preferred width RE-EMITS its
    # grid at that width, not at a house constant: the fractions preserve the
    # proportions, preferred_width carries the absolute total from the source.
    fixed = (table.width_mode or "fixed") == "fixed"
    pref_total = table.preferred_width if fixed else None
    if pref_total is not None and pref_total.type == "px":
        grid_total = max(1, int(_round_half_up(px_to_twips(pref_total.value))))
    else:
        grid_total = 9000
    grid = "".join(
        el("w:gridCol", {"w:w": max(1, _round_half_up(f / fraction_total * grid_total))})
        for f in fractions
    )

    # Active vertical merges, indexed by their START column.
    pending: list[PendingMerge | None] = [None] * col_count

    def emit_continues(col: int, out: list[str]) -> int:
        while col < col_count:
            m = pending[col]
            if m is None or m.remaining <= 0:
                break
            out.append(continue_cell_xml(m))
            m.remaining -= 1
            if m.remaining <= 0:
                pending[col] = None
            col += m.span
        return col

    rows_xml: list[str] = []
    for row in table.rows:
        col = row.grid_before or 0
        out: list[str] = []
        for cell in row.cells:
            # Continue cells for merges still spanning down from a row above.
            col = emit_continues(col, out)
            span = cell.col_span or 1
            if cell.row_span and cell.row_span > 1:
                out.append(cell_xml(cell, ctx, True))
                pending[col] = PendingMerge(
                    remaining=cell.row_span - 1, span=span, borders=cell.borders
                )
            else:
                out.append(cell_xml(cell, ctx))
            col += span
        # Trailing columns still under a span.
        col = emit_continues(col, out)
        # CT_Row order: w:tblPrEx precedes w:trPr.
        rows_xml.append(
            el(
                "w:tr",
                None,
                row_prex_xml(row.props) + row_pr_xml(row.props, row) + "".join(out),
            )
        )

    # w:tblStyle must precede the rest of tblPr; w:tblLook records active bands.
    style_ref = el("w:tblStyle", {"w:val": table.style_id}) if table.style_id else ""
    look = (
        tbl_look_xml(table.cond_overrides)
        if table.cond_overrides is not None
        else ""
    )
    # Column-sizing strategy. Autofit is hint-based (see writeDocx's known limits).
    mode = table.width_mode or "fixed"
    pref = table.preferred_width if mode == "fixed" else None
    if mode == "autofitWindow":
        tbl_w_el = el("w:tblW", {"w:w": 5000, "w:type": "pct"})
    elif pref is not None and pref.type == "px":
        tbl_w_el = el("w:tblW", {"w:w": px_to_twips(pref.value), "w:type": "dxa"})
    elif pref is not None and pref.type == "pct":
        tbl_w_el = el("w:tblW", {"w:w": _round_half_up(pref.value * 50), "w:type": "pct"})
    else:
        tbl_w_el = el("w:tblW", {"w:w": 0, "w:type": "auto"})
    tbl_layout_el = el("w:tblLayout", {"w:type": "fixed" if mode == "fixed" else "autofit"})
    # w:jc sits between w:tblW and w:tblLayout in CT_TblPrBase's element order.
    jc_el = el("w:jc", {"w:val": table.align}) if table.align and table.align != "left" else ""
    # Table-level defaults: w:tblBorders / w:shd / w:tblCellMar.
    borders_el = (
        borders_xml("w:tblBorders", table.default_borders)
        if table.default_borders is not None
        else ""
    )
    shd_el = shd_fill_xml(table.default_shading) if table.default_shading else ""
    cell_mar_el = (
        tbl_cell_mar_xml(table.default_cell_margin)
        if table.default_cell_margin is not None
        else ""
    )
    # w:tblpPr: presence makes the table float. Emitted between w:tblStyle and
    # w:tblOverlap (CT_TblPrBase). Layout does not anchor floating tables yet;
    # the element round-trips verbatim so the table's floating semantics survive.
    float_el = ""
    if table.float_props is not None:
        f = table.float_props
        f_attrs: dict[str, str] = {}
        if f.horz_anchor is not None:
            f_attrs["w:horzAnchor"] = f.horz_anchor
        if f.vert_anchor is not None:
            f_attrs["w:vertAnchor"] = f.vert_anchor
        if f.left_offset_px is not None:
            f_attrs["w:tblpX"] = str(px_to_twips(f.left_offset_px))
        if f.top_offset_px is not None:
            f_attrs["w:tblpY"] = str(px_to_twips(f.top_offset_px))
        if f.left_align is not None:
            f_attrs["w:tblpXSpec"] = f.left_align
        if f.top_align is not None:
            f_attrs["w:tblpYSpec"] = f.top_align
        if f.left_from_text_px is not None:
            f_attrs["w:leftFromText"] = str(px_to_twips(f.left_from_text_px))
        if f.right_from_text_px is not None:
            f_attrs["w:rightFromText"] = str(px_to_twips(f.right_from_text_px))
        if f.top_from_text_px is not None:
            f_attrs["w:topFromText"] = str(px_to_twips(f.top_from_text_px))
        if f.bottom_from_text_px is not None:
            f_attrs["w:bottomFromText"] = str(px_to_twips(f.bottom_from_text_px))
        float_el = el("w:tblpPr", f_attrs)
    # Minor & advanced props.
    overlap_el = el("w:tblOverlap", {"w:val": table.overlap}) if table.overlap else ""
    bidi_el = el("w:bidiVisual") if table.bidi_visual else ""
    tbl_ind_el = (
        el("w:tblInd", {"w:w": px_to_twips(table.indent_px), "w:type": "dxa"})
        if table.indent_px
        else ""
    )
    caption_el = el("w:tblCaption", {"w:val": table.caption}) if table.caption else ""
    desc_el = el("w:tblDescription", {"w:val": table.description}) if table.description else ""
    # w:tblPrChange is the LAST child of CT_TblPr (after CT_TblPrBase's sequence).
    tbl_change_el = table.tbl_change_xml or ""
    tbl_pr = el(
        "w:tblPr",
        None,
        style_ref
        + float_el
        + overlap_el
        + bidi_el
        + tbl_w_el
        + jc_el
        + tbl_ind_el
        + borders_el
        + shd_el
        + tbl_layout_el
        + cell_mar_el
        + look
        + caption_el
        + desc_el
        + tbl_change_el,
    )
    return el("w:tbl", None, tbl_pr + el("w:tblGrid", None, grid) + "".join(rows_xml))


def tbl_cell_mar_xml(m: CellMargin) -> str:
    return el(
        "w:tblCellMar",
        None,
        el("w:top", {"w:w": px_to_twips(m.top), "w:type": "dxa"})
        + el("w:left", {"w:w": px_to_twips(m.left), "w:type": "dxa"})
        + el("w:bottom", {"w:w": px_to_twips(m.bottom), "w:type": "dxa"})
        + el("w:right", {"w:w": px_to_twips(m.right), "w:type": "dxa"}),
    )


def tbl_look_xml(o: TableCondOverrides) -> str:
    return el(
        "w:tblLook",
        {
            "w:firstRow": "1" if o.first_row else "0",
            "w:lastRow": "1" if o.last_row else "0",
            "w:firstColumn": "1" if o.first_col else "0",
            "w:lastColumn": "1" if o.last_col else "0",
            "w:noHBand": "0" if o.band_rows else "1",
            "w:noVBand": "0" if o.band_cols else "1",
        },
    )
