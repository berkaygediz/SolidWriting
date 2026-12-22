# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table-builder border placement around vertically merged cells."""

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.builder.table_builder import CellSpec, TableOptions
from solidwriting.model.document import CellBorder, TableBlock, TableBorders


def test_builder_borders_account_for_rowspans_in_widest_row() -> None:
    outer = CellBorder(color="#ff0000", width_px=2)
    inner = CellBorder(color="#0000ff", width_px=1)
    doc = (
        DocumentBuilder.create()
        .table(
            [[CellSpec(text="merged", row_span=2)], ["middle", "right"]],
            TableOptions(borders=TableBorders(left=outer, right=outer, inside_v=inner)),
        )
        .build()
    )
    table = doc.blocks[0]
    assert isinstance(table, TableBlock)
    merged = table.rows[0].cells[0]
    middle, right = table.rows[1].cells
    assert merged.borders is not None
    assert middle.borders is not None
    assert right.borders is not None
    assert merged.borders.right == inner
    assert middle.borders.left == inner
    assert middle.borders.right == inner
    assert right.borders.right == outer
