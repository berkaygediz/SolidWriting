# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared parse state, field tracking, and regex transcription for the DOCX parser."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from dataclasses import field as dc_field

from unified_libs.ooxml.chart_writer import ChartPayload
from unified_libs.ooxml.diagrams import DiagramPayload
from unified_libs.unicode_text.utf16 import u16_len
from unified_libs.xml.entities import XML_WS_CLASS as _XML_WS_CLASS

from solidwriting.formats.docx.theme import EMPTY_THEME, Theme
from solidwriting.formats.docx.types import (
    BookmarkMarker,
    CommentMarker,
    IRInline,
    IRInlineBreak,
    IRInlineRun,
    IRSdtProps,
    IRWatermark,
    RevisionMarker,
    WarningSink,
)
from solidwriting.model.document import FieldDef
from solidwriting.model.fields import is_custom_field_instruction, parse_field_instruction

# ---------------------------------------------------------------------------
# regex transcription (see the module docstring)

# ES `\s` set, inner (bracket-stripped) form: `io.xml.entities.XML_WS_CLASS`.
_WS_INNER = _XML_WS_CLASS[1:-1]
_WS_RUN = f"[{_WS_INNER}]+"  # \s+
_NOT_WS = f"[^{_WS_INNER}]"  # \S
# `\b` over the ASCII `\w` = [0-9A-Za-z_]. A Python `\b` treats every
# Unicode letter as a word character and so would miss `ページPAGE`.
_WB = r"(?<![0-9A-Za-z_])"
_WA = r"(?![0-9A-Za-z_])"

_RE_PAGEREF = re.compile(_WB + "PAGEREF" + _WS_RUN + r'("[^"]+"' + "|" + _NOT_WS + "+)")
_RE_HYPERLINK = re.compile(
    _WB + "HYPERLINK" + _WS_RUN + r"\\" + "l" + _WS_RUN + r'("[^"]+"' + "|" + _NOT_WS + "+)"
)
_RE_TOC = re.compile(_WB + "TOC" + _WA)
_RE_TOC_ANCHOR = re.compile(r"_Toc[0-9]+", re.IGNORECASE)
_RE_GD_FMLA = re.compile(r"val" + _WS_RUN + r"(-?[0-9]+)")
_RE_VML_SPT = re.compile(r"_t([0-9]+)")
_RE_VML_LEN = re.compile(r"(-?[0-9.]+)(pt|px|in|cm|mm|pc)?")
# Hexadecimal parser: skip whitespace, optional sign, optional 0x.
_RE_INT_HEX = re.compile(f"[{_WS_INNER}]*([+-]?)(?:0[xX])?([0-9a-fA-F]+)")


# ---------------------------------------------------------------------------
# Parse state


@dataclass(slots=True)
class FieldTrack:
    """
    Tracks custom (host-resolvable, non-built-in) complex fields at BLOCK
    scope - the per-paragraph :class:`FieldState` resets each paragraph, but a
    field's result can span many blocks (begin in block 1, end in block N).
    """

    # Global complex-field nesting depth (begin++/end--), spanning paragraphs.
    depth: int = 0
    # Instruction text of the current top-level (depth-1) field, accumulated.
    top_instr: str = ""
    # field id of the current top-level field IF it's a custom field, else None.
    open_id: str | None = None
    # field id to stamp on the block currently being built - the field open when
    # the block started, or one that opened during it (kept set through the
    # block that closes the field).
    mark_block: str | None = None
    next_id: int = 0
    registry: dict[str, FieldDef] = dc_field(default_factory=dict)


@dataclass(slots=True)
class ParseCtx:

    warnings: WarningSink
    # Header/footer mode: PAGE / NUMPAGES fields become live {page}/{pages}
    # tokens (the layout substitutes them per page). In the body, fields keep
    # their cached result text - a TOC's "page 5" should stay "5".
    field_tokens: bool
    # Content-control registry filled as w:sdt elements are parsed; shared
    # across body and band parts so ids never collide.
    sdts: dict[str, IRSdtProps]
    # Capture non-built-in complex fields into a model field registry + stamp
    # the result blocks' field_id. True for the body only - bands/footnotes keep
    # their cached result flattened (custom fields live in the body).
    track_fields: bool
    # Block-scoped complex-field tracker - survives across paragraphs.
    field_track: FieldTrack
    theme: Theme = EMPTY_THEME
    # Optional relId -> part XML text resolver for linked drawing parts (charts).
    part_resolver: Callable[[str], str | None] | None = None
    # Optional diagram data relId -> drawing*.xml text resolver for Diagram.
    diagram_resolver: Callable[[str], str | None] | None = None
    # Optional relId -> full ChartPayload resolver (chart, style, colors, embedded xlsx).
    chart_package_resolver: Callable[[str], ChartPayload | None] | None = None
    # Optional (dm, lo, qs, cs) relIds -> full 5-part DiagramPayload resolver.
    diagram_package_resolver: (
        Callable[[str, str | None, str | None, str | None], DiagramPayload | None] | None
    ) = None
    next_sdt: int = 0
    # OOXML's Design > Watermark, captured while walking a header's ``w:pict``
    # runs and hoisted OUT of the block stream (document-wide, not a body shape).
    # First one wins; mapped to ``Document.watermark``.
    watermark: IRWatermark | None = None
    # Ids of the block-level w:sdt ancestors currently open (outer→inner),
    # stamped onto each block as `sdt_path`.
    block_sdt_stack: list[str] = dc_field(default_factory=list)
    # Ids of the inline w:sdt ancestors currently open (outer→inner),
    # snapshotted onto each run created by `parse_run` as `sdt_path`.
    inline_sdt_stack: list[str] = dc_field(default_factory=list)
    # Bookmark names seen between paragraphs, attached to the NEXT paragraph.
    pending_bookmarks: list[str] = dc_field(default_factory=list)
    # Bookmark names collected inside the paragraph currently being walked.
    current_bookmarks: list[str] | None = None
    # Block-level bookmark markers, attached at offset 0 of the NEXT paragraph.
    pending_markers: list[BookmarkMarker] = dc_field(default_factory=list)
    # Bookmark markers (start/end + offset) inside the paragraph being walked.
    current_markers: list[BookmarkMarker] | None = None
    # Block-level comment range markers, attached at offset 0 of the NEXT
    # paragraph (OOXML closes the previous range and opens the next one between
    # the two paragraphs).
    pending_comment_markers: list[CommentMarker] = dc_field(default_factory=list)
    # Comment range markers inside the paragraph being walked.
    current_comment_markers: list[CommentMarker] | None = None
    # Block-level tracked-change markers, attached at offset 0 of the NEXT
    # paragraph (a w:ins/w:del that wraps whole paragraphs sits between them).
    pending_revision_markers: list[RevisionMarker] = dc_field(default_factory=list)
    # Tracked-change markers inside the paragraph being walked.
    current_revision_markers: list[RevisionMarker] | None = None
    # Open ``w:moveFromRangeStart``/``w:moveToRangeStart`` ids per side (0 =
    # moveFrom, 1 = moveTo), innermost last - the same nesting
    # ``move_range`` tracks. A move element takes the innermost open id of its
    # own side; the End marker closes the matching pair.
    open_move_ranges: list[list[str]] = dc_field(
        default_factory=lambda: [[], []]
    )


