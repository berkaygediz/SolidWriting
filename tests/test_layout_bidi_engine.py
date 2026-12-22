# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for engine-driven bidi.

The pure-unit helpers live in ``tests/test_layout_bidi.py``; this file drives
the layout engine through bidi reorder, caret/hit-test/selection geometry, RTL
table cells, and RTL list markers plus justification.

Skips: none."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace
from typing import NamedTuple

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import caret_rect, hit_test, selection_rects
from solidwriting.layout.layout_tree import InlineFragment, LayoutTree, PlacedBlock
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.lists import DEFAULT_BULLET_LIST_ID, default_list_definition
from solidwriting.model.position import DocPosition, DocSelection

# --- builders --------------------------------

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

next_id = 0


def fresh_id(prefix: str = "t") -> str:
    global next_id
    out = f"{prefix}{next_id}"
    next_id += 1
    return out


def para(runs: Sequence[Run], style: dict[str, object] | None = None) -> Paragraph:
    return Paragraph(
        id=fresh_id(),
        revision=0,
        runs=tuple(runs),
        style=replace(PARA, **(style or {})),  # type: ignore[arg-type]
    )


def doc(p: Paragraph) -> Document:
    return Document(section=SECTION, blocks=(p,))


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


def frags_of(d: Document) -> tuple[InlineFragment, ...]:
    return layout(d).pages[0].blocks[0].lines[0].fragments


def pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


def close(expected: float, digits: int = 2) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


@pytest.fixture(autouse=True)
def deterministic_measure() -> Iterator[None]:
    """Re-pin the measure seam to the deterministic shim for every test here and
    restore whatever context was installed (Python shares one process across
    test modules)."""
    previous = _injected_ctx
    set_measure_context(None)
    try:
        yield
    finally:
        set_measure_context(previous)


# ---------------------------------------------------------------------------


def test_places_two_rtl_runs_in_reversed_visual_order_under_an_rtl_paragraph():
    """places two RTL runs in reversed visual order under an RTL paragraph"""
    # Two Hebrew runs (different styles → two fragments). Logical: שלום(0) עולם(1).
    p = para(
        (
            Run(text="שלום", style=replace(CHAR, bold=True)),  # שלום
            Run(text="עולם", style=CHAR),  # עולם
        ),
        {"direction": "rtl"},
    )
    frags = frags_of(doc(p))
    # UTF-16: Hebrew is BMP - 4 units each, so the second run starts at 4.
    first = next(f for f in frags if f.start_offset == 0)  # שלום
    second = next(f for f in frags if f.start_offset == 4)  # עולם
    # RTL: the logically-first run sits to the RIGHT (greater x).
    assert first.x > second.x
    assert first.level is not None and first.level & 1 == 1


def test_right_aligns_an_rtl_paragraph_by_default_effective_align():
    """right-aligns an RTL paragraph by default (effectiveAlign)"""
    p = para((Run(text="שלום", style=CHAR),), {"direction": "rtl"})
    frag = frags_of(doc(p))[0]
    # 624px content box; 4 chars × 8px = 32px → starts near the right edge.
    assert frag.x > 500


def test_leaves_an_ltr_paragraph_untouched_no_level_tag_logical_order():
    """leaves an LTR paragraph untouched (no level tag, logical order)"""
    p = para((Run(text="hello world", style=CHAR),))
    frag = frags_of(doc(p))[0]
    assert frag.x == close(0, 0)
    assert frag.level is None


def test_reorders_an_embedded_hebrew_run_inside_an_ltr_paragraph():
    """reorders an embedded Hebrew run inside an LTR paragraph"""
    # "abc" (LTR) then two Hebrew runs; the Hebrew pair flips, abc stays first.
    p = para(
        (
            Run(text="abc ", style=CHAR),
            Run(text="אבג", style=replace(CHAR, bold=True)),  # אבג
            Run(text="דהו", style=CHAR),  # דהו
        )
    )
    frags = frags_of(doc(p))
    abc = next(f for f in frags if f.text.startswith("abc"))

    heb1 = next(f for f in frags if f.start_offset == 4)  # אבג
    heb2 = next(f for f in frags if f.start_offset == 7)  # דהו
    assert abc.x < heb1.x
    assert abc.x < heb2.x
    # Within the Hebrew sequence, the logically-first (heb1) is to the RIGHT.
    assert heb1.x > heb2.x


# ---------------------------------------------------------------------------


def rtl_doc() -> tuple[Document, str]:
    p = para((Run(text="שלוםעולם", style=CHAR),), {"direction": "rtl"})  # 8 RTL chars
    return doc(p), p.id


def multi_run_rtl_doc() -> tuple[Document, str]:
    """Alternating styles keep adjacent words as SEPARATE fragments; spaces give
    wrap opportunities so the paragraph spans multiple lines."""
    runs = [
        Run(text="מילה ", style=CHAR if i % 2 == 0 else replace(CHAR, bold=True))
        for i in range(40)
    ]
    p = para(runs, {"direction": "rtl"})
    return doc(p), p.id


