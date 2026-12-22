# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Document-order list numbering shared by layout and export."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .document import Block, Paragraph, TableBlock
from .lists import ListDefinition, ListLevel, marker_text

__all__ = ["NumberedMarker", "number_paragraphs"]


@dataclass(frozen=True, slots=True)
class NumberedMarker:
    """A list paragraph's rendered label plus the paragraph and level behind it."""

    text: str
    block: Paragraph
    level: ListLevel


def _materialize_counters(
    defn: ListDefinition, stack: Sequence[int | None]
) -> list[int]:
    out: list[int] = []
    for k, v in enumerate(stack):
        if v is not None:
            out.append(v)
            continue
        idx = min(k, len(defn.levels) - 1)
        out.append(defn.levels[idx].start if idx >= 0 else 1)
    return out


def _level_of(p: Paragraph, lists: Mapping[str, ListDefinition]) -> ListLevel | None:
    ref = p.style.list
    if ref is None:
        return None
    defn = lists.get(ref.list_id)
    if defn is None or not defn.levels:
        return None
    # A document may cite a level past the definition; clamp like the engine.
    return defn.levels[min(ref.level, len(defn.levels) - 1)]


def number_paragraphs(
    blocks: Sequence[Block],
    lists: Mapping[str, ListDefinition],
) -> dict[str, NumberedMarker]:
    """
    Paragraph id -> label for every numbered paragraph, in reading order.

    Paragraphs whose label formats to nothing (bullets of an empty pattern, and
    any other empty ``lvlText``) are absent, matching the engine: an empty
    label is not a marker.
    """
    counters: dict[str, list[int | None]] = {}
    out: dict[str, NumberedMarker] = {}

    def number_paragraph(p: Paragraph) -> None:
        ref = p.style.list
        lvl = _level_of(p, lists)
        if ref is None or lvl is None:
            return
        defn = lists.get(ref.list_id)
        if defn is None:
            return
        stack = counters.get(ref.list_id)
        if stack is None:
            stack = []
            counters[ref.list_id] = stack
        # The counter is the previous level's value, or one below the level
        # start, plus one.
        while len(stack) <= ref.level:
            stack.append(None)
        prev = stack[ref.level]
        stack[ref.level] = (lvl.start - 1 if prev is None else prev) + 1
        del stack[ref.level + 1 :]
        text = marker_text(defn, ref.level, _materialize_counters(defn, stack))
        if not text:
            return
        out[p.id] = NumberedMarker(text=text, block=p, level=lvl)

    def number_blocks(section: Sequence[Block]) -> None:
        for b in section:
            if isinstance(b, Paragraph):
                number_paragraph(b)
            elif isinstance(b, TableBlock):
                for row in b.rows:
                    for cell in row.cells:
                        number_blocks(cell.blocks)

    number_blocks(blocks)
    return out
