# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Copy model blocks for a paste, minting fresh identity for every node."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import cast

from solidwriting.model.document import (
    Block,
    CustomBlock,
    EquationBlock,
    ImageBlock,
    Paragraph,
    ShapeBlock,
    ShapeGroup,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ids import fresh_id

__all__ = ["clone_block", "clone_blocks"]

IdFactory = Callable[[], str]


def _clone_paragraph(block: Paragraph, new_id: IdFactory) -> Paragraph:
    return replace(block, id=new_id(), revision=0)


def _clone_cell(cell: TableCell, new_id: IdFactory) -> TableCell:
    return replace(cell, id=new_id(), blocks=clone_blocks(cell.blocks, new_id))


def _clone_row(row: TableRow, new_id: IdFactory) -> TableRow:
    return replace(row, cells=tuple(_clone_cell(cell, new_id) for cell in row.cells))


def _clone_group(group: ShapeGroup, new_id: IdFactory) -> ShapeGroup:
    children = tuple(
        replace(child, shape=cast(ShapeBlock, clone_block(child.shape, new_id)))
        for child in group.children
    )
    return replace(group, children=children)


def _clone_text(text: ShapeTextBody, new_id: IdFactory) -> ShapeTextBody:
    return replace(text, blocks=tuple(_clone_paragraph(p, new_id) for p in text.blocks))


def clone_block(block: Block, new_id: IdFactory = fresh_id) -> Block:
    """Return a deep-enough copy of ``block`` with new ids and revision 0.

    ``new_id`` is called once per node that carries an id - the block itself,
    every table cell, and every shape inside a group or text body - so a pasted
    copy shares no identity with its source. Run/text/style values are immutable
    and shared. An unhandled block kind raises instead of silently sharing an
    id, so a new block type cannot slip through unnoticed.
    """
    if isinstance(block, (Paragraph, ImageBlock, EquationBlock, CustomBlock)):
        return replace(block, id=new_id(), revision=0)
    if isinstance(block, TableBlock):
        return replace(
            block,
            id=new_id(),
            revision=0,
            rows=tuple(_clone_row(row, new_id) for row in block.rows),
        )
    if isinstance(block, ShapeBlock):
        group = None if block.group is None else _clone_group(block.group, new_id)
        text = None if block.text is None else _clone_text(block.text, new_id)
        return replace(block, id=new_id(), revision=0, group=group, text=text)
    raise TypeError(f"clone_block: unsupported block kind {type(block).__name__}")


def clone_blocks(blocks: Iterable[Block], new_id: IdFactory = fresh_id) -> tuple[Block, ...]:
    """Clone every block, in order."""
    return tuple(clone_block(block, new_id) for block in blocks)
