# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table clipping follows tables moved into page bands."""

from dataclasses import replace

import pytest
from test_engine import cell, doc_of, layout, para, table

from solidwriting.layout.engine import shift_placed
from solidwriting.layout.layout_tree import CellRotation


@pytest.mark.parametrize("band", ["header", "footer"])
def test_band_table_clip_tracks_shift(band: str) -> None:
    document = doc_of(para("body"), **{band: (table([[cell("band text")]]),)})
    page = layout(document).pages[0]
    placed = getattr(page, band)[0]
    assert placed.table is not None
    placed_cell = placed.table.rows[0].cells[0]
    assert placed_cell.content_clip is not None
    assert placed_cell.content_clip.y == pytest.approx(placed_cell.y)
    assert placed_cell.content_clip.y <= placed_cell.blocks[0].y
    assert placed_cell.blocks[0].y < placed_cell.content_clip.y + placed_cell.content_clip.height


def test_shifted_table_clip_and_rotation() -> None:
    document = doc_of(para("body"), footer=(table([[cell("band text")]]),))
    placed = layout(document).pages[0].footer[0]
    assert placed.table is not None
    row = placed.table.rows[0]
    old_cell = row.cells[0]
    assert old_cell.content_clip is not None
    rotated = replace(old_cell, rotation=CellRotation(angle=1.0, origin_x=10, origin_y=20))
    placed = replace(placed, table=replace(placed.table, rows=(replace(row, cells=(rotated,)),)))
    moved = shift_placed(placed, 37)
    assert moved.table is not None
    moved_cell = moved.table.rows[0].cells[0]
    assert moved_cell.content_clip is not None
    assert moved_cell.content_clip.y == pytest.approx(rotated.content_clip.y + 37)
    assert moved_cell.rotation is not None
    assert moved_cell.rotation.origin_y == 57
    assert rotated.rotation is not None and rotated.rotation.origin_y == 20
