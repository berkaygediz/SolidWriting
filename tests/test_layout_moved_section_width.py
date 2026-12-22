# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Incremental layout must remeasure text moved between section widths."""

from dataclasses import replace

from test_layout_incremental import SECTION, doc_of, para

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import SectionBreak, SectionPatch


def test_moved_paragraph_across_section_remeasures_width() -> None:
    moving = para("words to wrap across sections " * 15, "moving")
    boundary = para("section boundary", "boundary")
    boundary = replace(
        boundary,
        style=replace(
            boundary.style,
            section_break=SectionBreak(
                type="nextPage", props=SectionPatch(page_width_px=816)
            ),
        ),
    )
    middle = tuple(para(f"middle {i}", f"middle-{i}") for i in range(12))
    before = para("before", "before")
    after = para("after", "after")
    doc = replace(
        doc_of(before, moving, *middle, boundary, after),
        section=replace(SECTION, page_width_px=400),
    )
    engine = create_layout_engine()
    engine.layout(doc)
    moved = replace(doc, blocks=(before, *middle, boundary, moving, after))

    assert engine.layout(moved) == create_layout_engine().layout(moved)


def test_dirty_section_boundary_change_remeasures_unedited_text() -> None:
    first = para("first", "first")
    moving = para("words to wrap across sections " * 15, "moving")
    last = para("last", "last")
    section_break = SectionBreak(type="nextPage", props=SectionPatch(page_width_px=816))
    old_last = replace(last, style=replace(last.style, section_break=section_break))
    doc = replace(doc_of(first, moving, old_last), section=replace(SECTION, page_width_px=400))
    engine = create_layout_engine()
    engine.layout(doc)
    new_first = replace(first, revision=1, style=replace(first.style, section_break=section_break))
    new_last = replace(last, revision=1)
    moved = replace(doc, blocks=(new_first, moving, new_last))

    assert engine.layout(
        moved, dirty_block_ids=("first", "last"), dirty_block_indices=(0, 2)
    ) == create_layout_engine().layout(moved)