@dataclass(slots=True)
class FieldState:

    depth: int = 0
    instr: str = ""
    # True between "separate" and "end" when the field became a token - the
    # cached result runs must not ALSO be emitted.
    suppress_result: bool = False
    # Set between "separate" and "end" for a PAGEREF field: the bookmark it
    # points at. Its cached result runs (the page number) are tagged with this
    # in-document anchor so a TOC whose entries are plain text + a PAGEREF (no
    # surrounding hyperlink) still maps each entry to their heading.
    pageref_anchor: str | None = None
    # The verbatim instrText of a `TOC` field in this paragraph (first one
    # wins) - surfaced on IRParagraph.toc_field so a headless render can anchor
    # a built TOC.
    toc_instr: str | None = None
    # Set between "separate" and "end" for a built-in inline field whose cached
    # result we keep (DATE/TIME/IF): the field id stamped on those result runs.
    result_field_id: str | None = None
    # w:dirty from the BEGIN marker: the cached result is stale, so OOXML refreshes
    # it on open. Carried onto the FieldDef and re-emitted on the begin marker.
    dirty: bool = False


def _new_field_track() -> FieldTrack:
    return FieldTrack()


def _new_ctx(
    warnings: WarningSink,
    field_tokens: bool,
    sdts: dict[str, IRSdtProps],
    track_fields: bool,
    next_sdt: int = 0,
    theme: Theme = EMPTY_THEME,
    part_resolver: Callable[[str], str | None] | None = None,
    diagram_resolver: Callable[[str], str | None] | None = None,
    chart_package_resolver: Callable[[str], ChartPayload | None] | None = None,
    diagram_package_resolver: (
        Callable[[str, str | None, str | None, str | None], DiagramPayload | None] | None
    ) = None,
) -> ParseCtx:
    return ParseCtx(
        warnings=warnings,
        field_tokens=field_tokens,
        sdts=sdts,
        track_fields=track_fields,
        field_track=_new_field_track(),
        next_sdt=next_sdt,
        theme=theme,
        part_resolver=part_resolver,
        diagram_resolver=diagram_resolver,
        chart_package_resolver=chart_package_resolver,
        diagram_package_resolver=diagram_package_resolver,
    )


def decide_custom_field(ctx: ParseCtx, dirty: bool = False) -> None:
    """
    Open a custom field if the just-completed top-level instruction is a
    non-built-in one (idempotent - only the first call per field, e.g. at
    `separate`, opens it).

    `dirty` is the w:dirty flag read off that field's own BEGIN marker, so a
    stale cached result is announced no matter which kind of field it is.
    """
    ft = ctx.field_track
    if ft.open_id is not None or not is_custom_field_instruction(ft.top_instr):
        return
    fid = f"field{ft.next_id}"
    ft.next_id += 1
    ft.registry[fid] = FieldDef(
        kind="custom",
        id=fid,
        instruction=ft.top_instr,
        name=parse_field_instruction(ft.top_instr).name,
        dirty=dirty,
    )
    ft.open_id = fid
    ft.mark_block = fid


def inline_offset(out: list[IRInline] | tuple[IRInline, ...]) -> int:
    """UTF-16 offset accumulated so far in a paragraph's inline list (runs count
    their text; a soft break occupies one offset; images contribute nothing).
    measured with :func:`unified_libs.unicode_text.utf16.u16_len`."""
    n = 0
    for inl in out:
        if isinstance(inl, IRInlineRun):
            n += u16_len(inl.text)
        elif isinstance(inl, IRInlineBreak):
            n += 1
    return n
