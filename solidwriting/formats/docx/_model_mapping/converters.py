# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""IR-to-model record and section geometry converters."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, cast

from solidwriting.formats.docx._model_mapping.defaults import PAGE_BORDER_STYLES
from solidwriting.formats.docx.types import (
    IRColumns,
    IRDocGrid,
    IRLineNumbering,
    IRPageBorders,
    IRTableCell,
)
from solidwriting.formats.docx.units import round2, twips_to_px
from solidwriting.model.document import (
    ColumnEntry,
    ColumnsSpec,
    DocGrid,
    LineNumbering,
    PageBorderEdge,
    PageBorders,
    TableCell,
)
from solidwriting.model.missing import MISSING, MissingType
from solidwriting.model.position import DocPosition


@dataclass(frozen=True, slots=True)
class RefPgSize:

    w: float
    h: float


@dataclass(frozen=True, slots=True)
class RefSectionOwn:

    line_numbering: IRLineNumbering | None = None
    page_number_start: int | None = None
    header_dist_twips: float | None = None
    footer_dist_twips: float | None = None


@dataclass(frozen=True, slots=True)
class NoteRef:

    docx_id: str
    note_id: str


@dataclass(frozen=True, slots=True)
class TocFieldRef:

    block_id: str
    instruction: str


@dataclass(frozen=True, slots=True)
class _BookmarkStart:

    name: str
    pos: DocPosition


@dataclass(frozen=True, slots=True)
class PlacedCell:
    """A model cell with its source IR (None for padding) and grid position -
    the border/shading pass needs the position; row spans make it non-trivial."""

    cell: TableCell
    ir: IRTableCell | None
    start_row: int
    start_col: int
    col_span: int


# ---------------------------------------------------------------------------
# Section geometry helpers (pure)


def ir_columns_to_model(c: IRColumns) -> ColumnsSpec:
    # OOXML default column gap is 720 twips (0.5") when w:space is absent.
    gap = 720.0 if c.space_twips is None else c.space_twips
    kw: dict[str, Any] = {"count": c.count, "gap_px": round2(twips_to_px(gap))}
    if c.sep:
        kw["sep"] = True
    if c.cols is not None and len(c.cols) == c.count:
        kw["cols"] = tuple(
            ColumnEntry(
                width_px=round2(twips_to_px(col.w_twips)),
                space_after_px=round2(twips_to_px(col.space_twips)),
            )
            for col in c.cols
        )
    return ColumnsSpec(**kw)


def ir_page_borders_to_model(b: IRPageBorders) -> PageBorders:

    def edge(e: Any) -> PageBorderEdge | None:
        if e is None:
            return None
        style = e.style if e.style in PAGE_BORDER_STYLES else "single"
        # ST_Border's w:sz range is 2..96 eighth-points (0.25..12pt).
        size_eighth_points = (
            min(96.0, max(2.0, e.sz)) if e.sz is not None else None
        )
        kw: dict[str, Any] = {
            "style": cast(Literal[
                "single", "double", "dashed", "dotted", "thick", "none"
            ], style),
            # w:sz is eighth-points
            "width_px": size_eighth_points / 6 if size_eighth_points is not None else 1.0,
            "color": "#000000" if (not e.color or e.color == "auto") else f"#{e.color}",
        }
        if e.space is not None:
            kw["space_px"] = round2((e.space * 96) / 72)  # w:space is points
        return PageBorderEdge(**kw)

    kw: dict[str, Any] = {
        "offset_from": cast(Literal["page", "text"], b.offset_from)
        if b.offset_from is not None
        else cast(Literal["page", "text"], "page"),
    }
    top = edge(b.top)
    if top:
        kw["top"] = top
    right = edge(b.right)
    if right:
        kw["right"] = right
    bottom = edge(b.bottom)
    if bottom:
        kw["bottom"] = bottom
    left = edge(b.left)
    if left:
        kw["left"] = left
    return PageBorders(**kw)


def ir_line_numbering_to_model(ln: IRLineNumbering) -> LineNumbering:
    kw: dict[str, Any] = {}
    if ln.count_by is not None:
        kw["count_by"] = ln.count_by
    if ln.start is not None:
        kw["start"] = ln.start
    if ln.restart is not None:
        kw["restart"] = ln.restart
    if ln.distance_twips is not None:
        kw["distance_px"] = round2(twips_to_px(ln.distance_twips))
    return LineNumbering(**kw)


def ir_doc_grid_to_model(g: IRDocGrid) -> DocGrid:
    """
    Pass-through: the IR and the model both keep twips (no unit conversion),
    so the values a file states round-trip exactly.
    """
    return DocGrid(
        type=g.type,
        line_pitch_twips=g.line_pitch_twips,
        char_space_twips=g.char_space_twips,
        present=g.present,
    )


def first_defined_shd(
    *layers: str | None | MissingType,
) -> str | None | MissingType:
    """
    Cell/table/table-style shading cascade pick: return the first
    layer that DEFINES shading - a fill string OR an explicit clear (``None``) -
    so a clear at a more-specific layer suppresses a fill inherited from a less
    specific one. ``MISSING`` means "this layer didn't touch shading" and is
    skipped.
    """
    for layer in layers:
        if layer is not MISSING:
            return layer
    return MISSING