def test_places_the_caret_at_offset_0_to_the_right_of_the_caret_at_the_end():
    """places the caret at offset 0 to the RIGHT of the caret at the end"""
    d, block_id = rtl_doc()
    tree = layout(d)
    x_start = caret_rect(tree, pos(block_id, 0)).x  # type: ignore[union-attr]
    x_end = caret_rect(tree, pos(block_id, 8)).x  # type: ignore[union-attr]
    assert x_start > x_end  # RTL: logical start is on the right


def test_round_trips_caret_x_hit_test_same_offset_in_an_rtl_run():
    """round-trips caret x → hitTest → same offset in an RTL run"""
    d, block_id = rtl_doc()
    tree = layout(d)
    for off in range(9):
        c = caret_rect(tree, pos(block_id, off))
        assert c is not None
        hit = hit_test(tree, c.page_index, c.x, c.y + 2)
        assert hit is not None
        assert hit.block_id == block_id
        assert hit.offset == off


def test_produces_a_selection_rect_for_a_sub_range_of_an_rtl_run():
    """produces a selection rect for a sub-range of an RTL run"""
    d, block_id = rtl_doc()
    tree = layout(d)
    rects = selection_rects(
        tree, DocSelection(anchor=pos(block_id, 2), focus=pos(block_id, 5))
    )
    assert len(rects) >= 1
    assert rects[0].width > 0


def test_attributes_each_offset_to_its_own_visual_line_on_a_multi_run_rtl_paragraph():
    """attributes each offset to its own visual line on a multi-run RTL paragraph"""
    # Regression: a MULTI-run RTL paragraph that wraps to several lines. Each line
    # holds several fragments stored in VISUAL (reversed) order, so the flattened
    # line index must derive each line's logical start/end from the min/max offset
    # across its fragments - not fragments[0]/[last]. With the old first/last logic
    # an offset at the logical start of a line (the visual RIGHT edge in RTL) was
    # attributed to the PREVIOUS line: the caret jumped up a line and whole-paragraph
    # selection broke.
    d, block_id = multi_run_rtl_doc()
    tree = layout(d)
    pb = tree.pages[0].blocks[0]
    assert len(pb.lines) > 1  # must actually wrap

    for line in pb.lines:
        # Logical span of this line, regardless of visual fragment order.
        line_start = min(f.start_offset for f in line.fragments)
        line_end = max(f.end_offset for f in line.fragments)
        expected_y = pb.y + line.y
        # An offset safely INSIDE the line must render its caret on THIS line.
        mid = (line_start + line_end) // 2
        c = caret_rect(tree, pos(block_id, mid))
        assert c is not None
        assert c.y == close(expected_y, 1)
        # And the line's own logical start belongs to this line, not the one above.
        cs = caret_rect(tree, pos(block_id, line_start))
        assert cs is not None
        assert cs.y == close(expected_y, 1)


def test_selects_every_line_of_a_single_run_rtl_paragraph_that_wraps():
    """selects every line of a single-run RTL paragraph that wraps"""
    # One Arabic run, no embedded LTR → one fragment PER LINE, but it wraps. The
    # narrow column in the showcase's bidi table is the real-world trigger.
    word = "كلمة "
    p = para((Run(text=word * 60, style=CHAR),), {"direction": "rtl"})
    tree = layout(doc(p))
    pb = tree.pages[0].blocks[0]
    assert len(pb.lines) > 1
    end = max(f.end_offset for line in pb.lines for f in line.fragments)
    rects = selection_rects(
        tree, DocSelection(anchor=pos(p.id, 0), focus=pos(p.id, end))
    )
    ys = {round(r.y) for r in rects}
    assert len(ys) == len(pb.lines)  # a highlight row for EVERY line
    for r in rects:
        assert r.width > 0


def test_selects_the_whole_multi_run_rtl_paragraph_across_every_line():
    """selects the whole multi-run RTL paragraph across every line"""
    d, block_id = multi_run_rtl_doc()
    tree = layout(d)
    pb = tree.pages[0].blocks[0]
    end = max(f.end_offset for line in pb.lines for f in line.fragments)
    rects = selection_rects(
        tree, DocSelection(anchor=pos(block_id, 0), focus=pos(block_id, end))
    )
    # One row of highlight per visual line (each line is a contiguous logical range).
    ys = {round(r.y) for r in rects}
    assert len(ys) == len(pb.lines)


# ---------------------------------------------------------------------------


class TableDoc(NamedTuple):

    doc: Document
    id: str


