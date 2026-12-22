# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Cell content edits retain row-level properties."""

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
from solidwriting.model.ops import InsertTextOp, SplitParagraphOp, apply_op
from solidwriting.model.position import DocPosition


def test_cell_text_and_split_preserve_row_properties() -> None:
    char = CharStyle("Arial", 12, False, False, False, False, "#000000")
    para = Paragraph("p", 0, (Run("ab", char),), ParaStyle("left", 1, 0, 0, 0, 0))
    props = RowProps(height=RowHeight(30, "exact"), cant_split=True, repeat_header=True)
    row = TableRow((TableCell("c", (para,)),), props)
    table = TableBlock("t", 0, (row,))
    doc = Document(SectionProps(800, 1000, PageMargins(50, 50, 50, 50)), (table,))

    inserted = apply_op(doc, InsertTextOp(at=DocPosition("p", 1), text="x")).doc
    inserted_table = inserted.blocks[0]
    assert isinstance(inserted_table, TableBlock)
    assert inserted_table.rows[0].props == props

    split = apply_op(
        inserted, SplitParagraphOp(at=DocPosition("p", 1), new_block_id="tail")
    ).doc
    split_table = split.blocks[0]
    assert isinstance(split_table, TableBlock)
    assert split_table.rows[0].props == props
    assert len(split_table.rows[0].cells[0].blocks) == 2
