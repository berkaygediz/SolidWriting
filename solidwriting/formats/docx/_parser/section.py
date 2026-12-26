# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Section-property parsing for the DOCX parser."""

from __future__ import annotations

from typing import Any

from unified_libs.xml.emitter import stringify_verbatim

from solidwriting.formats.docx._parser.tables import change_xml
from solidwriting.formats.docx.props import decode_doc_grid, decode_line_numbering
from solidwriting.formats.docx.types import (
    BandRefs,
    IRColumnEntry,
    IRColumns,
    IRPageBorderEdge,
    IRPageBorders,
    IRSection,
    WarningSink,
)
from solidwriting.formats.docx.units import TwipsBox
from solidwriting.formats.docx.xml import XmlNode, attr, el, els, num_attr, on_off, val


def parse_section(sect_pr: XmlNode, warnings: WarningSink) -> IRSection:
    kwargs: dict[str, Any] = {}
    pg_sz = el(sect_pr, "w:pgSz")
    w = num_attr(pg_sz, "w:w")
    if w is not None:
        kwargs["page_width_twips"] = w
    h = num_attr(pg_sz, "w:h")
    if h is not None:
        kwargs["page_height_twips"] = h
    pg_mar = el(sect_pr, "w:pgMar")
    if pg_mar is not None:
        top = num_attr(pg_mar, "w:top")
        right = num_attr(pg_mar, "w:right")
        bottom = num_attr(pg_mar, "w:bottom")
        left = num_attr(pg_mar, "w:left")
        if None not in (top, right, bottom, left):
            kwargs["margin_twips"] = TwipsBox(
                top=top, right=right, bottom=bottom, left=left  # type: ignore[arg-type]
            )
        header_dist = num_attr(pg_mar, "w:header")
        if header_dist is not None:
            kwargs["header_dist_twips"] = header_dist
        footer_dist = num_attr(pg_mar, "w:footer")
        if footer_dist is not None:
            kwargs["footer_dist_twips"] = footer_dist
        # w:gutter - the binding margin OOXML adds to the inside page edge.
        gutter = num_attr(pg_mar, "w:gutter")
        if gutter is not None and gutter != 0:
            kwargs["gutter_twips"] = gutter
    header_refs = band_refs(els(sect_pr, "w:headerReference"))
    if header_refs is not None:
        kwargs["header_refs"] = header_refs
    footer_refs = band_refs(els(sect_pr, "w:footerReference"))
    if footer_refs is not None:
        kwargs["footer_refs"] = footer_refs
    if el(sect_pr, "w:titlePg") is not None:
        kwargs["title_pg"] = True
    # w:formProt - forms mode for this section. on_off() is already tri-state,
    # so an absent element leaves the field at its None default (not False).
    form_prot = on_off(el(sect_pr, "w:formProt"))
    if form_prot is not None:
        kwargs["form_prot"] = form_prot
    # w:textDirection - which way the section's text runs. An explicit "lrTb"
    # is kept: the file stated the horizontal
    # direction outright instead of leaving it out.
    text_dir = val(sect_pr, "w:textDirection")
    if text_dir is not None:
        kwargs["text_direction"] = text_dir
    # w:vAlign - the section's vertical alignment. "top" is the default and
    # writes as nothing, so only the three real values are carried (the same
    # rule as a cell's v_align); "both" is OOXML's "Justified".
    v_align = val(sect_pr, "w:vAlign")
    if v_align in ("center", "both", "bottom"):
        kwargs["valign"] = v_align

    cols = el(sect_pr, "w:cols")
    if cols is not None:
        col_els = els(cols, "w:col")
        # count: explicit @w:num, else inferred from the w:col children.
        count_n = num_attr(cols, "w:num")
        if count_n is not None:
            count = count_n
        else:
            count = float(len(col_els)) if len(col_els) > 1 else 1.0
        if count > 1:
            col_kwargs: dict[str, Any] = {"count": int(count)}
            space = num_attr(cols, "w:space")
            if space is not None:
                col_kwargs["space_twips"] = space
            if attr(cols, "w:sep") in ("1", "true"):
                col_kwargs["sep"] = True
            # Unequal columns: w:equalWidth="0" + a w:col per column.
            if len(col_els) == count:
                entries = [
                    IRColumnEntry(
                        w_twips=num_attr(c, "w:w") or 0.0,
                        space_twips=num_attr(c, "w:space") or 0.0,
                    )
                    for c in col_els
                ]
                if any(e.w_twips > 0 for e in entries):
                    col_kwargs["cols"] = tuple(entries)
            kwargs["columns"] = IRColumns(**col_kwargs)

    pg_borders = el(sect_pr, "w:pgBorders")
    if pg_borders is not None:
        offset_from = attr(pg_borders, "w:offsetFrom")
        border_kwargs: dict[str, Any] = {
            "offset_from": "text" if offset_from == "text" else "page"
        }
        for name in ("top", "right", "bottom", "left"):
            e = el(pg_borders, f"w:{name}")
            if e is None:
                continue
            edge_kwargs: dict[str, Any] = {
                "style": attr(e, "w:val") if attr(e, "w:val") is not None else "single"
            }
            sz = num_attr(e, "w:sz")
            if sz is not None:
                edge_kwargs["sz"] = sz
            space = num_attr(e, "w:space")
            if space is not None:
                edge_kwargs["space"] = space
            color = attr(e, "w:color")
            if color is not None:
                edge_kwargs["color"] = color
            border_kwargs[name] = IRPageBorderEdge(**edge_kwargs)
        if any(border_kwargs.get(n) for n in ("top", "right", "bottom", "left")):
            kwargs["page_borders"] = IRPageBorders(**border_kwargs)

    pg_num = el(sect_pr, "w:pgNumType")
    if pg_num is not None:
        pg_num_start = num_attr(pg_num, "w:start")
        if pg_num_start is not None:
            kwargs["page_number_start"] = int(pg_num_start)
        # w:fmt - the numbering style, kept verbatim so it round-trips (decimal,
        # upperRoman, lowerLetter, ...). It is an ATTRIBUTE of w:pgNumType (val()
        # would look for a <w:fmt> child element, which the tag never has), and
        # dropping it loses the file's own choice.
        pg_num_fmt = attr(pg_num, "w:fmt")
        if pg_num_fmt is not None:
            kwargs["page_number_format"] = pg_num_fmt
        # A bare <w:pgNumType/> states nothing yet still belongs to the file, so it
        # is written back instead of being normalised away.
        kwargs["page_number_set"] = True
    ln_num = decode_line_numbering(el(sect_pr, "w:lnNumType"))
    if ln_num is not None:
        kwargs["line_numbering"] = ln_num
    body_type = val(sect_pr, "w:type")
    if body_type in ("evenPage", "oddPage", "continuous", "nextColumn"):
        kwargs["break_type"] = body_type
    sect_change = change_xml(el(sect_pr, "w:sectPrChange"))
    if sect_change is not None:
        kwargs["sect_change_xml"] = sect_change
    # w:footnotePr / w:endnotePr - verbatim note config; re-emitted as-is.
    for tag, key in (("w:footnotePr", "footnote_pr_xml"), ("w:endnotePr", "endnote_pr_xml")):
        note_pr = el(sect_pr, tag)
        if note_pr is not None:
            try:
                kwargs[key] = stringify_verbatim(note_pr)
            except Exception:
                pass  # verbatim capture is cosmetic - never block import
    # w:docGrid - the section document grid (typed). A present but
    # undecodable element (unknown ST_DocGrid w:type, unparsable number)
    # falls back to the verbatim capture below.
    grid_el = el(sect_pr, "w:docGrid")
    doc_grid = decode_doc_grid(grid_el)
    if doc_grid is not None:
        kwargs["doc_grid"] = doc_grid
    # w:sectPr children with no model home — keep the subtree, never drop it.
    # (w:chapStyle/w:chapSep are attributes of w:pgNumType, not sectPr children.)
    captured: list[str] = []
    for tag in (
        "w:bidi", "w:rtlGutter", "w:noEndnote",
        "w:paperSrc", "w:printerSettings",
    ):
        child = el(sect_pr, tag)
        if child is not None:
            try:
                captured.append(stringify_verbatim(child))
            except Exception:
                pass  # verbatim capture is cosmetic - never block import
    if grid_el is not None and doc_grid is None:
        try:
            captured.append(stringify_verbatim(grid_el))
        except Exception:
            pass  # verbatim capture is cosmetic - never block import
    if captured:
        kwargs["extra_xml"] = tuple(captured)
    return IRSection(**kwargs)


def band_refs(refs: tuple[XmlNode, ...]) -> BandRefs | None:
    """
    Collect w:headerReference / w:footerReference by w:type
    (default/first/even).
    """
    if not refs:
        return None
    out: dict[str, str] = {}
    for ref in refs:
        ref_id = attr(ref, "r:id")
        if not ref_id:
            continue
        kind = attr(ref, "w:type")
        kind = "default" if kind is None else kind
        if kind == "first":
            out["first"] = ref_id
        elif kind == "even":
            out["even"] = ref_id
        else:
            out["default"] = ref_id
    return BandRefs(**out) if out else None
