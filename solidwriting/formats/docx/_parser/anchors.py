# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Drawing anchor wrap and float-position decoding for the DOCX parser."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Literal, cast

from unified_libs.xml.emitter import stringify_verbatim

from solidwriting.formats.docx.types import IRAnchorFloat
from solidwriting.formats.docx.xml import (
    XmlNode,
    _parse_number,
    attr,
    el,
    find_deep,
    num_attr,
    text_of,
)


@dataclass(frozen=True, slots=True)
class ParsedAnchor:

    # "square" for square/tight/through wrap, "block" otherwise.
    wrap: Literal["square", "block"]
    # True for an anchor whose wrap mode the model can't express (caller warns).
    unsupported: bool
    align: Literal["left", "right", "center"] | None = None
    valign: Literal["top", "center", "bottom"] | None = None
    float: IRAnchorFloat | None = None
    # Verbatim `wp:wrap*` child of the `wp:anchor`, when present — the wrap
    # is re-emitted as-is by the writer so `wrapText` sides and
    # wrapTight/wrapThrough polygons survive the round trip.
    wrap_xml: str | None = None


def parse_anchor_props(anchor: XmlNode) -> ParsedAnchor:
    """
    wp:anchor wrap + float extraction shared by the image and shape drawing
    paths. Square/tight/through wrap → the model's "square" float; wrapNone
    (behind/in-front of text) → an absolutely-positioned anchor; only
    topAndBottom/none-without-wrapNone fall back to block flow.
    """
    square = el(anchor, "wp:wrapSquare")
    if square is None:
        square = el(anchor, "wp:wrapTight")
    if square is None:
        square = el(anchor, "wp:wrapThrough")
    wrap_none = el(anchor, "wp:wrapNone")
    pos_h = el(anchor, "wp:positionH")
    pos_v = el(anchor, "wp:positionV")
    align_text = el(pos_h, "wp:align") if pos_h is not None else None
    align_val = text_of(align_text) if align_text is not None else None
    valign_text = el(pos_v, "wp:align") if pos_v is not None else None
    valign_val = text_of(valign_text) if valign_text is not None else None
    if square is not None:
        result = ParsedAnchor(wrap="square", unsupported=False)
    else:
        result = ParsedAnchor(wrap="block", unsupported=wrap_none is None)
    if align_val in ("left", "right", "center"):
        result = replace(
            result, align=cast(Literal["left", "right", "center"], align_val)
        )
    if valign_val in ("top", "center", "bottom"):
        result = replace(
            result, valign=cast(Literal["top", "center", "bottom"], valign_val)
        )
    # wp:positionH holds EITHER wp:align OR wp:posOffset, never both, and an
    # explicit anchor always names its position with the offset form while the
    # writer's own square-float payload aligns in the column instead. That is
    # what tells an anchored+wrapSquare drawing - a POSITION reference and a
    # TEXT FLOW at once - apart from a plain square float, so the anchor can
    # survive a round trip next to its wrap rather than one of the two.
    explicit = wrap_none is not None or (
        result.wrap == "square"
        and pos_h is not None
        and (
            el(pos_h, "wp:posOffset") is not None
            # OOXML also anchors a page-background float with wp:align alone -
            # no wp:posOffset (e.g. a full-page behindDoc picture aligned to
            # the page edge). behindDoc/anchorId name it an anchor; a bare
            # square float with align and neither signal stays a plain float.
            or (
                align_val is not None
                and (
                    attr(anchor, "behindDoc") == "1"
                    or attr(anchor, "wp14:anchorId")
                )
            )
        )
    )
    if explicit:
        dec = find_deep(anchor, "adec:decorative")
        z_n = num_attr(anchor, "relativeHeight")
        kwargs: dict[str, Any] = {
            "behind": attr(anchor, "behindDoc") == "1",
            "offset_x_emu": pos_offset_emu(pos_h),
            "offset_y_emu": pos_offset_emu(pos_v),
            "rel_from_h": rel_from_h(pos_h),
            "rel_from_v": rel_from_v(pos_v),
            "decorative": dec is not None and attr(dec, "val") != "0",
        }
        if z_n is not None:
            kwargs["z"] = int(z_n)
        result = replace(result, float=IRAnchorFloat(**kwargs))
    # Keep the wrap element verbatim: the writer re-emits it instead of
    # reconstructing `wp:wrapSquare/wp:wrapNone` from the coarse `wrap` kind,
    # so `wp:wrapTight`/`wp:wrapThrough` polygons and `wrapText` sides
    # survive the round trip.
    wrap_el = square
    if wrap_el is None:
        wrap_el = el(anchor, "wp:wrapTopAndBottom")
    if wrap_el is None:
        wrap_el = wrap_none
    if wrap_el is not None:
        try:
            result = replace(result, wrap_xml=stringify_verbatim(wrap_el))
        except Exception:
            # The wrap kind is still usable even without the verbatim
            # payload; never block the import on a cosmetic capture.
            pass
    return result


def pos_offset_emu(pos: XmlNode | None) -> float:
    """
    wp:positionH|V → wp:posOffset (EMU, signed). Absent/non-numeric → 0. OOXML
    wraps wp14 *percentage* positioning in ``mc:AlternateContent``, which
    pushes the absolute ``wp:posOffset`` down into ``mc:Fallback`` - recover it
    by descending (within a wp:positionH|V the only nested posOffset IS the
    fallback).
    """
    if pos is None:
        return 0.0
    off = el(pos, "wp:posOffset")
    if off is None:
        off = find_deep(pos, "wp:posOffset")
    if off is None:
        return 0.0
    n = _parse_number(text_of(off))
    return 0.0 if n is None else n


REL_FROM_H = frozenset(
    {"page", "margin", "column", "leftMargin", "rightMargin", "character"}
)
REL_FROM_V = frozenset({"page", "margin", "paragraph", "line", "topMargin", "bottomMargin"})

RelFromH = Literal["page", "margin", "column", "leftMargin", "rightMargin", "character"]
RelFromV = Literal["page", "margin", "paragraph", "line", "topMargin", "bottomMargin"]


def rel_from_h(pos: XmlNode | None) -> RelFromH:
    """
    wp:positionH/@relativeFrom - OOXML default is "column". Unknown → "column".
    """
    v = attr(pos, "relativeFrom") if pos is not None else None
    if v and v in REL_FROM_H:
        return cast(RelFromH, v)
    return "column"


def rel_from_v(pos: XmlNode | None) -> RelFromV:
    """
    wp:positionV/@relativeFrom - OOXML default is "paragraph".
    """
    v = attr(pos, "relativeFrom") if pos is not None else None
    if v and v in REL_FROM_V:
        return cast(RelFromV, v)
    return "paragraph"
