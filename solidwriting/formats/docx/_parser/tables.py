# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table, row, and cell parsing for the DOCX parser."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from unified_libs.xml.emitter import stringify_verbatim

from solidwriting.formats.docx._parser.blocks import walk_blocks
from solidwriting.formats.docx._parser.state import ParseCtx
from solidwriting.formats.docx.borders import decode_borders, decode_shd_fill
from solidwriting.formats.docx.types import (
    IRBlock,
    IRCellMargin,
    IRPreferredWidthAbs,
    IRPreferredWidthPct,
    IRTable,
    IRTableCell,
    IRTableFloat,
    IRTableLook,
    IRTableRow,
    IRTableRowProps,
)
from solidwriting.formats.docx.xml import (
    XmlNode,
    attr,
    children,
    el,
    els,
    num_attr,
    on_off,
    val,
)
from solidwriting.model.missing import MISSING


def decode_cell_margin(node: XmlNode | None) -> IRCellMargin | None:
    """
    w:tcMar / w:tblCellMar → per-side twips. Returns ``None`` when no side is
    present so the cascade can fall through.
    """
    if node is None:
        return None
    kwargs: dict[str, float] = {}
    for key, tag in (
        ("top", "w:top"),
        ("right", "w:right"),
        ("bottom", "w:bottom"),
        ("left", "w:left"),
    ):
        v = num_attr(el(node, tag), "w:w")
        if v is not None:
            kwargs[key] = v
    return IRCellMargin(**kwargs) if kwargs else None


def change_xml(node: XmlNode | None) -> str | None:
    """
    A tracked-format revision subtree (``w:tblPrChange`` / ``w:trPrChange`` /
    ``w:tcPrChange``) kept VERBATIM, exactly like ``w:pPrChange`` in
    :func:`decode_para_props`: OOXML records only what it changed, so decoding
    the old properties would silently fill in defaults the author never set.
    """
    if node is None:
        return None
    return stringify_verbatim(node)


def _decode_grid_width(
    node: XmlNode | None,
) -> IRPreferredWidthAbs | IRPreferredWidthPct | None:
    """Decode a CT_TblWidth (w:w + w:type): dxa/abs twips or pct (fiftieths of
    a percent). Absent or non-positive values return None."""
    if node is None:
        return None
    val = num_attr(node, "w:w")
    if val is None or val <= 0:
        return None
    kind = attr(node, "w:type")
    if kind == "pct":
        return IRPreferredWidthPct(frac=val / 5000)
    return IRPreferredWidthAbs(twips=val)


def _decode_grid_gap(tr_pr: XmlNode | None) -> dict[str, Any]:
    """Decode w:gridBefore / w:gridAfter / w:wBefore / w:wAfter out of w:trPr.

    gridBefore/gridAfter are plain column counts (absent val = 0); the widths
    follow CT_TblWidth. Absent attributes yield None so the model can tell
    'said nothing' from 'said zero'.
    """
    kwargs: dict[str, Any] = {}
    if tr_pr is None:
        return kwargs
    gb = el(tr_pr, "w:gridBefore")
    if gb is not None:
        v = num_attr(gb, "w:val")
        if v is not None:
            kwargs["grid_before"] = int(v)
    ga = el(tr_pr, "w:gridAfter")
    if ga is not None:
        v = num_attr(ga, "w:val")
        if v is not None:
            kwargs["grid_after"] = int(v)
    wb = _decode_grid_width(el(tr_pr, "w:wBefore"))
    if wb is not None:
        kwargs["grid_before_width"] = wb
    wa = _decode_grid_width(el(tr_pr, "w:wAfter"))
    if wa is not None:
        kwargs["grid_after_width"] = wa
    return kwargs