def table_doc() -> TableDoc:
    cell_para = Paragraph(
        id=fresh_id("cell"),
        revision=0,
        runs=(Run(text="كلمة " * 12, style=CHAR),),
        style=replace(PARA, direction="rtl"),
    )

    def mk(txt: str) -> TableCell:
        return TableCell(
            id=fresh_id("c"),
            blocks=(
                Paragraph(
                    id=fresh_id("p"),
                    revision=0,
                    runs=(Run(text=txt, style=CHAR),),
                    style=PARA,
                ),
            ),
        )

    table = TableBlock(
        id=fresh_id("tbl"),
        revision=0,
        rows=(
            TableRow(
                cells=(TableCell(id=fresh_id("c"), blocks=(cell_para,)), mk("ltr"), mk("ltr"))
            ),
        ),
    )
    return TableDoc(Document(section=SECTION, blocks=(table,)), cell_para.id)


def cell_block(tree: LayoutTree, block_id: str) -> PlacedBlock:
    for page in tree.pages:
        for block in page.blocks:
            if block.table is None:
                continue
            for row in block.table.rows:
                for c in row.cells:
                    for pb in c.blocks:
                        if pb.block_id == block_id:
                            return pb
    raise RuntimeError("cell block not found")


def test_wraps_the_rtl_cell_text_across_more_than_one_line():
    """wraps the RTL cell text across more than one line"""
    td = table_doc()
    pb = cell_block(layout(td.doc), td.id)
    assert len(pb.lines) > 1


def test_highlights_every_wrapped_line_when_the_whole_cell_paragraph_is_selected():
    """highlights EVERY wrapped line when the whole cell paragraph is selected"""
    td = table_doc()
    tree = layout(td.doc)
    pb = cell_block(tree, td.id)
    end = max(f.end_offset for line in pb.lines for f in line.fragments)
    rects = selection_rects(
        tree, DocSelection(anchor=pos(td.id, 0), focus=pos(td.id, end))
    )
    ys = {round(r.y) for r in rects}
    assert len(ys) == len(pb.lines)


def test_round_trips_a_click_on_each_wrapped_line_back_to_that_line():
    """round-trips a click on each wrapped line back to that line"""
    td = table_doc()
    tree = layout(td.doc)
    pb = cell_block(tree, td.id)
    for line in pb.lines:
        mid = (
            min(f.start_offset for f in line.fragments)
            + max(f.end_offset for f in line.fragments)
        ) // 2
        c = caret_rect(tree, pos(td.id, mid))
        assert c is not None
        hit = hit_test(tree, c.page_index, c.x, c.y + 2)
        assert hit is not None
        assert hit.block_id == td.id


# ---------------------------------------------------------------------------


class ListDoc(NamedTuple):

    doc: Document
    id: str


def list_doc(direction: str | None = None) -> ListDoc:
    style: dict[str, object] = {"list": ParaListRef(list_id=DEFAULT_BULLET_LIST_ID, level=0)}
    if direction is not None:
        style["direction"] = direction
    p = para((Run(text="פריט ברשימה", style=CHAR),), style)
    d = Document(
        section=SECTION,
        blocks=(p,),
        lists={DEFAULT_BULLET_LIST_ID: default_list_definition("bullet")},
    )
    return ListDoc(d, p.id)


def test_hangs_the_list_marker_to_the_right_of_the_text_in_an_rtl_paragraph():
    """hangs the list marker to the RIGHT of the text in an RTL paragraph"""
    tree = layout(list_doc("rtl").doc)
    pb = tree.pages[0].blocks[0]
    line = pb.lines[0]
    text_right = pb.x + max(f.x + f.width for f in line.fragments)
    assert pb.marker is not None
    # RTL: marker sits at/right of the text's right edge (not in the left gutter).
    assert pb.marker.x > text_right - 1


def test_keeps_the_ltr_list_marker_to_the_left_of_the_text():
    """keeps the LTR list marker to the LEFT of the text"""
    tree = layout(list_doc().doc)
    pb = tree.pages[0].blocks[0]
    assert pb.marker is not None
    assert pb.marker.x < pb.x


def test_justifies_the_non_last_lines_of_a_multi_line_rtl_paragraph_to_full_width():
    """justifies the non-last lines of a multi-line RTL paragraph to full width"""
    # Long Hebrew text forces several lines; justify should fill the content box.
    word = "מילה"
    p = para(
        (Run(text=" ".join(word for _ in range(60)), style=CHAR),),
        {
            "direction": "rtl",
            "align": "left",  # → start/end-aware: "left" under RTL maps to right, but justify wins
        },
    )
    pj = replace(p, style=replace(p.style, align="justify"))
    tree = layout(doc(pj))
    lines = tree.pages[0].blocks[0].lines
    assert len(lines) > 1
    content_width = 624  # 816 - 2*96
    # A justified non-last line fills (nearly) the full content width.
    first_line_right = max(f.x + f.width for f in lines[0].fragments)
    assert first_line_right > content_width - 24
