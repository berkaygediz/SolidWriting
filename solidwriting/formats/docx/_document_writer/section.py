# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Section properties, page borders, line numbering, and document grid XML."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from unified_libs.xml.write import el

from solidwriting.formats.docx._document_writer.context import AddBandPart, PartCtx
from solidwriting.formats.docx.mappings import hex_color
from solidwriting.formats.docx.schema_order import SECTPR_ORDER, order_children
from solidwriting.formats.docx.units import _round_half_up
from solidwriting.formats.export_units import px_to_eighth_points, px_to_twips
from solidwriting.model.document import (
    Block,
    ColumnsSpec,
    PageBorderEdge,
    PageBorders,
    SectionBreakType,
    SectionPatch,
    SectionProps,
)


def pg_borders_xml(b: PageBorders) -> str:

    def edge(name: str, e: PageBorderEdge | None) -> str:
        if e is None or e.style == "none":
            return ""
        space_px = e.space_px if e.space_px is not None else 0.0
        space_pt = min(31, max(0, _round_half_up(space_px * (72 / 96))))
        return el(
            "w:" + name,
            {
                "w:val": e.style,
                "w:sz": px_to_eighth_points(e.width_px),
                "w:space": space_pt,
                "w:color": hex_color(e.color),
            },
        )

    inner = (
        edge("top", b.top)
        + edge("left", b.left)
        + edge("bottom", b.bottom)
        + edge("right", b.right)
    )
    return el("w:pgBorders", {"w:offsetFrom": b.offset_from or "page"}, inner)


def ln_num_type_xml(ln: object) -> str:
    attrs: dict[str, str | int] = {}
    count_by = getattr(ln, "count_by", None)
    if count_by is not None:
        attrs["w:countBy"] = count_by
    start = getattr(ln, "start", None)
    if start is not None:
        attrs["w:start"] = start
    distance_px = getattr(ln, "distance_px", None)
    if distance_px is not None:
        attrs["w:distance"] = px_to_twips(distance_px)
    restart = getattr(ln, "restart", None)
    if restart is not None:
        attrs["w:restart"] = restart
    return el("w:lnNumType", attrs)


def _twips_attr(v: float) -> int | float:
    """
    OOXML twips attribute text. Integral values emit as integers (OOXML writes
    plain decimal), fractions stay floats - the model keeps the file's twips
    verbatim, so no unit conversion happens here.
    """
    return int(v) if float(v).is_integer() else v


def doc_grid_xml(grid: object) -> str:
    """
    ``w:docGrid`` - the typed document-grid element. Attributes are emitted in
    a fixed order (type, linePitch, charSpace). ``w:type="default"`` is
    written explicitly: the model stores it, and re-writing what the file
    stated is honest.
    """
    attrs: dict[str, str | int | float] = {"w:type": getattr(grid, "type", "default")}
    line_pitch = getattr(grid, "line_pitch_twips", None)
    if line_pitch is not None:
        attrs["w:linePitch"] = _twips_attr(line_pitch)
    char_space = getattr(grid, "char_space_twips", None)
    if char_space is not None:
        attrs["w:charSpace"] = _twips_attr(char_space)
    return el("w:docGrid", attrs)


