# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A header/footer part (``w:hdr`` / ``w:ftr``) - same block content as the body."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from unified_libs.xml.write import WML_NS, XML_DECL, el

from solidwriting.formats.docx.document_xml import PartCtx, emit_blocks
from solidwriting.model.document import Block, Watermark

__all__ = ["header_footer_xml", "watermark_paragraph"]

# The VML namespaces OOXML declares on a header that carries a watermark.
_VML_NS: dict[str, str] = {
    "xmlns:v": "urn:schemas-microsoft-com:vml",
    "xmlns:o": "urn:schemas-microsoft-com:office:office",
}

# The shape type a OOXML watermark uses: a textpath stretched to fit the box.
_SHAPETYPE_ID = "_x0000_t136"
_SHAPETYPE_PATH = "m0,0l21600,0m0,21600l21600,21600e"


def _esc_attr(s: str) -> str:
    """Escape a value for a double-quoted XML attribute (incl. quotes)."""
    return (
        s.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _esc_text(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def watermark_paragraph(wm: Watermark, index: int, page_w_px: float, page_h_px: float) -> str:
    """
    A ``w:p`` holding OOXML's VML watermark shape, sized like OOXML draws it:
    half the page width across (or half the page diagonal when diagonal), with
    the height following the text's length. ``index`` disambiguates multiple
    header parts (OOXML numbers the shape id per part).
    """
    text = wm.text[:200]
    # Page px -> pt (96px = 72pt) for the VML style, which OOXML writes in pt.
    pw = max(72.0, min(4000.0, page_w_px * 0.75))
    ph = max(72.0, min(4000.0, page_h_px * 0.75))
    across = (pw * pw + ph * ph) ** 0.5 if wm.diagonal else pw
    width = max(36.0, min(2000.0, across * 0.5))
    chars = max(1, min(200, len(text)))
    height = max(12.0, min(400.0, width / (0.55 * chars)))
    font = "".join(c for c in wm.font if c not in "\"';:").strip()[:100] or "Calibri"
    rotation = "rotation:315;" if wm.diagonal else ""
    style = (
        f"position:absolute;margin-left:0;margin-top:0;"
        f"width:{width:.1f}pt;height:{height:.1f}pt;{rotation}"
        f"z-index:-251654144;"
        f"mso-position-horizontal:center;mso-position-horizontal-relative:margin;"
        f"mso-position-vertical:center;mso-position-vertical-relative:margin"
    )
    color = wm.color_hex.lstrip("#") or "c0c0c0"
    fill = '<v:fill opacity=".5"/>' if wm.semitransparent else ""
    shape_id = f"PowerPlusWaterMarkObject{index}"
    tstyle = f'font-family:"{font}";font-size:1pt'
    pict = (
        f"<w:pict>"
        f'<v:shapetype id="{_SHAPETYPE_ID}" coordsize="21600,21600" o:spt="136" '
        f'path="{_SHAPETYPE_PATH}">'
        f'<v:path textpathok="t"/><v:textpath on="t" fitshape="t"/></v:shapetype>'
        f'<v:shape id="{shape_id}" type="#{_SHAPETYPE_ID}" style="{_esc_attr(style)}" '
        f'o:allowincell="f" fillcolor="#{_esc_attr(color)}" stroked="f">'
        f'{fill}<v:textpath style="{_esc_attr(tstyle)}" string="{_esc_attr(text)}"/>'
        f"</v:shape>"
        f"</w:pict>"
    )
    run = el("w:r", None, el("w:rPr", None, el("w:noProof")) + pict)
    return el("w:p", None, run)


def header_footer_xml(
    blocks: Sequence[Block],
    kind: Literal["header", "footer"],
    ctx: PartCtx,
    watermark: Watermark | None = None,
    page_px: tuple[float, float] = (1224.0, 1584.0),
    part_index: int = 1,
) -> str:
    root = "w:hdr" if kind == "header" else "w:ftr"
    body = emit_blocks(blocks, 0, ctx) if len(blocks) > 0 else el("w:p")
    # OOXML draws the watermark on every page from every header part; a footer
    # never carries one, so only a header re-emits it.
    ns = dict(WML_NS)
    if watermark is not None and kind == "header":
        body = watermark_paragraph(watermark, part_index, page_px[0], page_px[1]) + body
        ns.update(_VML_NS)
    return XML_DECL + el(root, ns, body)
