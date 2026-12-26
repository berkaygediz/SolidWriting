# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for table row properties (w:trPr).

Layout-level row properties: a fixed/exact row height (w:trHeight), a
repeating header row re-drawn atop each continuation page (w:tblHeader), and a
cant-split row that moves whole across a page break (w:cantSplit)."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import NamedTuple

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree, PlacedBlock, PlacedTable, PlacedTableRow
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    RowHeight,
    RowProps,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)

# --- builders -----------------------------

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

_next_id = 0


def fresh() -> str:
    global _next_id
    out = f"r{_next_id}"
    _next_id += 1
    return out


def para(text: str) -> Paragraph:
    return Paragraph(id=fresh(), revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def cell(text: str) -> TableCell:
    return TableCell(id=fresh(), blocks=(para(text),))


def row(cells: Sequence[TableCell], props: RowProps | None = None) -> TableRow:
    return TableRow(cells=tuple(cells), props=props)


def table(rows: Sequence[TableRow]) -> TableBlock:
    return TableBlock(id=fresh(), revision=0, rows=tuple(rows))


def doc(t: TableBlock) -> Document:
    return Document(section=SECTION, blocks=(t,))


def first_table(pb: PlacedBlock) -> PlacedTable | None:
    return pb.table


class Chunk(NamedTuple):

    page: int
    rows: tuple[PlacedTableRow, ...]


def placed_chunks(d: Document, block_id: str) -> list[Chunk]:
    """
    ``id`` across all pages, tagged with its page index."""
    tree: LayoutTree = create_layout_engine().layout(d)
    out: list[Chunk] = []
    for pi, pg in enumerate(tree.pages):
        for pb in pg.blocks:
            t = first_table(pb)
            if pb.block_id == block_id and t is not None:
                out.append(Chunk(page=pi, rows=t.rows))
    return out


def close(expected: float, digits: int = 2) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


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


def test_pins_a_row_to_an_exact_height_even_when_its_content_is_shorter_w_trheight_exact():
    """
    "pins a row to an EXACT height even when its content is shorter (w:trHeight exact)"
    """
    t = table(
        (
            row(
                (cell("tall"), cell("row")),
                RowProps(height=RowHeight(value=120, rule="exact")),
            ),
            row((cell("normal"), cell("row"))),
        )
    )
    chunks = placed_chunks(doc(t), t.id)
    assert len(chunks) == 1
    assert chunks[0].rows[0].height == close(120, 0)
    # The second row keeps its content-derived (much smaller) height.
    assert chunks[0].rows[1].height < 120


def test_grows_a_row_to_an_at_least_floor_but_never_shrinks_below_content_w_trheight_atleast():
    """
    "grows a row to an at-least floor but never shrinks below content (w:trHeight atLeast)"
    """
    grown = table((row((cell("x"),), RowProps(height=RowHeight(value=90, rule="atLeast"))),))
    tiny = table((row((cell("x"),), RowProps(height=RowHeight(value=1, rule="atLeast"))),))
    grown_h = placed_chunks(doc(grown), grown.id)[0].rows[0].height
    tiny_h = placed_chunks(doc(tiny), tiny.id)[0].rows[0].height
    assert grown_h == close(90, 0)  # grown to the floor
    assert tiny_h > 1  # 1px floor is below content → content wins
    assert tiny_h < 90


def test_repeats_the_header_row_at_the_top_of_each_continuation_page_w_tblheader():
    """
    "repeats the header row at the top of each continuation page (w:tblHeader)"
    """
    # Header + 20 data rows, each pinned to 60px → spills onto a second page.
    rows = [
        row(
            (cell("Header A"), cell("Header B")),
            RowProps(repeat_header=True, height=RowHeight(value=60, rule="exact")),
        )
    ]
    for i in range(20):
        rows.append(
            row(
                (cell(f"r{i}"), cell("data")),
                RowProps(height=RowHeight(value=60, rule="exact")),
            )
        )
    t = table(rows)
    chunks = placed_chunks(doc(t), t.id)

    # Must paginate.
    last_page = max(c.page for c in chunks)
    assert last_page > 0

    # A continuation page carries a SEPARATE single-row chunk that is the repeated
    # header (its only cell maps back to the model's header row, originRow 0).
    repeated = [
        c
        for c in chunks
        if c.page > 0 and len(c.rows) == 1 and c.rows[0].cells[0].origin_row == 0
    ]
    assert len(repeated) >= 1

    # The data chunk on that same page starts AFTER the header band (originRow > 0).
    data_on_page2 = next((c for c in chunks if c.page == 1 and len(c.rows) > 1), None)
    assert data_on_page2 is not None
    assert data_on_page2.rows[0].cells[0].origin_row > 0


def test_does_not_leave_the_repeated_header_alone_at_the_page_bottom_w_tblheader():
    """Repeated header rows don't stay alone at the bottom of a page.

    When the first row after the header rows can't start under them there and
    the page already holds something, OOXML starts the table on the next page;
    the header band is never placed by itself at a page bottom.
    """
    filler = [para(f"filler {i} " * 60) for i in range(31)]
    header = row(
        (cell("H1"), cell("H2")),
        RowProps(repeat_header=True, height=RowHeight(value=60, rule="exact")),
    )
    # Tall + cant_split: it cannot start under the header near the page bottom.
    tall = row(
        (cell("tall " * 40), cell("tall " * 40)),
        RowProps(cant_split=True, height=RowHeight(value=400, rule="exact")),
    )
    body = [
        row(
            (cell(f"r{i}a"), cell(f"r{i}b")),
            RowProps(height=RowHeight(value=60, rule="exact")),
        )
        for i in range(3)
    ]
    t = table((header, tall, *body))
    d = Document(section=SECTION, blocks=(*filler, t))
    chunks = placed_chunks(d, t.id)

    # No page carries a header-only chunk (the repeated band with no data below
    # it) while the page already had content - the header never sits alone.
    for c in chunks:
        if len(c.rows) == 1 and c.rows[0].cells[0].origin_row == 0:
            # A header band on a continuation page is fine ONLY if that same
            # page also carries a data chunk (origin_row > 0).
            data = [o for o in chunks if o.page == c.page and o.rows[0].cells[0].origin_row > 0]
            assert data, f"header band alone on page {c.page}"


def test_keeps_a_cantsplit_row_whole_it_relocates_to_the_next_page_w_cantsplit():
    """
    "keeps a cant-split row whole - it relocates to the next page rather than \
splitting (w:cantSplit)"
    """

    # exceeds ruff's 100 cols even at docstring indent - Python strips the
    # backslash-newline inside the literal, so the docstring VALUE stays one
    # verbatim line.
    # The paginator is row-atomic, so a cant-split row is kept whole BY CONSTRUCTION:
    # this guards that invariant (a tall row marked cantSplit lands on one page at its
    # full height, never broken across the page boundary), which is the behavior
    # the flag promises. The flag itself round-trips through DOCX.
    t = table(
        (
            row((cell("A"),), RowProps(height=RowHeight(value=760, rule="exact"))),
            row(
                (cell("B"),),
                RowProps(height=RowHeight(value=200, rule="exact"), cant_split=True),
            ),
        )
    )
    chunks = placed_chunks(doc(t), t.id)
    # Row B (originRow 1) is placed exactly once, on a later page, at its full height -
    # i.e. it moved whole instead of being split where row A left off.
    b_placements = [
        (c.page, r.height)
        for c in chunks
        for r in c.rows
        if r.cells and r.cells[0].origin_row == 1
    ]
    assert len(b_placements) == 1
    assert b_placements[0][0] > 0
    assert b_placements[0][1] == close(200, 0)
