# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The page anchor can be dragged to a paragraph and undone as one edit."""

from dataclasses import replace
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest

from solidwriting.editor.commands import ShapePropsPatch, insert_shape, set_shape_props
from solidwriting.model.document import ImageAnchor, ImageBlock
from solidwriting.model.position import DocPosition, DocSelection


def test_anchor_drag_reanchors_paragraph_with_undo(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of("First paragraph", "Second paragraph", "Third paragraph"))
    editor.window.resize(1280, 900)
    editor.window.show()
    caret = DocPosition(block_id="p0", offset=0)
    editor.set_selection(DocSelection(anchor=caret, focus=caret))
    editor.runtime.dispatch(insert_shape("rect", "anchor-shape"))
    editor.runtime.dispatch(set_shape_props(
        "anchor-shape", ShapePropsPatch(wrap="square", anchor=ImageAnchor(
            behind=False, rel_from_h="page", rel_from_v="page",
            offset_x_px=350.0, offset_y_px=140.0,
        )),
    ))
    editor.select_object("anchor-shape")
    qapp.processEvents()
    original = tuple(block.id for block in editor.runtime.doc.blocks)
    anchor = editor._anchor_overlay
    assert anchor.isVisible()
    rect = next(page for page in editor.tree.pages if any(b.block_id == "p2" for b in page.blocks))
    paragraph = next(b for b in rect.blocks if b.block_id == "p2")
    page_index = editor.tree.pages.index(rect)
    start_xy = editor._page_to_viewport_xy(
        page_index, anchor.anchor_point.x(), anchor.anchor_point.y()
    )
    end_xy = editor._page_to_viewport_xy(page_index, anchor.anchor_point.x(), paragraph.y + 2)
    assert start_xy is not None and end_xy is not None
    start, end = QPoint(*map(round, start_xy)), QPoint(*map(round, end_xy))
    viewport = editor.view.viewport()
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(viewport, end)
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
    ids = tuple(block.id for block in editor.runtime.doc.blocks)
    assert ids.index("anchor-shape") == ids.index("p2") + 1
    qapp.processEvents()
    assert editor._anchor_overlay.anchor_paragraph_id == "p2"
    editor.runtime.undo()
    assert tuple(block.id for block in editor.runtime.doc.blocks) == original
    editor.runtime.redo()
    assert editor.reanchor_object_to_paragraph("anchor-shape", "p0")
    ids = tuple(block.id for block in editor.runtime.doc.blocks)
    assert ids.index("anchor-shape") == ids.index("p0") + 1


def test_anchor_drag_cancel_and_read_only(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of("First", "Second"))
    editor.runtime.dispatch(insert_shape("rect", "anchor-shape"))
    editor.runtime.dispatch(set_shape_props(
        "anchor-shape", ShapePropsPatch(wrap="square", anchor=ImageAnchor(
            behind=False, rel_from_h="page", rel_from_v="page",
            offset_x_px=250.0, offset_y_px=150.0,
        )),
    ))
    editor.window.show()
    editor.select_object("anchor-shape")
    qapp.processEvents()
    before = editor.runtime.doc
    anchor = editor._anchor_overlay
    xy = editor._page_to_viewport_xy(0, anchor.anchor_point.x(), anchor.anchor_point.y())
    assert xy is not None
    pos = QPoint(*map(round, xy))
    viewport = editor.view.viewport()
    QTest.mouseClick(viewport, Qt.MouseButton.LeftButton, pos=pos)
    assert editor.runtime.doc is before
    assert not editor.reanchor_object_to_paragraph("anchor-shape", "anchor-shape")
    editor.runtime.set_mode("view")
    assert not editor.reanchor_object_to_paragraph("anchor-shape", "p1")
    assert editor.runtime.doc is before


def test_anchor_drag_image_reanchors_and_undoes(build: Any, qapp: Any) -> None:
    document = doc_of("First", "Second", "Third")
    image = ImageBlock(
        id="synthetic-image", revision=0, src="", width_px=60, height_px=60, align="left",
        wrap="square", anchor=ImageAnchor(
            behind=False, rel_from_h="page", rel_from_v="page",
            offset_x_px=350, offset_y_px=140,
        ),
    )
    document = replace(document, blocks=(document.blocks[0], image, *document.blocks[1:]))
    editor = build(doc=document)
    editor.window.resize(1200, 850)
    editor.window.show()
    editor.select_object(image.id)
    qapp.processEvents()
    anchor = editor._anchor_overlay
    assert anchor.isVisible()
    paragraph = next(b for b in editor.tree.pages[0].blocks if b.block_id == "p2")
    start = editor._page_to_viewport_xy(0, anchor.anchor_point.x(), anchor.anchor_point.y())
    end = editor._page_to_viewport_xy(0, anchor.anchor_point.x(), paragraph.y + 2)
    assert start is not None and end is not None
    viewport = editor.view.viewport()
    QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=QPoint(*map(round, start)))
    QTest.mouseMove(viewport, QPoint(*map(round, end)))
    QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=QPoint(*map(round, end)))
    ids = [block.id for block in editor.runtime.doc.blocks]
    assert ids.index(image.id) == ids.index("p2") + 1
    editor.runtime.undo()
    assert editor.runtime.doc == document
