# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML resolves a cell edge through: table style (styles.xml) → table direct (w:tblBorders) →
row direct (w:trPr's sibling w:tblPrEx/w:tblBorders) → cell direct (w:tcBorders), with the
table layer choosing its OUTER edge (top/left/bottom/right) on the table boundary and its
INTERIOR edge (insideH/insideV) between cells. The row layer sits between table and cell for
EVERY cell of that row and uses the same boundary rule. A cell's own w:tcBorders are already
written per-edge by Word, so they map straight onto the named edge.

"First definition wins" (incl. an explicit w:val="nil" → no line), so the cascade picks the
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from solidwriting.formats.docx.types import IRBorders, IRParaBorders, IRRawBorder
from solidwriting.formats.docx.units import round2
from solidwriting.formats.docx.xml import XmlNode, attr, el, num_attr
from solidwriting.model.document import CellBorder, CellBorders, ParaBorders, TableBorders
from solidwriting.model.missing import MISSING, MissingType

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

EDGES: tuple[tuple[str, str], ...] = (
    ("top", "w:top"),
    ("left", "w:left"),
    ("bottom", "w:bottom"),
    ("right", "w:right"),
    ("inside_h", "w:insideH"),
    ("inside_v", "w:insideV"),
)


def decode_borders(borders_el: XmlNode | None) -> IRBorders | None:
    if borders_el is None:
        return None
    kwargs: dict[str, IRRawBorder] = {}
    for key, tag in EDGES:
        e = el(borders_el, tag)
        if e is None:
            continue
        edge_val = attr(e, "w:val")
        color = attr(e, "w:color")
        kwargs[key] = IRRawBorder(
            val="single" if edge_val is None else edge_val,
            size_eighth_pt=num_attr(e, "w:sz"),
            color=color if color else None,
        )
    if not kwargs:
        return None
    return IRBorders(**kwargs)


def _hex_rgb(value: str | None) -> tuple[int, int, int] | None:
    """``"FFFFFF"``/``"FFF"`` → (r, g, b); anything else (``"auto"``, a theme
    name, a truncated runt) → ``None`` so callers can fall back."""
    if not value or len(value) not in (3, 6):
        return None
    try:
        int(value, 16)
    except ValueError:
        return None
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return (int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16))


def decode_shd_fill(shd: XmlNode | None) -> str | None | MissingType:
    """Tri-state shading value.

    Returns a fill colour string when the element carries a real fill (or a
    pattern with a concrete foreground colour), ``None`` when the element is
    present but resolves to no fill (``w:val="clear"/"nil"`` with
    ``w:fill="auto"`` - Word's "Shading → No Color", an explicit override that
    clears an inherited style fill), and :data:`MISSING` when the element is
    absent (inherit from the cascade). Cell and table callers use a truthiness
    check and treat ``None`` as "no shading here"; only the paragraph path keeps
    ``None`` (via an ``is not MISSING`` check) so an explicit clear can override
    an inherited fill."""
    if shd is None:
        return MISSING
    fill = attr(shd, "w:fill")
    val = attr(shd, "w:val")
    color = attr(shd, "w:color")
    # Percent patterns (w:val="pct5" … "pct95"): Word paints N% FOREGROUND dots
    # over the background fill, so the VISIBLE color is the blend - pct5 on
    # white renders as #f2f2f2, not the raw solid fill (#ffffff) and not "no
    # fill" (charter review #5/#9: milestone + name tables kept their light-gray
    # header tone). Default fg = black, default bg = white (Word's automatics).
    if val and val.startswith("pct") and val[3:].isdigit():
        ratio = min(100, max(0, int(val[3:]))) / 100.0
        bg = _hex_rgb(fill) if fill and fill != "auto" else None
        fg = _hex_rgb(color) if color and color != "auto" else None
        bg = bg if bg is not None else (255, 255, 255)
        fg = fg if fg is not None else (0, 0, 0)
        return "#" + "".join(
            f"{round(b + (f - b) * ratio):02x}" for f, b in zip(fg, bg, strict=True)
        )
    if fill and fill != "auto":
        return f"#{fill.lower()}"
    # Pattern shading with a foreground color but "auto" fill - approximate with
    # the pattern color so e.g. a solid-color cell still shows.
    if val and val not in ("clear", "nil") and color and color != "auto":
        return f"#{color.lower()}"
    return None  # element present but no effective fill → explicit clear


def merge_borders(base: IRBorders | None, over: IRBorders | None) -> IRBorders | None:
    """(only defined edges are own keys); the Python IRBorders carries all six
    fields with ``None`` = "not defined", so "absent key" maps to ``None`` and
    the merge keeps ``base``'s edge unless ``over`` defines one."""
    if base is None:
        return over
    if over is None:
        return base
    return IRBorders(
        top=over.top if over.top is not None else base.top,
        left=over.left if over.left is not None else base.left,
        bottom=over.bottom if over.bottom is not None else base.bottom,
        right=over.right if over.right is not None else base.right,
        inside_h=over.inside_h if over.inside_h is not None else base.inside_h,
        inside_v=over.inside_v if over.inside_v is not None else base.inside_v,
    )


@dataclass(frozen=True, slots=True)
class BorderSources:

    cell: IRBorders | None = None
    # w:tr/w:tblPrEx - the row's own table-property exceptions, between the
    # cell's direct borders and the table's own defaults.
    row: IRBorders | None = None
    # w:tblStylePr conditional band (firstRow/...). Word resolves the style's
    # conditional OVER the table's own borders: the charter header row's
    # top/left w:val="nil" cancel the table's outer edges and its bottom
    # single adds the header underline - so this layer sits above `table`.
    cond: IRBorders | None = None
    table: IRBorders | None = None
    style: IRBorders | None = None


@dataclass(frozen=True, slots=True)
class CellPosition:

    top: bool
    bottom: bool
    left: bool
    right: bool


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
            # w:tblStylePr's tcBorders describe the CELLS' own edges (Word also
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
