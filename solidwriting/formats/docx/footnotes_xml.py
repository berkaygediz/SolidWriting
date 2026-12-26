# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Read and write the footnote part."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from unified_libs.xml.write import WML_NS, XML_DECL, el

from solidwriting.formats.docx.document_xml import PartCtx, emit_blocks, inject_after_p_pr
from solidwriting.model.document import Block

__all__ = ["footnotes_xml"]


def _marker_xml() -> str:
    # The automatic-number placeholder for the note body. OOXML requires it in a
    # run; the built-in FootnoteReference character style carries the superscript.
    return el(
        "w:r",
        None,
        el("w:rPr", None, el("w:rStyle", {"w:val": "FootnoteReference"}))
        + el("w:footnoteRef"),
    )


def _note_body_xml(paras: Sequence[Block], ctx: PartCtx) -> str:
    marker = _marker_xml()
    if len(paras) == 0:
        return el("w:p", None, marker)
    if paras[0].kind == "paragraph":
        # The placeholder rides as the first inline in the first paragraph.
        head = inject_after_p_pr(emit_blocks(paras[:1], 0, ctx), marker)
        rest = emit_blocks(paras[1:], 0, ctx) if len(paras) > 1 else ""
        return head + rest
    return el("w:p", None, marker) + emit_blocks(paras, 0, ctx)


def footnotes_xml(
    footnotes: Mapping[str, Sequence[Block]],
    ctx: PartCtx,
    extras: Sequence[str] = (),
) -> str:
    # Captured pseudo-notes (custom separators, keyed verbatim on import) win
    # over the synthesized minimal entries; when they exist, the synthesized
    # pair is NOT emitted, so w:id="-1" / w:id="0" each appear exactly once.
    if extras:
        sep = "".join(extras)
    else:
        sep = el(
            "w:footnote",
            {"w:type": "separator", "w:id": -1},
            el("w:p", None, el("w:r", None, el("w:separator"))),
        ) + el(
            "w:footnote",
            {"w:type": "continuationSeparator", "w:id": 0},
            el("w:p", None, el("w:r", None, el("w:continuationSeparator"))),
        )
    notes = ""
    for note_id, paras in footnotes.items():
        docx_id = re.sub(r"^fn", "", note_id)
        body = _note_body_xml(paras, ctx)
        notes += el("w:footnote", {"w:id": docx_id}, body)
    return XML_DECL + el("w:footnotes", WML_NS, sep + notes)
