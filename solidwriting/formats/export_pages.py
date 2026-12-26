# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Bookmark-position and page-reference resolution for laid-out documents."""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Iterator, Sequence
from dataclasses import replace

from solidwriting.layout.layout_tree import LayoutTree, PlacedBlock
from solidwriting.model.document import Block, Document, TableBlock
from solidwriting.model.document import FieldSpecPageRef as PageRefSpec
from solidwriting.model.position import DocPosition

__all__ = ["resolve_page_refs"]


def _walk_blocks(blocks: Sequence[Block]) -> Iterator[Block]:
    """Every block in flow order, descending into tables and shape text."""
    for b in blocks:
        yield b
        rows = getattr(b, "rows", ())
        for row in rows:
            for cell in row.cells:
                yield from _walk_blocks(cell.blocks)
        body = getattr(b, "text", None)
        if body is not None:
            yield from _walk_blocks(body.blocks)


def _bookmark_positions(
    tree: LayoutTree, positions: set[DocPosition]
) -> dict[DocPosition, tuple[int, int, float]]:
    """Map body positions to page index, displayed number, and line top."""
    ids = {position.block_id for position in positions}
    lines: dict[str, list[tuple[int, int, int, float]]] = {}
    fallback: dict[str, tuple[int, int, float]] = {}

    def scan(blocks: tuple[PlacedBlock, ...], index: int, number: int) -> None:
        for block in blocks:
            if block.block_id in ids:
                fallback.setdefault(block.block_id, (index, number, block.y))
                for line in block.lines:
                    start = (
                        min(fragment.start_offset for fragment in line.fragments)
                        if line.fragments
                        else (line.empty_offset if line.empty_offset is not None else 0)
                    )
                    lines.setdefault(block.block_id, []).append(
                        (start, index, number, block.y + line.y)
                    )
            if block.table is not None:
                for row in block.table.rows:
                    for cell in row.cells:
                        scan(cell.blocks, index, number)

    for page in tree.pages:
        scan(page.blocks, page.index, page.number)

    # Repeated table headers can emit the same lines again on later pages.
    # Keep their first occurrence and order by logical offset for lookup.
    for block_id, block_lines in lines.items():
        first_by_start = {entry[0]: entry for entry in reversed(block_lines)}
        lines[block_id] = sorted(first_by_start.values(), key=lambda entry: entry[0])
    starts_by_block = {
        block_id: [entry[0] for entry in entries]
        for block_id, entries in lines.items()
    }
    result: dict[DocPosition, tuple[int, int, float]] = {}
    for position in positions:
        entries = lines.get(position.block_id)
        if entries:
            starts = starts_by_block[position.block_id]
            entry = entries[max(0, bisect_right(starts, position.offset) - 1)]
            result[position] = (entry[1], entry[2], entry[3])
        elif position.block_id in fallback:
            result[position] = fallback[position.block_id]
    return result


def resolve_page_refs(doc: Document, tree: LayoutTree) -> Document | None:
    """Rewrite PAGEREF field results to the page each bookmark starts on.

    A stored field caches its last computed result, which goes stale as soon as
    the document repaginates; OOXML refreshes those results when it saves. The
    page of a bookmark is only known after a layout pass, so the caller lays the
    document out once, asks this for the rewritten copy, and lays that out again.
    Returns ``None`` when the document has no page reference to update.
    """
    anchors: dict[str, DocPosition] = {}
    for field in (doc.fields or {}).values():
        spec = getattr(field, "spec", None)
        if not isinstance(spec, PageRefSpec):
            continue
        bookmark = (doc.bookmarks or {}).get(spec.bookmark)
        if bookmark is None:
            continue
        anchors[field.id] = bookmark.start
    if not anchors:
        return None
    positions = _bookmark_positions(tree, set(anchors.values()))
    resolved = {
        fid: str(positions[position][1])
        for fid, position in anchors.items()
        if position in positions
    }
    if not resolved:
        return None

    changed = False

    def rewrite(blocks: tuple[Block, ...]) -> tuple[Block, ...]:
        nonlocal changed
        out: list[Block] = []
        for b in blocks:
            if b.kind == "paragraph":
                runs = b.runs
                new_runs = tuple(
                    replace(r, text=resolved[r.style.field_id])
                    if r.style.field_id in resolved
                    else r
                    for r in runs
                )
                if new_runs != runs:
                    changed = True
                    # A rewritten result is new content, so the block revision has
                    # to move with it: the line cache is keyed by (id, revision)
                    # and would otherwise hand back the lines measured for the
                    # stale field text on the caller's second layout pass.
                    b = replace(b, runs=new_runs, revision=b.revision + 1)
            elif isinstance(b, TableBlock):
                rows = tuple(
                    replace(
                        row,
                        cells=tuple(
                            replace(cell, blocks=rewrite(cell.blocks))
                            for cell in row.cells
                        ),
                    )
                    for row in b.rows
                )
                b = replace(b, rows=rows)
            body = getattr(b, "text", None)
            if body is not None:
                blocks_ = rewrite(body.blocks)
                if blocks_ != body.blocks:
                    b = replace(b, text=replace(body, blocks=blocks_))
            out.append(b)
        return tuple(out)

    blocks = rewrite(doc.blocks)
    return replace(doc, blocks=blocks) if changed else None
