# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Selections touching object blocks must not erase unselected text."""

import pytest
from test_editor_delete_cross_container_guard import _para, _sel

from solidwriting.editor.commands import with_selection_deleted
from solidwriting.editor.state import EditorState
from solidwriting.model.document import Document, ImageBlock, PageMargins, SectionProps, TableBlock
from solidwriting.model.ops import apply_op


def _doc(blocks: tuple) -> Document:
    return Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
        ),
        blocks=blocks,
    )


@pytest.mark.parametrize("table_first", [True, False])
@pytest.mark.parametrize("reverse", [True, False])
def test_select_all_with_table_endpoint_deletes_atomically(
    table_first: bool, reverse: bool
) -> None:
    table = TableBlock(id="table", revision=0, rows=())
    para = _para("text", "after")
    blocks = (table, para) if table_first else (para, table)
    first = ("table", 0) if table_first else ("text", 0)
    last = ("text", 5) if table_first else ("table", 0)
    if reverse:
        first, last = last, first
    doc = _doc(blocks)
    result = with_selection_deleted(EditorState(doc=doc, selection=_sel(*first, *last)))
    assert result is not None
    for op in result.ops:
        doc = apply_op(doc, op).doc
    assert len(doc.blocks) == 1
    assert doc.blocks[0].id == "text"
    assert doc.blocks[0].runs[0].text == ""


@pytest.mark.parametrize("image_first", [True, False])
@pytest.mark.parametrize("reverse", [True, False])
def test_partial_image_endpoint_preserves_unselected_text(image_first: bool, reverse: bool) -> None:
    image = ImageBlock(id="image", revision=0, src="image", width_px=20, height_px=20, align="left")
    para = _para("text", "after")
    blocks = (image, para) if image_first else (para, image)
    first = ("image", 0) if image_first else ("text", 2)
    last = ("text", 2) if image_first else ("image", 0)
    if reverse:
        first, last = last, first
    doc = _doc(blocks)
    result = with_selection_deleted(EditorState(doc=doc, selection=_sel(*first, *last)))
    assert result is not None
    for op in result.ops:
        doc = apply_op(doc, op).doc
    assert len(doc.blocks) == 1
    assert "".join(run.text for run in doc.blocks[0].runs) == ("ter" if image_first else "af")
