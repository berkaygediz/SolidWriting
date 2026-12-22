# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Compute table-of-contents entries and page numbers from layout."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree, PlacedBlock
from solidwriting.model.document import CharStyle, Document, Paragraph
from solidwriting.model.ops import (
    DeleteRangeOp,
    InsertTextOp,
    Op,
    delete_in_runs,
    insert_text_in_runs,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.text import body_paragraphs, style_at_runs, text_of_runs
from solidwriting.model.toc import (
    TocRefreshResult,
    _transform_paragraph_blocks,
    refresh_toc_entries,
    toc_entry_paragraphs,
    toc_entry_target_ids,
    toc_page_number_match,
)

__all__ = [
    "TocEdit",
    "TocRecalcResult",
    "TocRefreshResult",
    "compute_toc_edits",
    "compute_toc_edits_with_layout",
    "page_of_block_map",
    "recalc_toc",
    "refresh_toc",
    "refresh_toc_entries",
    "toc_edits_to_ops",
    "toc_entry_candidates",
    "toc_refresh_notice",
]


@dataclass(frozen=True, slots=True)
class TocEdit:

    #: The TOC paragraph's block id.
    block_id: str
    #: Offset of the first digit in the paragraph's flat text (UTF-16 units).
    start: int
    #: Offset just past the last digit (UTF-16 units).
    end: int
    #: New page-number string.
    text: str
    #: Resolved char style at ``start`` - carried so ``insertText`` keeps the
    style: CharStyle | None = None


@dataclass(frozen=True, slots=True)
class TocRecalcResult:

    doc: Document
    changed: int


def page_of_block_map(tree: LayoutTree) -> dict[str, int]:
    """Map each block id to the displayed page number of the first page it appears on.

    Only body blocks are considered, but the scan recurses into table cells so
    headings inside tables resolve too.
    """
    page_of_block: dict[str, int] = {}

    def scan(blocks: tuple[PlacedBlock, ...], page_num: int) -> None:
        for pb in blocks:
            if pb.block_id not in page_of_block:
                page_of_block[pb.block_id] = page_num
            if pb.table is not None:
                for row in pb.table.rows:
                    for cell in row.cells:
                        scan(cell.blocks, page_num)

    for pg in tree.pages:
        scan(pg.blocks, pg.number)
    return page_of_block


def _anchor_of(paragraph: Paragraph) -> str | None:
    for r in paragraph.runs:
        link = r.style.link
        if link is not None and link.startswith("#"):
            return link[1:]
    return None


def toc_entry_candidates(doc: Document) -> tuple[Paragraph, ...]:
    """Every body paragraph that looks like a TOC entry (including tables/shapes).

    Candidates are ``tocEntry``-styled paragraphs and imported
    ``label<separator><number>`` rows whose text carries a cached page number.
    """
    return toc_entry_paragraphs(doc)


def compute_toc_edits(doc: Document, tree: LayoutTree) -> tuple[TocEdit, ...]:
    """
    Compute the page-number edits for every TOC entry, given a layout tree.
    Pure: mutates nothing. Returns ``()`` when every entry is already current.
    The page numbers come from ``tree``, but the offsets are computed against
    ``doc`` - pass an un-baked doc with a baked tree to build edits that apply to
    the un-baked head.
    """
    page_of_block = page_of_block_map(tree)
    edits: list[TocEdit] = []
    for b in body_paragraphs(doc):
        full = text_of_runs(b.runs)
        match = toc_page_number_match(doc, full)
        if match is None:
            continue
        targets = toc_entry_target_ids(b, doc)
        if not targets:
            continue
        target_id = next(
            (target for target in targets if target in page_of_block), None
        )
        if target_id is None:
            continue  # dangling entry: heading was deleted
        num = page_of_block[target_id]
        if match.group(1) == str(num):
            continue  # already current
        num_start = u16_len(full[: match.start(1)])
        style = style_at_runs(b.runs, num_start)
        if style is None:  # Fall back to the first run's style.
            style = b.runs[0].style if b.runs else None
        edits.append(
            TocEdit(
                block_id=b.id,
                start=num_start,
                end=num_start + u16_len(match.group(1)),
                text=str(num),
                style=style,
            )
        )
    return tuple(edits)


def compute_toc_edits_with_layout(
    doc: Document, tree: LayoutTree | None = None
) -> tuple[TocEdit, ...]:
    """Lay the document out internally (unless ``tree`` is supplied), then compute edits.

    Convenience for headless callers. The caller MUST have run
    ``install_measure_host()`` first: the layout engine measures text, which
    needs the measure context, and the host install is synchronous. This
    module deliberately does not call it.
    """
    if tree is None:
        tree = create_layout_engine().layout(doc)
    return compute_toc_edits(doc, tree)


def toc_edits_to_ops(edits: tuple[TocEdit, ...]) -> tuple[Op, ...]:
    """The same delete+insert op pair the editor emits for each edit."""
    ops: list[Op] = []
    for e in edits:
        ops.append(DeleteRangeOp(block_id=e.block_id, start=e.start, end=e.end))
        ops.append(
            InsertTextOp(
                at=DocPosition(block_id=e.block_id, offset=e.start),
                text=e.text,
                style=e.style,
            )
        )
    return tuple(ops)


def _apply_toc_edits(doc: Document, edits: tuple[TocEdit, ...]) -> Document:
    by_block: dict[str, list[TocEdit]] = {}
    for edit in edits:
        by_block.setdefault(edit.block_id, []).append(edit)

    def update(paragraph: Paragraph) -> Paragraph:
        items = by_block.get(paragraph.id)
        if not items:
            return paragraph
        runs = paragraph.runs
        for edit in sorted(items, key=lambda e: e.start, reverse=True):
            style = style_at_runs(runs, edit.start)
            if style is None:
                style = edit.style
            if style is None and runs:
                style = runs[0].style
            runs = delete_in_runs(runs, edit.start, edit.end)
            runs = insert_text_in_runs(runs, edit.start, edit.text, style)
        return replace(paragraph, runs=runs, revision=paragraph.revision + 1)

    blocks, changed = _transform_paragraph_blocks(doc.blocks, update)
    return replace(doc, blocks=blocks) if changed else doc


def recalc_toc(doc: Document, tree: LayoutTree | None = None) -> TocRecalcResult:
    """
    Lay out, compute edits, and apply them to the model. Returns the updated
    document and the number of entries changed. For the stateless route. The
    caller MUST have run ``install_measure_host()`` first (see
    :func:`compute_toc_edits_with_layout`).
    """
    edits = compute_toc_edits_with_layout(doc, tree)
    if len(edits) == 0:
        return TocRecalcResult(doc=doc, changed=0)
    next_doc = _apply_toc_edits(doc, edits)
    return TocRecalcResult(doc=next_doc, changed=len(edits))


def refresh_toc(
    doc: Document,
    *,
    tree: LayoutTree | None = None,
    pages: Mapping[str, int | str] | None = None,
    layout: bool = True,
) -> TocRefreshResult:
    """Refresh TOC heading labels/targets and cached page numbers.

    With ``layout=True`` (the default) and no ``pages``/``tree`` supplied, the
    document is laid out once to resolve page numbers. Pass ``layout=False``
    for a pure model refresh (labels/targets only), or pass a pre-built
    ``tree``/``pages`` map to reuse an export layout pass.
    """
    page_map: Mapping[str, int | str] | None = pages
    if page_map is None and layout:
        if tree is None:
            tree = create_layout_engine().layout(doc)
        page_map = page_of_block_map(tree)
    return refresh_toc_entries(doc, pages=page_map)


def toc_refresh_notice(result: TocRefreshResult) -> str | None:
    """Human-readable notice for a UI flash/notification, or ``None`` if unchanged."""
    if result.changed == 0:
        return None
    parts: list[str] = []
    if result.added:
        parts.append(f"{result.added} added")
    if result.removed:
        parts.append(f"{result.removed} removed")
    if result.headings_changed:
        parts.append(
            f"{result.headings_changed} heading"
            f"{'' if result.headings_changed == 1 else 's'}"
        )
    if result.pages_changed:
        parts.append(
            f"{result.pages_changed} page number"
            f"{'' if result.pages_changed == 1 else 's'}"
        )
    detail = ", ".join(parts) if parts else f"{result.changed} changes"
    return f"Table of contents updated ({detail})."
