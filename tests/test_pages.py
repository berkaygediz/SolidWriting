# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for solidwriting.layout.pages."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.layout.pages import PageBlockRef, get_pages, index_on_page, page_of_block
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(block_id: str, text: str, extra: dict[str, object] | None = None) -> Paragraph:
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=replace(PARA, **(extra or {})),  # type: ignore[arg-type]
    )


def three_page_doc(section: dict[str, object] | None = None) -> Document:
    return Document(
        section=replace(SECTION, **(section or {})),  # type: ignore[arg-type]
        blocks=(
            para("a", "page one"),
            para("b", "page two", {"page_break_before": True}),
            para("c", "page three", {"page_break_before": True}),
        ),
    )


# ---------------------------------------------------------------------------


def test_returns_one_page_info_per_page_with_the_placed_block_ids():
    """
    "returns one PageInfo per page with the placed block ids"
    """
    pages = get_pages(three_page_doc())
    assert len(pages) == 3
    assert [p.block_ids for p in pages] == [("a",), ("b",), ("c",)]


def test_carries_page_geometry_and_1_based_numbering():
    """
    "carries page geometry and 1-based numbering"
    """
    pages = get_pages(three_page_doc())
    assert [p.number for p in pages] == [1, 2, 3]
    assert [p.index for p in pages] == [0, 1, 2]

    p0 = pages[0]
    assert p0.width_px == 816
    assert p0.height_px == 1056
    assert p0.margin_px == PageMargins(top=96, right=96, bottom=96, left=96)


def test_honors_section_page_number_start_on_the_displayed_number():
    """
    "honors section pageNumberStart on the displayed number"
    """
    pages = get_pages(three_page_doc({"page_number_start": 5}))
    assert [p.number for p in pages] == [5, 6, 7]


# ---------------------------------------------------------------------------


def test_returns_the_displayed_page_number_a_block_first_appears_on():
    """
    "returns the displayed page number a block first appears on"
    """
    d = three_page_doc()
    assert page_of_block(d, "a") == 1
    assert page_of_block(d, "c") == 3


def test_returns_none_for_a_block_that_is_not_placed():
    """
    Returns None for a block that is not placed.
    """
    assert page_of_block(three_page_doc(), "missing") is None


# ---------------------------------------------------------------------------


def test_reports_a_blocks_page_index_and_order_among_that_pages_blocks():
    """
    "reports a block's page index and order among that page's blocks"
    """
    pages = get_pages(three_page_doc())
    assert index_on_page(pages, "a") == PageBlockRef(index=0, order=0)
    assert index_on_page(pages, "c") == PageBlockRef(index=2, order=0)


def test_finds_the_order_for_multiple_blocks_on_the_same_page():
    """
    "finds the order for multiple blocks on the same page"
    """
    # Two blocks share page 1 (no break between a2 and a1).
    pages = get_pages(
        Document(
            section=SECTION,
            blocks=(
                para("a1", "one"),
                para("a2", "two"),
                para("b", "next", {"page_break_before": True}),
            ),
        )
    )
    assert index_on_page(pages, "a2") == PageBlockRef(index=0, order=1)
    assert index_on_page(pages, "b") == PageBlockRef(index=1, order=0)


def test_returns_none_for_an_unplaced_block():
    """
    Returns None for an unplaced block.
    """
    assert index_on_page(get_pages(three_page_doc()), "missing") is None