def sect_pr_xml(
    s: SectionProps | SectionPatch,
    ctx: PartCtx,
    add_band: AddBandPart,
    is_body: bool,
    break_type: SectionBreakType = "nextPage",
) -> str:
    c: list[str] = []

    # Header/footer references (default/first/even).
    def band(blocks: Sequence[Block] | None, kind: Literal["header", "footer"], type_: str) -> None:
        if blocks is None:
            return
        rel_id = add_band(blocks, kind)
        c.append(el(f"w:{kind}Reference", {"w:type": type_, "r:id": rel_id}))

    band(s.header, "header", "default")
    band(s.header_first, "header", "first")
    band(s.header_even, "header", "even")
    band(s.footer, "footer", "default")
    band(s.footer_first, "footer", "first")
    band(s.footer_even, "footer", "even")
    if s.title_pg or s.header_first or s.footer_first:
        c.append(el("w:titlePg"))

    if s.page_width_px is not None and s.page_height_px is not None:
        # Dimensions are stored already-oriented (landscape = w > h).
        pg_sz: dict[str, str | int] = {
            "w:w": px_to_twips(s.page_width_px),
            "w:h": px_to_twips(s.page_height_px),
        }
        if s.page_width_px > s.page_height_px:
            pg_sz["w:orient"] = "landscape"
        c.append(el("w:pgSz", pg_sz))
    if s.margin_px:
        m = s.margin_px
        # Real header/footer band distances; 720 twips is OOXML's default.
        pg_mar_attrs: dict[str, str | int] = {
            "w:top": px_to_twips(m.top),
            "w:right": px_to_twips(m.right),
            "w:bottom": px_to_twips(m.bottom),
            "w:left": px_to_twips(m.left),
            "w:header": (
                px_to_twips(s.header_distance_px)
                if s.header_distance_px is not None
                else 720
            ),
            "w:footer": (
                px_to_twips(s.footer_distance_px)
                if s.footer_distance_px is not None
                else 720
            ),
        }
        # w:gutter - the binding margin. OOXML's default is 0, so a zero gutter is
        # left off the element entirely (an absent attribute re-imports as none).
        gutter_twips = px_to_twips(s.gutter_px or 0.0)
        if gutter_twips != 0:
            pg_mar_attrs["w:gutter"] = gutter_twips
        c.append(el("w:pgMar", pg_mar_attrs))
    columns = s.columns
    # A section has several columns only when ``columns`` exists and its count is
    # greater than 1: missing/None are falsy, so only a real ColumnsSpec reaches
    # the body.
    if isinstance(columns, ColumnsSpec) and columns.count > 1:
        attrs: dict[str, str | int] = {
            "w:num": columns.count,
            "w:space": px_to_twips(columns.gap_px),
        }
        if columns.sep:
            attrs["w:sep"] = "1"
        if columns.cols and len(columns.cols) == columns.count:
            # Explicit per-column widths → w:equalWidth="0" + a w:col per column.
            attrs["w:equalWidth"] = "0"
            inner = "".join(
                el(
                    "w:col",
                    {"w:w": px_to_twips(col.width_px), "w:space": px_to_twips(col.space_after_px)},
                )
                for col in columns.cols
            )
            c.append(el("w:cols", attrs, inner))
        else:
            c.append(el("w:cols", attrs))
    if s.page_borders is not None:
        c.append(pg_borders_xml(s.page_borders))
    # w:pgNumType - restart, numbering format, and a bare element that states
    # nothing but still belongs to the file. w:fmt is
    # written only when the file said so, so a restart-only section keeps the
    # shape it arrived in. SECTPR_ORDER places the element after w:lnNumType.
    pg_fmt = getattr(s, "page_number_format", None)
    pg_set = getattr(s, "page_number_set", False)
    if s.page_number_start is not None and pg_fmt is not None:
        c.append(el("w:pgNumType", {"w:start": s.page_number_start, "w:fmt": pg_fmt}))
    elif s.page_number_start is not None:
        c.append(el("w:pgNumType", {"w:start": s.page_number_start}))
    elif pg_fmt is not None:
        c.append(el("w:pgNumType", {"w:fmt": pg_fmt}))
    elif pg_set:
        c.append(el("w:pgNumType", None))
    if s.line_numbering is not None:
        c.append(ln_num_type_xml(s.line_numbering))
    # w:docGrid - the typed document grid. SECTPR_ORDER seats it after
    # w:rtlGutter and before w:printerSettings regardless of append order. A
    # present=False grid is the handcrafted "no element" marker: nothing is
    # written.
    doc_grid = getattr(s, "doc_grid", None)
    if doc_grid is not None and getattr(doc_grid, "present", True):
        c.append(doc_grid_xml(doc_grid))
    # A non-body sectPr (on a paragraph) always carries its break type. The body
    # sectPr omits w:type for the default (nextPage).
    if not is_body or break_type != "nextPage":
        c.append(el("w:type", {"w:val": break_type}))
    # w:formProt - the section's forms mode; SECTPR_ORDER slots it right after
    # w:cols, so appending here is enough. Absent (None) writes nothing - note
    # the explicit `is not None`, because False is a stated "off" worth writing.
    form_prot = getattr(s, "form_prot", None)
    if form_prot is not None:
        c.append(el("w:formProt", None if form_prot else {"w:val": "0"}))
    # w:textDirection - the section's text direction, only when the file said so
    # (an explicit "lrTb" included). SECTPR_ORDER places it after w:titlePg.
    text_direction = getattr(s, "text_direction", None)
    if text_direction is not None:
        c.append(el("w:textDirection", {"w:val": text_direction}))
    # w:vAlign - the section's vertical alignment. "top" is the default and
    # writes as nothing, so only the three real values are emitted (the same
    # rule as a cell's v_align); "both" is OOXML's "Justified". SECTPR_ORDER
    # places the element after w:formProt.
    valign = getattr(s, "valign", None)
    if valign is not None:
        c.append(el("w:vAlign", {"w:val": valign}))
    if sect_change := getattr(s, "sect_change_xml", None):
        # CT_SectPr's LAST child (SECTPR_ORDER places it): the previous
        # section properties, kept verbatim.
        c.append(sect_change)
    # w:footnotePr / w:endnotePr - the note configuration, kept verbatim.
    # SECTPR_ORDER seats them right after the header/footer references and
    # before w:type regardless of append order.
    footnote_pr = getattr(s, "footnote_pr_xml", None)
    if footnote_pr:
        c.append(footnote_pr)
    endnote_pr = getattr(s, "endnote_pr_xml", None)
    if endnote_pr:
        c.append(endnote_pr)
    # w:sectPr children with no model home — verbatim subtrees, kept as-is.
    # SECTPR_ORDER seats them in the right place regardless of append order.
    for child in getattr(s, "extra_children", ()) or ():
        c.append(child)
    # OOXML enforces CT_SectPr's xsd:sequence.
    return el("w:sectPr", None, "".join(order_children(c, SECTPR_ORDER)))
