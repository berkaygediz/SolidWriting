# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Vertical page alignment in the layout engine (w:sectPr/w:vAlign).

``SectionProps.valign`` reaches the model and the DOCX round trip; this file is
the LAYOUT half - each page aligns its body as the
section it STARTED in asks, measured below the footnote reservation and
INCLUDING the last paragraph's space-after (OOXML for Mac 16.113.4 keeps
space-after inside the justified height)."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree, Page, PlacedBlock
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    ColumnsSpec,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)

# --- builders -------------------------------------------------------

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
#: The content box of SECTION: 1056 - 96 - 96, i.e. 864px of body.
CONTENT_TOP = 96.0
CONTENT_BOTTOM = 960.0

_next_id = 0


def fresh() -> str:
    global _next_id
    _next_id += 1
    return f"pv{_next_id}"


def para(
    text: str, style: dict[str, object] | None = None, char: dict[str, object] | None = None
) -> Paragraph:
    return Paragraph(
        id=fresh(),
        revision=0,
        runs=(Run(text=text, style=replace(CHAR, **(char or {}))),),  # type: ignore[arg-type]
        style=replace(PARA, **(style or {})),  # type: ignore[arg-type]
    )


def doc_of(*blocks: Paragraph, **section_overrides: object) -> Document:
    return Document(
        section=replace(SECTION, **section_overrides),  # type: ignore[arg-type]
        blocks=tuple(blocks),
    )


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


def placed(tree: LayoutTree, block_id: str) -> PlacedBlock:
    for pg in tree.pages:
        for pb in pg.blocks:
            if pb.block_id == block_id:
                return pb
    raise AssertionError(f"block {block_id!r} is not placed")


def page_of(tree: LayoutTree, block_id: str) -> Page:
    for pg in tree.pages:
        if any(pb.block_id == block_id for pb in pg.blocks):
            return pg
    raise AssertionError(f"block {block_id!r} is not placed on any page")


def body_height(pb: PlacedBlock) -> float:
    return sum(ln.height for ln in pb.lines)


def close(expected: float, digits: int = 2) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


def gaps(blocks: Sequence[PlacedBlock]) -> list[float]:
    """Space between each consecutive pair of placed body blocks."""
    out = []
    for prev, nxt in zip(blocks[:-1], blocks[1:], strict=True):
        out.append(nxt.y - (prev.y + body_height(prev)))
    return out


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


def test_justified_blocks_spread_into_even_gaps_down_to_the_bottom_margin():
    """a justified page spreads its blocks evenly down to the bottom margin"""
    a, b, c = para("a"), para("b"), para("c")
    tree = layout(doc_of(a, b, c, valign="both"))
    pg = page_of(tree, a.id)
    assert len(pg.blocks) == 3
    blocks = [placed(tree, p.id) for p in (a, b, c)]
    # the first block keeps the top of the content box…
    assert blocks[0].y == close(CONTENT_TOP)
    # …the last one's bottom lands exactly on the bottom margin…
    assert blocks[2].y + body_height(blocks[2]) == close(pg.content_bottom_px)
    # …and the free space is shared out as equal gaps between the blocks.
    first_gap, second_gap = gaps(blocks)
    assert first_gap == close(second_gap)
    assert first_gap > 100.0


def test_a_page_holding_a_single_block_stays_at_the_top():
    """a justified page with a single block stays at the top"""
    only = para("only")
    tree = layout(doc_of(only, valign="both"))
    assert placed(tree, only.id).y == close(CONTENT_TOP)


def test_a_multi_column_page_is_left_alone_by_justify():
    """a justified multi-column page is left alone"""
    a, b, c = para("a"), para("b"), para("c")
    tree = layout(
        doc_of(a, b, c, valign="both", columns=ColumnsSpec(count=2, gap_px=24))
    )
    blocks = [placed(tree, p.id) for p in (a, b, c)]
    # every block stays where the flow put it: no gap was opened anywhere
    assert blocks[0].y == close(CONTENT_TOP)
    assert gaps(blocks) == [close(0.0), close(0.0)]


def test_space_after_counts_inside_the_justified_height():
    """space-after sits inside the justified height, not below the margin"""
    a = para("a", {"space_after_px": 20.0})
    b = para("b", {"space_after_px": 20.0})
    tree = layout(doc_of(a, b, valign="both"))
    first, second = placed(tree, a.id), placed(tree, b.id)
    # The block's own bottom is above the margin by exactly its space-after:
    # the trailing space is part of the height justify measured.
    assert second.y + body_height(second) + b.style.space_after_px == close(CONTENT_BOTTOM)
    assert first.y == close(CONTENT_TOP)


