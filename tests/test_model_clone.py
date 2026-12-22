# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""A pasted block copy must share no id with its source.

Copy/paste moves whole blocks between documents (and duplicates them inside
one), so every node carrying an identity - the block, each table cell, each
shape inside a group or text body - has to be re-minted. A shared id would make
selection, layout caches and undo map the two copies onto each other.
"""

from __future__ import annotations

from dataclasses import replace

import pytest

from solidwriting.model.clone import clone_block, clone_blocks
from solidwriting.model.document import (
    CharStyle,
    CustomBlock,
    EquationBlock,
    ImageBlock,
    Paragraph,
    ParaStyle,
    Run,
    ShapeBlock,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)

_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)

_ids: list[str] = []


def _next_id() -> str:
    _ids.append(f"copy-{len(_ids)}")
    return _ids[-1]


def _para(block_id: str, text: str = "text") -> Paragraph:
    return Paragraph(id=block_id, revision=4, runs=(Run(text, _CHAR),), style=_PARA)


def _shape(block_id: str) -> ShapeBlock:
    inner = ShapeBlock(
        id=f"{block_id}-inner",
        revision=3,
        geometry=ShapeGeometry(preset="rect"),
        width_px=10.0,
        height_px=10.0,
        align="left",
    )
    group = ShapeGroup(
        children=(ShapeGroupChild(x_px=1.0, y_px=2.0, shape=inner),),
        child_offset_x_px=0.0,
        child_offset_y_px=0.0,
        child_extent_x_px=10.0,
        child_extent_y_px=10.0,
    )
    text = ShapeTextBody(blocks=(_para(f"{block_id}-text"),))
    return ShapeBlock(
        id=block_id,
        revision=2,
        geometry=ShapeGeometry(preset="rect"),
        width_px=20.0,
        height_px=20.0,
        align="center",
        group=group,
        text=text,
    )


def _table(block_id: str) -> TableBlock:
    cell = TableCell(id=f"{block_id}-cell", blocks=(_para(f"{block_id}-p"),))
    row = TableRow(cells=(cell,))
    return TableBlock(
        id=block_id,
        revision=1,
        rows=(row,),
        col_fractions=(1.0,),
        width_mode="fixed",
        preferred_width=None,
        align="left",
        indent_px=0.0,
    )


def _all_ids(block: object) -> set[str]:
    found: set[str] = set()
    kinds = (Paragraph, ImageBlock, EquationBlock, CustomBlock, TableBlock, ShapeBlock)
    if isinstance(block, kinds):
        found.add(block.id)
    if isinstance(block, TableBlock):
        for row in block.rows:
            for cell in row.cells:
                found.add(cell.id)
                for child in cell.blocks:
                    found |= _all_ids(child)
    if isinstance(block, ShapeBlock):
        if block.group is not None:
            for child in block.group.children:
                found |= _all_ids(child.shape)
        if block.text is not None:
            for child in block.text.blocks:
                found.add(child.id)
    return found


@pytest.mark.parametrize("kind", ["paragraph", "image", "equation", "custom", "table", "shape"])
def test_a_cloned_block_gets_a_fresh_id_and_revision_zero(kind: str) -> None:
    source = {
        "paragraph": lambda: _para("p1"),
        "image": lambda: ImageBlock(
            id="i1", revision=5, src="a.png", width_px=10.0, height_px=10.0, align="left"
        ),
        "equation": lambda: EquationBlock(
            id="e1", revision=5, equation="x", align="center", scale=1.0
        ),
        "custom": lambda: CustomBlock(
            id="c1", revision=5, custom_type="ink", data={"a": 1}
        ),
        "table": lambda: _table("t1"),
        "shape": lambda: _shape("s1"),
    }[kind]()
    _ids.clear()
    copy = clone_block(source, _next_id)
    assert copy.id not in _all_ids(source)
    assert copy.revision == 0
    assert copy.kind == source.kind


def test_a_cloned_table_remints_every_cell_and_cell_block() -> None:
    source = _table("t1")
    _ids.clear()
    copy = clone_block(source, _next_id)
    assert isinstance(copy, TableBlock)
    source_ids = _all_ids(source)
    copy_ids = _all_ids(copy)
    assert len(copy_ids) == len(source_ids)
    assert not (source_ids & copy_ids)


def test_a_cloned_shape_remints_group_members_and_text_paragraphs() -> None:
    source = _shape("s1")
    _ids.clear()
    copy = clone_block(source, _next_id)
    assert isinstance(copy, ShapeBlock)
    assert copy.group is not None
    assert copy.text is not None
    source_ids = _all_ids(source)
    copy_ids = _all_ids(copy)
    assert {"s1", "s1-inner", "s1-text"} <= source_ids
    assert len(copy_ids) == len(source_ids)
    assert not (source_ids & copy_ids)


def test_cloning_keeps_the_content_and_the_style() -> None:
    source = _para("p1", "hello")
    _ids.clear()
    copy = clone_block(source, _next_id)
    assert isinstance(copy, Paragraph)
    assert copy.runs == source.runs
    assert copy.style == source.style
    assert copy.id != source.id


def test_cloning_a_whole_range_is_ordered_and_independent() -> None:
    blocks = (_para("p1", "a"), _table("t1"), _para("p2", "b"))
    _ids.clear()
    copies = clone_blocks(blocks, _next_id)
    assert len(copies) == 3
    assert [b.kind for b in copies] == ["paragraph", "table", "paragraph"]
    source_ids = set().union(*(_all_ids(b) for b in blocks))
    copy_ids = set().union(*(_all_ids(b) for b in copies))
    assert not (source_ids & copy_ids)


def test_cloning_twice_yields_two_independent_copies() -> None:
    source = _para("p1")
    first = clone_block(source, _next_id)
    second = clone_block(source, _next_id)
    assert first.id != second.id != source.id


def test_an_unknown_block_kind_is_rejected_loudly() -> None:
    class _Weird:
        id = "w1"
        revision = 0

    with pytest.raises(TypeError, match="unsupported block kind"):
        clone_block(_Weird(), _next_id)  # type: ignore[arg-type]


def test_the_default_factory_mints_ids_that_differ_from_the_source() -> None:
    source = _para("local-abc")
    copy = clone_block(source)
    assert copy.id != source.id
    assert copy.kind == "paragraph"
    assert copy.runs == source.runs
    assert replace(source, id=copy.id, revision=0) == copy
