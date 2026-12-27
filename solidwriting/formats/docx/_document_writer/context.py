# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Shared part context, bookmark markers, and document-wide id helpers."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from solidwriting.formats.docx.media_pack import MediaManager
from solidwriting.formats.docx.rel_writer import RelManager
from solidwriting.model.document import Block
from solidwriting.model.sdt import SdtProps


@dataclass(frozen=True, slots=True)
class ExportBookmarkMark:
    """
    One start/end marker anchored at a UTF-16 offset of a model block.

    ``tag`` selects the OOXML spelling: ``"bookmark"`` (the default, so every
    existing call site keeps its meaning) emits ``w:bookmarkStart/End``, while
    ``"comment"`` emits ``w:commentRangeStart/End`` plus, for an end, the
    ``w:commentReference`` run OOXML requires to show the balloon. ``"ins"``
    brackets a tracked insertion with ``w:ins`` open/close tags and ``"del"``
    is a self-contained point that restores a tracked deletion in place;
    ``"moveTo"``/``"moveFrom"`` are the move-tracking pair with the same two
    shapes.
    """

    id: int
    kind: Literal["start", "end", "point"]
    offset: int
    name: str | None = None
    tag: Literal[
        "bookmark",
        "comment",
        "ins",
        "del",
        "moveTo",
        "moveFrom",
        "moveToRange",
        "moveFromRange",
    ] = "bookmark"
    # Tracked-change attribution (ins/del/moveTo/moveFrom) - ECMA-376
    # CT_TrackChange.
    author: str = ""
    date: str | None = None
    # Point payload (del / moveFrom): it is not part of the document, so the
    # record carries it and the writer re-emits it verbatim - as w:delText for
    # a deletion, as w:t for a move-out (its runs stay CT_R).
    text: str = ""
    # ``w:moveFromRangeStart``/``w:moveToRangeStart`` id for the range pair
    # that brackets this move. OOXML writes the two markers as siblings of the
    # move element and pairs them on this id.
    range_id: str | None = None


@dataclass(frozen=True, slots=True)
class PartCtx:
    """
    Everything one emitted part (the body, or one header/footer band) needs:
    its relationship/media managers, the shared id allocators, and the
    document-wide registries (bookmarks, numIds, seen para/drawing ids).
    """

    rels: RelManager
    media: MediaManager
    warn: Callable[[str, str | None], None]
    sdts: Mapping[str, SdtProps]
    # Doc-wide unique ids for w:bookmarkStart / w:footnoteReference fallbacks.
    nextId: Callable[[], int]  # noqa: N815
    # model blockId -> bookmark start/end markers anchored there (body + bands).
    bookmarks_by_block: dict[str, list[ExportBookmarkMark]]
    # model list id -> OOXML-valid integer numId (shared with numbering.xml).
    list_id_map: Mapping[str, int]
    # Doc-wide set of already-emitted w14:paraId values (unique per document).
    seen_para_ids: set[str]
    # Same, for wp14:anchorId (drawing identity).
    seen_drawing_ids: set[str]
    # Header/footer parts: {page}/{pages} run text becomes live PAGE/NUMPAGES
    # fields. In the body those tokens stay literal text.
    field_tokens: bool | None = None
    # Heading blockId → displayed page number, from a layout pass.
    toc_pages: Mapping[str, int] | None = None
    # Band-part registrar for mid-document section breaks inside w:pPr/w:sectPr.
    add_band: AddBandPart | None = None
    # Ensure the heading block has a bookmark (synthesizing one if needed) and
    # return its name; ``None`` when the target block doesn't exist.
    ensure_toc_bookmark: Callable[[str], str | None] | None = None
    # The document's preserved ``TOC`` field instruction, re-emitted verbatim.
    toc_instruction: str | None = None
    # Custom (non-built-in) fields keyed by id.
    fields: Mapping[str, object] | None = None
    # model blockId -> comment range start/end markers anchored there. Defaulted
    # and LAST so every existing positional construction keeps its meaning; a
    # header/footer band ctx (which never sees comments) simply leaves it None.
    comment_marks_by_block: dict[str, list[ExportBookmarkMark]] | None = None
    # model blockId -> tracked-change markers anchored there (body + bands).
    revision_marks_by_block: dict[str, list[ExportBookmarkMark]] | None = None
    # Resolved inherited paragraph defaults per named style id ("" -> Normal).
    inherited_para_by_style: Mapping[str, Mapping[str, object]] | None = None
    # Register extra OPC parts (charts, embedded workbooks, diagram parts):
    # (part_path_without_leading_slash, content, optional_override_content_type).
    add_opc_part: Callable[[str, str | bytes, str | None], None] | None = None
    # Ensure a default extension mapping in [Content_Types].xml (e.g. "xlsx").
    ensure_content_extension: Callable[[str, str], None] | None = None
    # Allocate sequential part indices by category ("chart", "diagram").
    next_part_index: Callable[[str], int] | None = None


AddBandPart = Callable[[Sequence[Block], Literal["header", "footer"]], str]


def _sdt_id_at(path: tuple[str, ...] | None, depth: int) -> str | None:
    if path is None or depth >= len(path):
        return None
    return path[depth]


def drawing_id_attrs(drawing_id: object, ctx: PartCtx) -> dict[str, str]:
    anchor_id = getattr(drawing_id, "anchor_id", None)
    if not anchor_id or anchor_id in ctx.seen_drawing_ids:
        return {}
    ctx.seen_drawing_ids.add(anchor_id)
    a: dict[str, str] = {"wp14:anchorId": anchor_id}
    edit_id = getattr(drawing_id, "edit_id", None)
    if edit_id:
        a["wp14:editId"] = edit_id
    return a