def parse_row_props(
    tr_pr: XmlNode | None, tbl_pr_ex: XmlNode | None = None
) -> IRTableRowProps | None:
    """w:trPr → row properties. w:trHeight carries a height (twips) + an hRule; an explicit
    "auto" rule is a pure content hint we drop, keeping only enforceable atLeast/exact
    heights. A MISSING hRule means OOXML's default atLeast - measured via reference engine on
    sample_7c9baca03316: every trHeight without an hRule attribute reports wdRowHeightAtLeast
    (trHeight rows without the attribute are imported as atLeast; rows with no trHeight at all
    stay heightless).

    ``tbl_pr_ex`` is the row's ``w:tblPrEx`` bag - the TABLE properties this row overrides
    """
    kwargs: dict[str, Any] = {}
    if tr_pr is not None:
        tr_h = el(tr_pr, "w:trHeight")
        if tr_h is not None:
            h = num_attr(tr_h, "w:val")
            rule = attr(tr_h, "w:hRule")
            if rule is None:
                # OOXML hRule absent = OOXML's default atLeast (reference engine:
                # every hRule-less trHeight reports wdRowHeightAtLeast).
                rule = "atLeast"
            # Only "atLeast"/"exact" pin the height; explicit "auto" leaves it to content.
            if h is not None and h > 0 and rule in ("atLeast", "exact"):
                kwargs["height_twips"] = h
                kwargs["height_rule"] = rule
        if on_off(el(tr_pr, "w:cantSplit")):
            kwargs["cant_split"] = True
        if on_off(el(tr_pr, "w:tblHeader")):
            kwargs["tbl_header"] = True
        row_change = change_xml(el(tr_pr, "w:trPrChange"))
        if row_change is not None:
            kwargs["row_change_xml"] = row_change
    if tbl_pr_ex is not None:
        prex_xml = change_xml(tbl_pr_ex)
        if prex_xml is not None:
            kwargs["tbl_prex_xml"] = prex_xml
        prex_borders = decode_borders(el(tbl_pr_ex, "w:tblBorders"))
        if prex_borders is not None:
            kwargs["row_borders"] = prex_borders
    return IRTableRowProps(**kwargs) if kwargs else None


def _h_merge_kind(value: str | None) -> str | None:
    if value is None:
        return None
    return "restart" if value.strip().lower() == "restart" else "continue"


def _apply_h_merge(
    cells: tuple[IRTableCell, ...], ctx: ParseCtx
) -> tuple[IRTableCell, ...]:
    """
    Collapse legacy ``w:hMerge`` groups into a single grid_span each.

    hMerge is a legacy spelling for the same horizontal merge OOXML encodes
    in ``w:gridSpan``; ODF and old OOXML files still produce it. The
    restart cell's blocks survive; continuation cells are swallowed (their
    content is discarded, exactly what OOXML does). A continuation cell with
    no preceding restart is kept as-is - there is nothing to merge into.
    """
    out: list[IRTableCell] = []
    i = 0
    n = len(cells)
    while i < n:
        cell = cells[i]
        if _h_merge_kind(cell.h_merge) == "restart":
            span = max(1, cell.grid_span)
            j = i + 1
            while j < n and _h_merge_kind(cells[j].h_merge) == "continue":
                extra = max(1, cells[j].grid_span)
                if cells[j].blocks:
                    ctx.warnings.add(
                        "hmerge-dropped-content",
                        "A horizontal-merge continuation cell carried content; "
                        "OOXML ignores it, so it was dropped.",
                    )
                span += extra
                j += 1
            if span != cell.grid_span:
                cell = replace(cell, grid_span=span)
            out.append(cell)
            i = j
        else:
            out.append(cell)
            i += 1
    return tuple(out)


def _custom_xml_table_children(node: XmlNode, tag: str, ctx: ParseCtx) -> tuple[XmlNode, ...]:
    """Find direct table rows or cells through custom XML and SDT wrappers."""
    result: list[XmlNode] = []
    for child in children(node):
        if child.tagName == tag:
            result.append(child)
        elif child.tagName == "w:sdt":
            content = el(child, "w:sdtContent")
            if content is not None:
                result.extend(_custom_xml_table_children(content, tag, ctx))
        elif child.tagName == "w:customXml":
            ctx.warnings.add(
                "custom-xml-unwrapped",
                "Custom XML content was imported without its wrapper or binding metadata.",
            )
            result.extend(_custom_xml_table_children(child, tag, ctx))
    return tuple(result)


