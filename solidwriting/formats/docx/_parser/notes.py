# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Footnote and endnote part parsing for the DOCX parser."""

from __future__ import annotations

from unified_libs.xml.emitter import stringify_verbatim

from solidwriting.formats.docx._parser.blocks import walk_blocks
from solidwriting.formats.docx._parser.state import _new_ctx
from solidwriting.formats.docx.types import IRBlock, IRSdtProps, WarningSink
from solidwriting.formats.docx.xml import attr, children, els, parse_xml, root_el


def parse_footnotes_xml(
    xml_text: str,
    part_name: str,
    warnings: WarningSink,
    sdts: dict[str, IRSdtProps] | None = None,
    extras_out: list[str] | None = None,
) -> dict[str, list[IRBlock]]:
    """Parse ``footnotes.xml`` into block stories keyed by footnote id.

    The standard separator and continuation pseudo-notes (negative ids or a
    type attribute) are skipped. Each note's leading ``w:footnoteRef``
    placeholder is dropped because the engine paints the number.

    ``extras_out``, when given, collects the raw XML of the skipped
    pseudo-notes verbatim (keeping node local-name, ``w:type`` and ``w:id``).
    Capture is cosmetic: if any entry fails to serialize, the whole list is
    abandoned so the export falls back to the synthesized minimal separator
    entries - exactly the behavior this had before capture existed.
    """
    registry: dict[str, IRSdtProps] = {} if sdts is None else sdts
    out: dict[str, list[IRBlock]] = {}
    root = root_el(parse_xml(xml_text, part_name), "w:footnotes")
    if root is None:
        return out
    ctx = _new_ctx(
        warnings,
        field_tokens=False,
        sdts=registry,
        track_fields=False,
        next_sdt=len(registry),
    )
    capture: list[str] | None = [] if extras_out is not None else None
    for note in els(root, "w:footnote"):
        fn_id = attr(note, "w:id")
        if fn_id is None:
            continue
        if attr(note, "w:type"):
            # Pseudo-notes ("separator" | "continuationSeparator" | ...), not
            # real footnotes. Keep them verbatim for the round trip; on any
            # serializer failure abandon the capture entirely (see docstring).
            if capture is not None:
                try:
                    capture.append(stringify_verbatim(note))
                except Exception:
                    capture = None  # verbatim capture is cosmetic - never block import
            continue
        blocks: list[IRBlock] = []
        walk_blocks(children(note), blocks, ctx)
        out[fn_id] = blocks
    if extras_out is not None and capture:
        extras_out.extend(capture)
    return out


def parse_endnotes_xml(
    xml_text: str,
    part_name: str,
    warnings: WarningSink,
    sdts: dict[str, IRSdtProps] | None = None,
    extras_out: list[str] | None = None,
) -> dict[str, list[IRBlock]]:
    """Parse ``endnotes.xml`` into block stories keyed by endnote id.

    This mirrors :func:`parse_footnotes_xml`. Endnotes lay out at the end of
    the document rather than at each page bottom; the IR is identical.
    ``extras_out`` behaves exactly as it does in :func:`parse_footnotes_xml`.
    """
    registry: dict[str, IRSdtProps] = {} if sdts is None else sdts
    out: dict[str, list[IRBlock]] = {}
    root = root_el(parse_xml(xml_text, part_name), "w:endnotes")
    if root is None:
        return out
    ctx = _new_ctx(
        warnings,
        field_tokens=False,
        sdts=registry,
        track_fields=False,
        next_sdt=len(registry),
    )
    capture: list[str] | None = [] if extras_out is not None else None
    for note in els(root, "w:endnote"):
        en_id = attr(note, "w:id")
        if en_id is None:
            continue
        if attr(note, "w:type"):
            # Pseudo-notes, not real endnotes. Keep them verbatim for the round
            # trip; on any serializer failure abandon the capture entirely.
            if capture is not None:
                try:
                    capture.append(stringify_verbatim(note))
                except Exception:
                    capture = None  # verbatim capture is cosmetic - never block import
            continue
        blocks: list[IRBlock] = []
        walk_blocks(children(note), blocks, ctx)
        out[en_id] = blocks
    if extras_out is not None and capture:
        extras_out.extend(capture)
    return out
