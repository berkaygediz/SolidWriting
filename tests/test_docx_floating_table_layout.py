# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Floating tables (``w:tblpPr``) anchor absolutely and register text-wrap bands.

Stage 2 anchors measure with the same grid as in-flow tables, place as one
block, and register a centre exclusion so paragraphs yield around the table.
Row-span cells (a merged continuation across pages is impossible) and tables
too tall to sit under their anchor fall back to the in-flow chunked path.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import (
    CellMargin,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableFloat,
    TableRow,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
BODY = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def _p(text: str, i: int):
    return Paragraph(
        id=f"p{i}",
        revision=0,
        runs=(Run(text=text, style=BODY),),
        style=PARA,
    )


def _cell(text: str, i: int):
    return TableCell(
        id=f"c{abs(hash(text)) % 10**9}",
        blocks=(_p(text, i),),
        margin=CellMargin(top=2, right=2, bottom=2, left=2),
    )


def _table(
    name: str,
    float_props: TableFloat | None,
    row_span: bool = False,
) -> TableBlock:
    if row_span:
        cells = [_cell(f"{name} a", 0), _cell(f"{name} b", 1)]
        cells[1] = replace(cells[1], row_span=2)
        rows = (
            TableRow(cells=tuple(cells)),
            TableRow(cells=(_cell(f"{name} c", 2), _cell(f"{name} d", 3))),
        )
    else:
        rows = tuple(
            TableRow(cells=(_cell(f"{name} r{i} a", i), _cell(f"{name} r{i} b", 100 + i)))
            for i in range(2)
        )
    return TableBlock(
        id=name,
        revision=0,
        rows=rows,
        col_fractions=(0.5, 0.5),
        align="left",
        float_props=float_props,
    )


def _doc(blocks) -> Document:
    return Document(section=SECTION, blocks=tuple(blocks))


def _table_block(tree) -> object:
    for page in tree.pages:
        for b in page.blocks:
            if getattr(b, "table", None) is not None:
                return page, b
    raise AssertionError("no placed table found")


def test_page_anchored_table_places_absolutely() -> None:
    fp = TableFloat(
        horz_anchor="page",
        vert_anchor="page",
        left_offset_px=480.0,
        top_offset_px=180.0,
    )
    blocks = [_p("para one", 0), _p("para two", 1), _table("t1", fp), _p("para three", 2)]
    tree = create_layout_engine().layout(_doc(blocks))
    page, pb = _table_block(tree)
    assert pb.x >= 470 and pb.x <= 490  # 480 + anything not applied
    assert pb.y >= 170 and pb.y <= 190
    assert tree.pages.index(page) == 0


def test_text_anchored_table_sits_at_the_flow_position() -> None:
    fp = TableFloat(horz_anchor="margin", vert_anchor="text", left_offset_px=8.0)
    blocks = [_p("para one", 0), _p("para two", 1), _table("t2", fp), _p("para three", 2)]
    tree = create_layout_engine().layout(_doc(blocks))
    page, pb = _table_block(tree)
    assert pb.x >= 96 and pb.x <= 104 + 8 + 1  # margin (96) + leftFromText-ish offset
    # The table starts AT the current flow position, not before the paragraphs:
    # its y is at or below the y of the paragraph preceding it.
    p1 = next(b for b in page.blocks if b.block_id == "p1")
    assert pb.y >= p1.y


@pytest.mark.parametrize("alignment", ["center", "bottom"])
@pytest.mark.parametrize("preceding_count", [0, 2])
def test_float_vertical_text_alignment_matches_top(alignment: str, preceding_count: int) -> None:
    def position(spec: str) -> float:
        fp = TableFloat(
            horz_anchor="margin",
            vert_anchor="text",
            top_align=spec,
            top_offset_px=48,
        )
        blocks = [_p(f"before {i}", i) for i in range(preceding_count)]
        tree = create_layout_engine().layout(_doc([*blocks, _table("table", fp)]))
        return _table_block(tree)[1].y

    assert position(alignment) == pytest.approx(position("top"))


def test_row_span_float_falls_back_to_in_flow() -> None:
    fp = TableFloat(
        horz_anchor="page", vert_anchor="page", left_offset_px=480.0, top_offset_px=180.0
    )
    blocks = [
        _p("para one", 0),
        _p("para two", 1),
        _table("t3", fp, row_span=True),
        _p("para three", 3),
    ]
    tree = create_layout_engine().layout(_doc(blocks))
    page, pb = _table_block(tree)
    # In-flow: the table consumes vertical flow, so it sits BELOW "para two".
    assert pb.y > 130.0


def test_float_anchor_positions_the_table_even_with_paragraphs_above_it() -> None:
    fp = TableFloat(
        horz_anchor="page", vert_anchor="page", left_offset_px=10.0, top_offset_px=40.0
    )
    blocks = [_table("t4", fp), _p("para one", 0), _p("para two", 1)]
    tree = create_layout_engine().layout(_doc(blocks))
    page, pb = _table_block(tree)
    assert pb.x >= 5.0 and pb.x <= 30.0
    assert pb.y >= 35.0 and pb.y <= 45.0


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "--no-header"]))