def parse_table(tbl: XmlNode, ctx: ParseCtx) -> IRTable:
    rows: list[IRTableRow] = []
    for tr in _custom_xml_table_children(tbl, "w:tr", ctx):
        cells = _apply_h_merge(
            tuple(parse_cell(tc, ctx) for tc in _custom_xml_table_children(tr, "w:tc", ctx)),
            ctx,
        )
        row_tr_pr = el(tr, "w:trPr")
        row_kwargs = _decode_grid_gap(row_tr_pr)
        row_kwargs["props"] = parse_row_props(row_tr_pr, el(tr, "w:tblPrEx"))
        rows.append(IRTableRow(cells=cells, **row_kwargs))

    kwargs: dict[str, Any] = {}
    tbl_grid = el(tbl, "w:tblGrid")
    if tbl_grid is not None:
        widths = [
            w for w in (num_attr(col, "w:w") for col in els(tbl_grid, "w:gridCol"))
            if w is not None and w > 0
        ]
        if widths:
            kwargs["col_widths_twips"] = tuple(widths)
    tbl_pr = el(tbl, "w:tblPr")
    if tbl_pr is not None:
        style_id = val(tbl_pr, "w:tblStyle")
        if style_id:
            kwargs["style_id"] = style_id
        look = el(tbl_pr, "w:tblLook")
        if look is not None:

            def on(name: str) -> bool:
                v = attr(look, name)
                return v == "1" or v == "true"

            explicit = any(
                attr(look, name) is not None
                for name in (
                    "w:firstRow",
                    "w:lastRow",
                    "w:firstColumn",
                    "w:lastColumn",
                    "w:noHBand",
                    "w:noVBand",
                )
            )
            # Legacy bitmask: producers that only write the hex w:val carry the
            # same six flags in bits 0x0020..0x0400 (ECMA-376 ST_HexShortBitMask).
            hex_val: int | None = None
            if not explicit and attr(look, "w:val") is not None:
                try:
                    hex_val = int(attr(look, "w:val") or "", 16)  # type: ignore[arg-type]
                except ValueError:
                    hex_val = None

            def bit(mask: int, name: str) -> bool:
                if hex_val is not None:
                    return bool(hex_val & mask)
                return on(name)

            kwargs["look"] = IRTableLook(
                first_row=bit(0x0020, "w:firstRow"),
                last_row=bit(0x0040, "w:lastRow"),
                first_col=bit(0x0080, "w:firstColumn"),
                last_col=bit(0x0100, "w:lastColumn"),
                band_rows=not bit(0x0200, "w:noHBand"),
                band_cols=not bit(0x0400, "w:noVBand"),
            )
        if el(tbl_pr, "w:tblBorders") is not None:
            kwargs["borders_specified"] = True
        borders = decode_borders(el(tbl_pr, "w:tblBorders"))
        if borders is not None:
            kwargs["borders"] = borders
        # Tri-state: keep an explicit clear (None) so a table-
        # level "No Color" can override the table style's fill.
        shd = decode_shd_fill(el(tbl_pr, "w:shd"))
        if shd is not MISSING:
            kwargs["shd"] = shd
        cell_mar = decode_cell_margin(el(tbl_pr, "w:tblCellMar"))
        if cell_mar is not None:
            kwargs["cell_margin_twips"] = cell_mar
        # Column-sizing strategy (w:tblLayout + w:tblW). A table is autofit
        # ONLY when it explicitly declares so.
        layout_el = el(tbl_pr, "w:tblLayout")
        layout_type = attr(layout_el, "w:type") if layout_el is not None else None
        tbl_w = el(tbl_pr, "w:tblW")
        tbl_w_type = attr(tbl_w, "w:type") if tbl_w is not None else None
        tbl_w_val = num_attr(tbl_w, "w:w") if tbl_w is not None else None
        is_pct = tbl_w_type == "pct" and (tbl_w_val or 0) > 0
        width_mode: str | None = None
        auto_grid_total: float | None = None
        if layout_type == "autofit":
            width_mode = "autofitWindow" if is_pct else "autofitContents"
        elif layout_type != "fixed" and is_pct:
            width_mode = "autofitWindow"
        elif (
            tbl_w_type == "auto"
            and tbl_w_val in (None, 0)
            and layout_type != "fixed"
            and kwargs.get("col_widths_twips")
        ):
            # OOXML autofits a table that explicitly declares w:tblW type=auto
            # with no fixed w:tblLayout: the grid total is the starting target,
            # but an unbreakable cell may widen its column and page pressure may
            # shrink the others.  Treating it as fixed instead pinned every
            # column at the grid width (the MIME table stayed 144/144/144 while
            # OOXML measured 219.5/109.15/114.15).  A FIXED-layout auto table is
            # our own writer's "no preferred width" signal (write_docx always
            # emits w:tblLayout type=fixed) and keeps the unset-full-width
            # behaviour so round-trips do not drift a plain table into a
            # preferred width.
            grid_total = float(sum(kwargs["col_widths_twips"]))
            if grid_total > 0:
                width_mode = "autofitContents"
                auto_grid_total = grid_total
        if width_mode is not None:
            kwargs["width_mode"] = width_mode
        if auto_grid_total is not None:
            kwargs["preferred_width_twips"] = auto_grid_total
        # A fixed-layout table can still carry an explicit preferred TOTAL
        # width (w:tblW) - absolute (dxa) widths round-trip too.
        if width_mode is None:
            if tbl_w_type == "dxa" and tbl_w_val is not None and tbl_w_val > 0:
                kwargs["preferred_width_twips"] = tbl_w_val
            elif is_pct and layout_type == "fixed":
                kwargs["preferred_width_pct"] = (tbl_w_val or 0) / 50
        # Table-level alignment (w:jc on tblPr - distinct from a paragraph's).
        tbl_jc = el(tbl_pr, "w:jc")
        tbl_jc_val = attr(tbl_jc, "w:val") if tbl_jc is not None else None
        if tbl_jc_val == "center":
            kwargs["align"] = "center"
        elif tbl_jc_val in ("right", "end"):
            kwargs["align"] = "right"
        # w:tblInd - only dxa (twips) is meaningful for placement.
        tbl_ind = el(tbl_pr, "w:tblInd")
        if tbl_ind is not None:
            ind_type = attr(tbl_ind, "w:type")
            ind_val = num_attr(tbl_ind, "w:w")
            if ind_val is not None and ind_val != 0 and ind_type in ("dxa", None):
                kwargs["indent_twips"] = ind_val
        # w:bidiVisual - RTL visual column order (a CT_OnOff toggle).
        if on_off(el(tbl_pr, "w:bidiVisual")):
            kwargs["bidi_visual"] = True
        # w:tblpPr - its presence makes the table FLOAT. Layout does not anchor
        # floating tables yet; the element is captured only so it round-trips
        # instead of silently flattening the table into the flow. The decode is
        # lenient BY DESIGN: attributes outside the ST_* tokens (or unparsable
        # numbers) are dropped with one warning each, the rest is kept; element
        # presence itself is never lost.
        tbl_p_pr = el(tbl_pr, "w:tblpPr")
        if tbl_p_pr is not None:
            float_kwargs: dict[str, Any] = {}
            anchor_tokens = {
                "w:horzAnchor": ("horz_anchor", {"margin", "page", "text", "column"}),
                "w:vertAnchor": ("vert_anchor", {"text", "margin", "page"}),
            }
            for tag, (name, allowed) in anchor_tokens.items():
                raw = attr(tbl_p_pr, tag)
                if raw is not None:
                    if raw in allowed:
                        float_kwargs[name] = raw
                    else:
                        ctx.warnings.add(
                            "tblppr-attr-dropped",
                            (
                                f"{tag}={raw!r} is not a valid token; "
                                "that float attribute was dropped."
                            ),
                        )
            offset_tokens = {
                "w:tblpX": "left_offset_twips",
                "w:tblpY": "top_offset_twips",
            }
            for tag, name in offset_tokens.items():
                raw = attr(tbl_p_pr, tag)
                if raw is not None:
                    value = num_attr(tbl_p_pr, tag)
                    if value is not None:
                        float_kwargs[name] = value
                    else:
                        ctx.warnings.add(
                            "tblppr-attr-dropped",
                            f"{tag}={raw!r} is not a number; that float offset was dropped.",
                        )
            spec_tokens = {
                "w:tblpXSpec": ("left_align", {"left", "center", "right", "inside", "outside"}),
                "w:tblpYSpec": ("top_align", {"top", "center", "bottom", "inside", "outside"}),
            }
            for tag, (name, allowed) in spec_tokens.items():
                raw = attr(tbl_p_pr, tag)
                if raw is not None:
                    if raw in allowed:
                        float_kwargs[name] = raw
                    else:
                        ctx.warnings.add(
                            "tblppr-attr-dropped",
                            f"{tag}={raw!r} is not a valid token; that float spec was dropped.",
                        )
            for tag, name in (
                ("w:leftFromText", "left_from_text_twips"),
                ("w:rightFromText", "right_from_text_twips"),
                ("w:topFromText", "top_from_text_twips"),
                ("w:bottomFromText", "bottom_from_text_twips"),
            ):
                raw = attr(tbl_p_pr, tag)
                if raw is not None:
                    value = num_attr(tbl_p_pr, tag)
                    if value is not None:
                        float_kwargs[name] = value
                    else:
                        ctx.warnings.add(
                            "tblppr-attr-dropped",
                            f"{tag}={raw!r} is not a number; that float distance was dropped.",
                        )
            # Keep the element even when every attribute was rejected - OOXML
            # honors w:tblpPr presence (float with defaults), and dropping it
            # would silently change the table's layout semantics.
            kwargs["float_props"] = IRTableFloat(**float_kwargs)
        # w:tblOverlap - "overlap" is OOXML's default, so only "never" carries
        # information; an explicit "overlap" still round-trips.
        overlap_val = val(tbl_pr, "w:tblOverlap")
        if overlap_val in ("never", "overlap"):
            kwargs["overlap"] = overlap_val
        # w:tblCaption / w:tblDescription - accessibility title + alt text.
        caption = val(tbl_pr, "w:tblCaption")
        if caption:
            kwargs["caption"] = caption
        description = val(tbl_pr, "w:tblDescription")
        if description:
            kwargs["description"] = description
        tbl_change = change_xml(el(tbl_pr, "w:tblPrChange"))
        if tbl_change is not None:
            kwargs["tbl_change_xml"] = tbl_change
    return IRTable(rows=tuple(rows), **kwargs)


