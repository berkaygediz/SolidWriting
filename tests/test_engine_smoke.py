# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the layout engine + its query layers.

All measurement goes through the deterministic default shim in
``solidwriting.layout.metrics`` (width = UTF-16 units x size x 0.5), so no font engine is
required."""

from __future__ import annotations

from dataclasses import replace

import pytest

from solidwriting.layout.engine import LayoutOptions, create_layout_engine
from solidwriting.layout.layout_tree import PlacedBlock
from solidwriting.layout.page_groups import (
    PageGroup,
    compute_page_groups,
    delete_page_group_ops,
    group_start_indices,
    pin_page_break_before_ops,
    reorder_page_groups_ops,
)
from solidwriting.layout.pages import PageBlockRef, get_pages, index_on_page, page_of_block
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
from solidwriting.model.ops import InsertBlockOp, RemoveBlockOp, SetParaStyleOp

SECTION = SectionProps(
    page_width_px=816.0,
    page_height_px=1056.0,
    margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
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


def para(block_id: str, text: str, *, style: ParaStyle | None = None) -> Paragraph:
    """Para."""
    return Paragraph(
        id=block_id,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=style if style is not None else PARA,
    )


def doc_of(*blocks: Paragraph) -> Document:
    """A single-section document over SECTION."""
    return Document(section=SECTION, blocks=tuple(blocks))


def story(count: int) -> Document:
    """``count`` short paragraphs - enough to paginate."""
    return doc_of(*[para(f"p{i}", f"paragraph {i}") for i in range(count)])


def block_text(block: PlacedBlock) -> str:
    """Every fragment of every line of a placed block, concatenated."""
    return "".join(f.text for line in block.lines for f in line.fragments)


# ---------------------------------------------------------------------------
# Engine


def test_lays_out_a_single_paragraph_at_the_content_box_origin():
    tree = create_layout_engine().layout(doc_of(para("p1", "hello")))
    assert len(tree.pages) == 1
    page = tree.pages[0]
    assert (page.index, page.number) == (0, 1)
    assert (page.width_px, page.height_px) == (816.0, 1056.0)
    assert page.content_top_px == 96.0
    assert page.content_bottom_px == 960.0
    assert len(page.blocks) == 1
    placed = page.blocks[0]
    assert placed.block_id == "p1"
    assert (placed.x, placed.y) == (96.0, 96.0)
    assert block_text(placed) == "hello"
    assert placed.lines[0].height > 0


def test_a_long_story_paginates_into_sequential_pages():
    tree = create_layout_engine().layout(story(200))
    assert len(tree.pages) > 1
    assert [p.index for p in tree.pages] == list(range(len(tree.pages)))
    assert [p.number for p in tree.pages] == list(range(1, len(tree.pages) + 1))
    # Reading order: page 0 opens with the first block, and every block lands
    # somewhere (a block split across a boundary is listed on each page).
    assert tree.pages[0].blocks[0].block_id == "p0"
    seen = {b.block_id for p in tree.pages for b in p.blocks}
    assert seen == {f"p{i}" for i in range(200)}
    # Pages fill top-down: no block starts above its page's content box.
    for page in tree.pages:
        for b in page.blocks:
            assert b.y >= page.content_top_px - 1e-9


def test_engine_layout_is_stable_across_cached_relayouts_evict_and_reset():
    doc = story(60)
    engine = create_layout_engine()
    first = engine.layout(doc)
    # Tier 1-4 caches are warm on the second pass; the tree must be identical.
    assert engine.layout(doc) == first
    # Evicting one block and resetting everything rebuilds the SAME tree.
    engine.evict(doc.blocks[0].id)
    assert engine.layout(doc) == first
    engine.reset()
    assert engine.layout(doc) == first


def test_raw_band_layout_keeps_field_tokens_literal():
    """rawBand renders the band RAW ({page} literal, real block ids)."""
    section = replace(SECTION, header=(para("h1", "{page}"),))
    doc = Document(section=section, blocks=(para("p1", "body"),))

    rendered = create_layout_engine().layout(doc)
    page = rendered.pages[0]
    assert page.header is not None
    assert block_text(page.header[0]) == "1"
    assert page.header_source == "header"

    raw = create_layout_engine().layout(doc, options=LayoutOptions(raw_band="header"))
    raw_page = raw.pages[0]
    assert raw_page.header is not None
    assert raw_page.header[0].block_id == "h1"
    assert block_text(raw_page.header[0]) == "{page}"
    # The body is laid out identically in a raw band pass.
    assert [b.block_id for b in raw_page.blocks] == [b.block_id for b in page.blocks]


# ---------------------------------------------------------------------------



def test_get_pages_projects_every_page_and_its_block_ids():
    doc = story(200)
    pages = get_pages(doc)
    assert len(pages) > 1
    assert [p.index for p in pages] == list(range(len(pages)))
    assert pages[0].number == 1
    assert (pages[0].width_px, pages[0].height_px) == (816.0, 1056.0)
    assert (pages[0].content_top_px, pages[0].content_bottom_px) == (96.0, 960.0)
    assert pages[0].page_color_hex is None
    assert pages[0].block_ids[0] == "p0"
    assert {bid for p in pages for bid in p.block_ids} == {f"p{i}" for i in range(200)}


def test_page_of_block_and_index_on_page_query_the_page_map():
    doc = story(200)
    pages = get_pages(doc)
    assert page_of_block(doc, "p0") == 1
    assert page_of_block(doc, "missing") is None
    assert index_on_page(pages, "p0") == PageBlockRef(index=0, order=0)
    later = pages[1].block_ids[0]
    assert index_on_page(pages, later) == PageBlockRef(index=1, order=0)
    assert index_on_page(pages, "missing") is None


# ---------------------------------------------------------------------------



def test_page_groups_start_at_hard_breaks_and_map_to_rendered_pages():
    blocks = (
        para("a", "a"),
        para("b", "b"),
        para("c", "c", style=replace(PARA, page_break_before=True)),
        para("d", "d"),
        para(
            "e",
            "e",
            style=replace(
                PARA,
                section_break=SectionBreak(type="nextPage", props=SectionPatch()),
            ),
        ),
        para("f", "f"),
    )
    doc = Document(section=SECTION, blocks=blocks)
    # block 0, the page_break_before at 2, and the section start at 5.
    assert group_start_indices(doc) == (0, 2, 5)

    groups = compute_page_groups(doc)
    assert [(g.index, g.start_block, g.end_block) for g in groups] == [
        (0, 0, 1),
        (1, 2, 4),
        (2, 5, 5),
    ]
    assert [g.block_ids for g in groups] == [("a", "b"), ("c", "d", "e"), ("f",)]
    assert all(g.page_indices == () for g in groups)

    # With a tree: every group begins a rendered page, so nothing merges.
    tree = create_layout_engine().layout(doc)
    mapped = compute_page_groups(doc, tree)
    assert [g.page_indices for g in mapped] == [(0,), (1,), (2,)]


def test_reorder_and_delete_page_group_ops_normalize_seams():
    doc = Document(
        section=SECTION,
        blocks=(
            para("a", "a"),
            para("b", "b"),
            para("c", "c", style=replace(PARA, page_break_before=True)),
            para("d", "d"),
        ),
    )

    # Move the group [c..d] in front of a: result [c, d, a, b].
    ops = reorder_page_groups_ops(doc, "c", "d", "a")
    removes = [op for op in ops if isinstance(op, RemoveBlockOp)]
    inserts = [op for op in ops if isinstance(op, InsertBlockOp)]
    seams = [op for op in ops if isinstance(op, SetParaStyleOp)]
    assert [op.block_id for op in removes] == ["c", "d"]
    assert [(op.index, op.block.id) for op in inserts] == [(0, "c"), (1, "d")]
    # a must start a fresh page; c's now-inert leading break is stripped.
    assert [(op.block_id, op.patch) for op in seams] == [
        ("a", {"page_break_before": True}),
        ("c", {"page_break_before": False}),
    ]

    # A no-op drop (already in that position) emits nothing.
    assert reorder_page_groups_ops(doc, "a", "b", "c") == ()
    # An invalid range emits nothing.
    assert reorder_page_groups_ops(doc, "d", "a", "b") == ()
    # Dropping a unit into itself emits nothing.
    assert reorder_page_groups_ops(doc, "c", "d", "c") == ()

    # Deleting [a..b] leaves c last: its section break is stripped, and the
    # leading page_break_before it now carries is stripped too.
    tail = Document(
        section=SECTION,
        blocks=(
            para("a", "a"),
            para("b", "b"),
            para(
                "c",
                "c",
                style=replace(
                    PARA,
                    page_break_before=True,
                    section_break=SectionBreak(type="nextPage", props=SectionPatch()),
                ),
            ),
        ),
    )
    del_ops = delete_page_group_ops(tail, "a", "b")
    assert [op.block_id for op in del_ops if isinstance(op, RemoveBlockOp)] == ["a", "b"]
    assert [
        (op.block_id, op.patch)
        for op in del_ops
        if isinstance(op, SetParaStyleOp)
    ] == [
        ("c", {"section_break": None}),
        ("c", {"page_break_before": False}),
    ]
    # Never empty the document.
    assert delete_page_group_ops(tail, "a", "c") == ()

    # pinPageBreakBeforeOps: idempotent for an already-breaking paragraph.
    assert pin_page_break_before_ops(doc, "c") == ()
    assert pin_page_break_before_ops(doc, "missing") == ()
    assert [
        (op.block_id, op.patch) for op in pin_page_break_before_ops(doc, "a")
    ] == [("a", {"page_break_before": True})]


def test_page_group_record_is_frozen_and_carries_its_own_index():
    groups = compute_page_groups(doc_of(para("a", "a")))
    assert isinstance(groups[0], PageGroup)
    assert (groups[0].index, groups[0].start_block, groups[0].end_block) == (0, 0, 0)
    with pytest.raises(AttributeError):
        groups[0].index = 5  # type: ignore[misc]
