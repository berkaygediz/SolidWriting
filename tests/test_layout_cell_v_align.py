# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for cell vertical alignment (w:vAlign).

A short paragraph in a cell taller than its content (forced tall by a sibling
row or a rowSpan) must sit at the top (default), centered, or hugging the
bottom per the cell's vAlign."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Literal

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree, PlacedTable, PlacedTableCell
from solidwriting.layout.metrics import _injected_ctx, set_measure_context
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)

# --- builders ---------------------------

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
    out = f"v{_next_id}"
    _next_id += 1
    return out


def para(text: str) -> Paragraph:
    return Paragraph(id=fresh(), revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def cell(text: str, **extra: object) -> TableCell:
    return TableCell(id=fresh(), blocks=(para(text),), **extra)  # type: ignore[arg-type]


def table(
    rows: Sequence[Sequence[TableCell]], col_fractions: Sequence[float] | None = None
) -> TableBlock:
    return TableBlock(
        id=fresh(),
        revision=0,
        rows=tuple(TableRow(cells=tuple(r)) for r in rows),
        col_fractions=tuple(col_fractions) if col_fractions is not None else None,
    )


def doc(blocks: Sequence[TableBlock]) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))


def layout(d: Document) -> LayoutTree:
    return create_layout_engine().layout(d)


def placed_table(d: Document, block_id: str) -> PlacedTable:
    for pg in layout(d).pages:
        for pb in pg.blocks:
            if pb.block_id == block_id and pb.table is not None:
                return pb.table
    raise RuntimeError("table not placed")


PlacedCell = PlacedTableCell

#: A multi-line filler that wraps across several lines so its column is much taller
#: than a single short line - that height is what the short neighbour aligns within.
TALL = "wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww wwww"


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


def test_offsets_a_short_cells_content_for_center_bottom_relative_to_top_within_a_tall_row():
    """
    "offsets a short cell's content for center/bottom relative to top within a tall row"
    """

    def mk(v: Literal["top", "center", "bottom"] | None = None) -> TableBlock:
        hi = cell("hi", v_align=v) if v is not None else cell("hi")
        return table(((hi, cell(TALL)),), (0.5, 0.5))

    def cell_of(t: TableBlock) -> PlacedCell:
        return placed_table(doc((t,)), t.id).rows[0].cells[0]

    top = cell_of(mk("top"))
    center = cell_of(mk("center"))
    bottom = cell_of(mk("bottom"))

    y_t = top.blocks[0].y
    y_c = center.blocks[0].y
    y_b = bottom.blocks[0].y

    # top hugs the cell top; center and bottom progressively push the content down.
    assert y_c > y_t
    assert y_b > y_c
    # center sits roughly halfway between top and bottom.
    assert y_c == close((y_t + y_b) / 2, 0)


def test_centers_bottom_aligns_a_short_paragraph_inside_a_tall_rowspan_cell():
    """
    "centers/bottom-aligns a short paragraph inside a tall rowSpan cell"
    """
    # The short label spans two rows that are forced tall by their siblings, so the
    # rowSpan cell is much taller than its one line of content.

    def mk(v: Literal["top", "center", "bottom"] | None = None) -> TableBlock:
        label = cell("label", row_span=2, v_align=v) if v is not None else cell(
            "label", row_span=2
        )
        return table(((label, cell(TALL)), (cell(TALL),)), (0.4, 0.6))

    def span_of(t: TableBlock) -> PlacedCell:
        return placed_table(doc((t,)), t.id).rows[0].cells[0]

    span_top = span_of(mk())
    span_center = span_of(mk("center"))
    span_bottom = span_of(mk("bottom"))

    # The rowSpan cell box (height = both rows) is much taller than its one line.
    assert span_center.height > len(span_center.blocks[0].lines) * 16 + 16
    assert span_bottom.height == close(span_top.height, 1)

    y_t = span_top.blocks[0].y
    y_c = span_center.blocks[0].y
    y_b = span_bottom.blocks[0].y

    assert y_c > y_t
    assert y_b > y_c
    # bottom-aligned content sits well below the cell's vertical midpoint.
    assert y_b > span_bottom.y + span_bottom.height / 2