def test_center_shifts_the_body_down_by_half_the_free_space():
    """center vertical alignment moves the body down by half the free space"""
    a, b = para("a"), para("b")
    tree = layout(doc_of(a, b, valign="center"))
    first, second = placed(tree, a.id), placed(tree, b.id)
    # centred: after the move there is exactly as much room above the body as
    # below it (top alignment would leave all of it below, bottom none of it)
    above = first.y - CONTENT_TOP
    below = CONTENT_BOTTOM - (second.y + body_height(second))
    assert above == close(below)
    assert above > 100.0


def test_bottom_alignment_hugs_the_last_block_against_the_margin():
    """bottom vertical alignment hugs the body against the bottom margin"""
    only = para("only")
    tree = layout(doc_of(only, valign="bottom"))
    block = placed(tree, only.id)
    assert block.y + body_height(block) == close(CONTENT_BOTTOM)


def test_a_section_without_valign_is_untouched():
    """a section that states no valign keeps its body at the top"""
    a, b, c = para("a"), para("b"), para("c")
    tree = layout(doc_of(a, b, c))
    blocks = [placed(tree, p.id) for p in (a, b, c)]
    # still at the top, still the plain flow (no gap, no shift)
    assert blocks[0].y == close(CONTENT_TOP)
    assert gaps(blocks) == [close(0.0), close(0.0)]


def test_the_last_page_of_a_section_aligns_as_its_own_section_asks():
    """the last page of a section aligns as its OWN section asks"""
    # Section 0 spans two pages and is CENTERED; the trailing body section says
    # nothing (top). The sheet the section ENDS on must still be centered - a
    # page never aligns as the NEXT section would ask.
    blocks = [para(f"p{i}") for i in range(60)]
    blocks[-1] = para(
        "p59",
        {"section_break": SectionBreak(type="nextPage", props=SectionPatch(valign="center"))},
    )
    tail_a, tail_b = para("after a"), para("after b")
    tree = layout(doc_of(*blocks, tail_a, tail_b))

    first_page_ids = [p.id for p in blocks if page_of(tree, p.id).index == 0]
    last_sec_ids = [p.id for p in blocks if page_of(tree, p.id).index == 1]
    assert first_page_ids and last_sec_ids, "section 0 must span two pages"
    # BOTH sheets of section 0 are centered as IT asks - including the last one,
    # even though the next section (top) has already been crossed into for the
    # sheet after it.
    for ids in (first_page_ids, last_sec_ids):
        first = placed(tree, ids[0])
        last = placed(tree, ids[-1])
        above = first.y - CONTENT_TOP
        below = CONTENT_BOTTOM - (last.y + body_height(last))
        assert above == close(below)
    # …while the body section that follows starts at the top
    assert placed(tree, tail_a.id).y == close(CONTENT_TOP)
    assert placed(tree, tail_b.id).y == close(
        CONTENT_TOP + body_height(placed(tree, tail_a.id))
    )


def test_the_justified_body_stops_above_the_reserved_footnote_area():
    """justify stops the body above the footnote area"""
    note = para("the footnote body")
    a = para("a")
    ref = para("body text", char={"footnote_ref": "fn1", "vertical_align": "super"})
    d = replace(doc_of(a, ref, valign="both"), footnotes={"fn1": (note,)})
    tree = layout(d)
    pg = page_of(tree, ref.id)
    last = placed(tree, ref.id)
    # the body's bottom IS the top of the reserved note area (the rule sits
    # four pixels into it), so a justified page never lands inside the notes
    assert pg.footnote_rule_y is not None
    assert last.y + body_height(last) == close(pg.footnote_rule_y - 4.0)
    # and the note itself is appended BELOW that body
    assert placed(tree, note.id).y > last.y + body_height(last)


def test_a_table_moves_with_its_rows_under_bottom_alignment():
    """bottom vertical alignment moves a table together with its rows"""
    def cell(text: str) -> TableCell:
        return TableCell(id=fresh(), blocks=(para(text),))

    tbl = TableBlock(
        id=fresh(),
        revision=0,
        rows=(
            TableRow(cells=(cell("cell"), cell("two"))),
            TableRow(cells=(cell("row two"),)),
        ),
    )
    tree = layout(doc_of(tbl, valign="bottom"))  # type: ignore[arg-type]
    pb = placed(tree, tbl.id)
    assert pb.table is not None
    rows = pb.table.rows
    last_row = rows[-1]
    # the table MOVED (it started at contentTop) and the flow cursor lands on
    # the bottom margin: a table leaves NO trailing gap of its own (reference engine:
    # after a table only the following paragraph's SpaceBefore spaces anything,
    # measured flush at 0) - so with nothing after it the last row sits exactly
    # at the bottom margin.
    assert rows[0].y > CONTENT_TOP
    assert last_row.y + last_row.height == close(CONTENT_BOTTOM)
