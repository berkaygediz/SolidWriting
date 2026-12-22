# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Order property-element children to satisfy the OOXML schema sequence."""

from __future__ import annotations

import re
from collections.abc import Sequence

__all__ = ["PPR_ORDER", "RPR_ORDER", "SECTPR_ORDER", "TCPR_ORDER", "order_children"]

_MAX_RANK = 2**53 - 1


def tag_of(element_xml: str) -> str:
    """
    Leading element name (``w:spacing``, ``w15:docId``) of a serialized child.
    Each child passed to :func:`order_children` is exactly ONE top-level
    element, so this reads the opening tag only - nested descendants are
    ignored.
    """
    m = re.match(r"<([\w]+:[\w]+)", element_xml)
    return m.group(1) if m else ""


def order_children(children: Sequence[str], order: Sequence[str]) -> list[str]:
    """
    Stably reorder serialized child elements to the schema sequence in
    ``order``. Elements sharing a tag keep their insertion order (e.g. the
    default/first/even header references); an unrecognized tag sorts to the
    end, preserving order.
    """
    rank = {t: i for i, t in enumerate(order)}
    keyed = [(rank.get(tag_of(c), _MAX_RANK), i, c) for i, c in enumerate(children)]
    keyed.sort(key=lambda k: (k[0], k[1]))
    return [c for _, _, c in keyed]


# --- Canonical child sequences (ECMA-376 / ISO-29500). Only the elements the
# exporter can emit need to be listed, but the full sequence is kept so the
# tables double as documentation and tolerate future additions. ---

PPR_ORDER: tuple[str, ...] = (
    "w:pStyle", "w:keepNext", "w:keepLines", "w:pageBreakBefore", "w:framePr", "w:widowControl",
    "w:numPr", "w:suppressLineNumbers", "w:pBdr", "w:shd", "w:tabs", "w:suppressAutoHyphens",
    "w:kinsoku", "w:wordWrap", "w:overflowPunct", "w:topLinePunct", "w:autoSpaceDE",
    "w:autoSpaceDN", "w:bidi", "w:adjustRightInd", "w:snapToGrid", "w:spacing", "w:ind",
    "w:contextualSpacing", "w:mirrorIndents", "w:suppressOverlap", "w:jc", "w:textDirection",
    "w:textAlignment", "w:textboxTightWrap", "w:outlineLvl", "w:divId", "w:cnfStyle", "w:rPr",
    "w:sectPr", "w:pPrChange",
)

RPR_ORDER: tuple[str, ...] = (
    "w:rStyle", "w:rFonts", "w:b", "w:bCs", "w:i", "w:iCs", "w:caps", "w:smallCaps", "w:strike",
    "w:dstrike", "w:outline", "w:shadow", "w:emboss", "w:imprint", "w:noProof", "w:snapToGrid",
    "w:vanish", "w:webHidden", "w:color", "w:spacing", "w:w", "w:kern", "w:position", "w:sz",
    "w:szCs", "w:highlight", "w:u", "w:effect", "w:bdr", "w:shd", "w:fitText", "w:vertAlign",
    "w:rtl", "w:cs", "w:em", "w:lang", "w:eastAsianLayout", "w:specVanish", "w:oMath",
    "w:rPrChange",
)

TCPR_ORDER: tuple[str, ...] = (
    "w:cnfStyle", "w:tcW", "w:gridSpan", "w:hMerge", "w:vMerge", "w:tcBorders", "w:shd", "w:noWrap",
    "w:tcMar", "w:textDirection", "w:tcFitText", "w:vAlign", "w:hideMark", "w:cellIns", "w:cellDel",
    "w:cellMerge", "w:tcPrChange",
)

SECTPR_ORDER: tuple[str, ...] = (
    "w:headerReference", "w:footerReference", "w:footnotePr", "w:endnotePr", "w:type", "w:pgSz",
    "w:pgMar", "w:paperSrc", "w:pgBorders", "w:lnNumType", "w:pgNumType", "w:cols", "w:formProt",
    "w:vAlign", "w:noEndnote", "w:titlePg", "w:textDirection", "w:bidi", "w:rtlGutter", "w:docGrid",
    "w:printerSettings", "w:sectPrChange",
)
