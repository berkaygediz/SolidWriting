# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for hidden-skip + section break.

Regression: a fully-hidden paragraph (w:vanish anchor - e.g. a bookmark) that
sits BEFORE a Next Page section break must not shift the break. The measure
pass drops hidden-layout-skip paragraphs, so ``measured[]`` is shorter than
``doc.blocks``; the placement walk must advance sections by each entry's DOC
index, not its measured index, or the break fires one block late and strands
the new section's first block (a TOC title) alone on its own page."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
)

# --- builders --------------------

CHAR: CharStyle = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA: ParaStyle = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION: SectionProps = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

n = 0


def para(text: str, style: dict[str, object] | None = None, hidden: bool = False) -> Paragraph:
    global n
    out = f"b{n}"
    n += 1
    return Paragraph(
        id=out,
        revision=0,
        runs=(Run(text=text, style=replace(CHAR, hidden=hidden)),),
        style=replace(PARA, **(style or {})),  # type: ignore[arg-type]
    )


def layout(blocks: list[Paragraph]) -> LayoutTree:
    return create_layout_engine().layout(Document(section=SECTION, blocks=tuple(blocks)))


def page_of(tree: LayoutTree, block_id: str) -> int:
    for pg in tree.pages:
        if any(b.block_id == block_id for b in pg.blocks):
            return pg.index
    return -1


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """
    Re-pin the measure seam to the deterministic shim for every test here and
    restore whatever context was installed (Python shares one process across
    test modules).
    """
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------


def test_keeps_the_new_sections_title_on_the_same_page_as_its_body_not_stranded_alone():
    """
    "keeps the new section's title on the same page as its body (not stranded alone)"
    """
    anchor = para("bookmark-anchor", None, True)  # fully hidden → dropped from measured[]
    cover = para(
        "cover text", {"section_break": SectionBreak(type="nextPage", props=SectionPatch())}
    )
    title = para("TABLE OF CONTENTS", {"page_break_before": True})  # section-1 first block
    list_item = para("Chapter 1 .... 1")
    tree = layout([anchor, cover, title, list_item])

    title_page = page_of(tree, title.id)
    list_page = page_of(tree, list_item.id)
    assert title_page > page_of(tree, cover.id)  # TOC section is on a fresh page
    assert list_page == title_page  # …and its list rides along with the heading


def test_still_pages_correctly_with_no_hidden_paragraph_control():
    """
    "still pages correctly with NO hidden paragraph (control)"
    """
    cover = para(
        "cover text", {"section_break": SectionBreak(type="nextPage", props=SectionPatch())}
    )
    title = para("TABLE OF CONTENTS", {"page_break_before": True})
    list_item = para("Chapter 1 .... 1")
    tree = layout([cover, title, list_item])
    assert page_of(tree, list_item.id) == page_of(tree, title.id)
    assert page_of(tree, title.id) > page_of(tree, cover.id)