def parse_cell(tc: XmlNode, ctx: ParseCtx) -> IRTableCell:
    """
    Cell content is a full block story (paragraphs, images, nested tables) -
    same walk as the body.
    """
    tc_pr = el(tc, "w:tcPr")
    grid_span_n = num_attr(el(tc_pr, "w:gridSpan"), "w:val") if tc_pr is not None else None
    grid_span = 1 if grid_span_n is None else int(grid_span_n)
    h_merge_el = el(tc_pr, "w:hMerge") if tc_pr is not None else None
    h_merge = attr(h_merge_el, "w:val") if h_merge_el is not None else None
    h_merge = "continue" if h_merge_el is not None and h_merge is None else h_merge
    v_merge = el(tc_pr, "w:vMerge") if tc_pr is not None else None
    v_merge_val = attr(v_merge, "w:val") if v_merge is not None else None
    v_merge_continue = v_merge is not None and (
        "continue" if v_merge_val is None else v_merge_val
    ) == "continue"

    blocks: list[IRBlock] = []
    # Cell content is a fresh block container: any block-level control wrapping
    # the TABLE is carried on the table block itself, so cell blocks must NOT
    # re-inherit it. Block controls opened INSIDE the cell still nest normally
    # on this reset stack.
    saved_stack = ctx.block_sdt_stack
    ctx.block_sdt_stack = []
    walk_blocks(children(tc), blocks, ctx)
    ctx.block_sdt_stack = saved_stack

    kwargs: dict[str, Any] = {}
    if tc_pr is not None:
        if el(tc_pr, "w:tcBorders") is not None:
            kwargs["borders_specified"] = True
        borders = decode_borders(el(tc_pr, "w:tcBorders"))
        if borders is not None:
            kwargs["borders"] = borders
        # Tri-state: keep an explicit clear (None) so a cell
        # "No Color" overrides the table / table-style fill.
        shd = decode_shd_fill(el(tc_pr, "w:shd"))
        if shd is not MISSING:
            kwargs["shd"] = shd
        cell_mar = decode_cell_margin(el(tc_pr, "w:tcMar"))
        if cell_mar is not None:
            kwargs["margin_twips"] = cell_mar
        # w:tcW preferred cell width - abs (dxa twips) or pct (fiftieths of a
        # percent).
        tc_w = el(tc_pr, "w:tcW")
        tc_w_val = num_attr(tc_w, "w:w") if tc_w is not None else None
        if tc_w is not None and tc_w_val is not None and tc_w_val > 0:
            tc_w_type = attr(tc_w, "w:type")
            if tc_w_type == "pct":
                kwargs["preferred_width"] = IRPreferredWidthPct(frac=tc_w_val / 5000)
            elif tc_w_type in ("dxa", None):
                kwargs["preferred_width"] = IRPreferredWidthAbs(twips=tc_w_val)
        # w:vAlign - "top" is the default, so only center/bottom are carried.
        v_align_el = el(tc_pr, "w:vAlign")
        v_align = attr(v_align_el, "w:val") if v_align_el is not None else None
        if v_align in ("center", "bottom"):
            kwargs["v_align"] = v_align
        # w:textDirection - "lrTb" is the default when the element is ABSENT,
        # but an EXPLICIT lrTb is a statement: the file opted out of a
        # right-to-left layout, so it is kept and re-emitted instead of being
        # normalised away. Layout is unaffected -
        # _cell_rotation() only turns the five vertical spellings.
        text_dir = val(tc_pr, "w:textDirection")
        if text_dir in ("lrTb", "tbRl", "btLr", "lrTbV", "tbRlV", "tbLrV"):
            # assigns ``cell.textDirection`` after the literal.
            kwargs["text_direction"] = text_dir
        # w:noWrap / w:tcFitText / w:hideMark - CT_OnOff cell toggles.
        if on_off(el(tc_pr, "w:noWrap")):
            kwargs["no_wrap"] = True
        if on_off(el(tc_pr, "w:tcFitText")):
            kwargs["fit_text"] = True
        if on_off(el(tc_pr, "w:hideMark")):
            kwargs["hide_mark"] = True
        # w:cellIns / w:cellDel / w:cellMerge - tracked cell insertion/deletion
        # marks, kept verbatim as one blob in TCPR order. The writer ranks the
        # blob by its first tag (cellIns), which seats it between w:hideMark and
        # w:tcPrChange exactly where TCPR_ORDER wants it.
        mark_xml = "".join(
            stringify_verbatim(m)
            for m in (el(tc_pr, tag) for tag in ("w:cellIns", "w:cellDel", "w:cellMerge"))
            if m is not None
        )
        if mark_xml:
            kwargs["cell_mark_xml"] = mark_xml
        # w:cnfStyle -- conditional-formatting style id, verbatim.
        cnf_el = el(tc_pr, "w:cnfStyle")
        if cnf_el is not None:
            cnf = attr(cnf_el, "w:val")
            if cnf:
                kwargs["cnf_style"] = cnf
        cell_change = change_xml(el(tc_pr, "w:tcPrChange"))
        if cell_change is not None:
            kwargs["cell_change_xml"] = cell_change
    return IRTableCell(
        blocks=tuple(blocks),
        grid_span=grid_span,
        v_merge_continue=v_merge_continue,
        h_merge=h_merge,
        **kwargs
    )
