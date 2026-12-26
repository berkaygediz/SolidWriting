# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Map decoded OOXML borders onto SolidWriting model border records."""

from __future__ import annotations

import re
from typing import Literal

from unified_libs.ooxml.wml.borders import (
    EDGES,
    BorderSources,
    CellPosition,
    decode_borders,
    decode_shd_fill,
    merge_borders,
)

from solidwriting.formats.docx.types import IRBorders, IRParaBorders, IRRawBorder
from solidwriting.formats.docx.units import round2
from solidwriting.model.document import CellBorder, CellBorders, ParaBorders, TableBorders

__all__ = [
    "EDGES",
    "BorderSources",
    "CellPosition",
    "cell_borders_from_ir",
    "decode_borders",
    "decode_shd_fill",
    "merge_borders",
    "para_borders_from_ir",
    "resolve_cell_borders",
    "run_border_from_ir",
    "table_borders_from_ir",
]


def resolve_cell_borders(src: BorderSources, pos: CellPosition) -> CellBorders:

    def pick(named: str, inside: str, outer: bool) -> IRRawBorder | None:
        # Cell edges are named directly; the row/table/style layers use the
        # named edge on the boundary and the inside edge between cells.
        if src.cell is not None:
            cell_edge = getattr(src.cell, named)
            if cell_edge is not None:
                return cell_edge
        row = src.row
        if row is not None:
            row_edge = getattr(row, named if outer else inside)
            if row_edge is not None:
                return row_edge
        cond = src.cond
        if cond is not None:
            # w:tblStylePr's tcBorders describe the CELLS' own edges (OOXML also
            # writes insideH/there, but they are redundant) - always read the
            # named edge, like a direct tcBorders would. An explicit
            # w:val="nil" edge is an IRRawBorder (not None) so it cancels here
            # instead of falling through.
            cond_edge = getattr(cond, named)
            if cond_edge is not None:
                return cond_edge
        table = src.table
        if table is not None:
            table_edge = getattr(table, named if outer else inside)
            if table_edge is not None:
                return table_edge
        style = src.style
        if style is not None:
            style_edge = getattr(style, named if outer else inside)
            if style_edge is not None:
                return style_edge
        return None

    return CellBorders(
        top=to_cell_border(pick("top", "inside_h", pos.top)),
        bottom=to_cell_border(pick("bottom", "inside_h", pos.bottom)),
        left=to_cell_border(pick("left", "inside_v", pos.left)),
        right=to_cell_border(pick("right", "inside_v", pos.right)),
    )


def cell_borders_from_ir(b: IRBorders | None) -> CellBorders | None:
    """
    Map an IRBorders' four OUTER edges to model CellBorders (used by
    table-style conditional bands, which apply per-cell). Inside edges
    (insideH/V) are not represented in per-cell CellBorders and are dropped.
    """
    if b is None:
        return None
    top = to_cell_border(b.top)
    right = to_cell_border(b.right)
    bottom = to_cell_border(b.bottom)
    left = to_cell_border(b.left)
    if top is None and right is None and bottom is None and left is None:
        return None
    return CellBorders(top=top, right=right, bottom=bottom, left=left)


def table_borders_from_ir(b: IRBorders | None) -> TableBorders | None:
    """
    Map a table-level IRBorders to model TableBorders, PRESERVING the two
    interior edges (insideH/insideV) so w:tblBorders round-trips intact
    (unlike cellBordersFromIR, which targets the four per-cell edges only).
    """
    if b is None:
        return None
    inside_h = to_cell_border(b.inside_h)
    inside_v = to_cell_border(b.inside_v)
    cell = cell_borders_from_ir(b)
    if cell is None and inside_h is None and inside_v is None:
        return None
    return TableBorders(
        top=None if cell is None else cell.top,
        right=None if cell is None else cell.right,
        bottom=None if cell is None else cell.bottom,
        left=None if cell is None else cell.left,
        inside_h=inside_h,
        inside_v=inside_v,
    )


def para_borders_from_ir(b: IRParaBorders | None) -> ParaBorders | None:
    """
    Map raw w:pBdr edges to model ParaBorders (each edge collapses through the
    same px/style conversion as table cell borders). Returns ``None`` when no
    edge survives (all nil/none).
    """
    if b is None:
        return None
    top = to_cell_border(b.top)
    right = to_cell_border(b.right)
    bottom = to_cell_border(b.bottom)
    left = to_cell_border(b.left)
    between = to_cell_border(b.between)
    if top is None and right is None and bottom is None and left is None and between is None:
        return None
    return ParaBorders(top=top, right=right, bottom=bottom, left=left, between=between)


def run_border_from_ir(raw: IRRawBorder | None) -> CellBorder | None:
    """
    Map a raw run border (w:bdr) to a model CellBorder, reusing the same
    px/style collapse as table/paragraph edges. Returns None for nil/none.
    """
    return to_cell_border(raw)


def to_cell_border(raw: IRRawBorder | None) -> CellBorder | None:
    if raw is None or raw.val in ("nil", "none"):
        return None
    # w:sz is eighths of a point: px = sz/8 pt × 96/72 = sz/6. Hairlines clamp up
    # so a 2-eighths (0.25pt) rule stays visible at 96dpi.
    eighths = 4 if raw.size_eighth_pt is None else raw.size_eighth_pt
    width_px = round2(max(0.5, eighths / 6))
    color = "#000000" if (not raw.color or raw.color == "auto") else f"#{raw.color.lower()}"
    style = map_border_style(raw.val)
    space_px = None if raw.space_pt is None else round2(max(0.0, raw.space_pt * 4 / 3))
    return CellBorder(
        color=color,
        width_px=width_px,
        style=None if style == "single" else style,
        space_px=space_px,
    )


def map_border_style(val: str) -> Literal["single", "double", "dashed", "dotted"]:
    """
    ``single``, ``thick``, ``wave``, 3D variants → a plain line.
    """
    if val == "double":
        return "double"
    if re.search("dash", val, re.I):
        return "dashed"
    if re.search("dot", val, re.I):
        return "dotted"
    return "single"
