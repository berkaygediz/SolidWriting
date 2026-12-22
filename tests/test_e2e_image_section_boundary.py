# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real pointer drops respect the destination section's paper size."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of, send
from PySide6.QtCore import QEventLoop
from test_object_host import (
    _client,
    _drop_image_anchor,
    _insert_image,
    _move,
    _press,
    _release,
)

from solidwriting.editor.commands import anchor_image_at
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import object_rect
from solidwriting.model.document import SectionBreak, SectionPatch
from solidwriting.ui.main_window import EditorApp


def test_pointer_image_drag_clamps_to_destination_section(build: Any, qapp: Any) -> None:
    doc = doc_of(*(["paragraph"] * 60))
    last_first = doc.blocks[20]
    last_first = replace(
        last_first,
        style=replace(
            last_first.style,
            section_break=SectionBreak(
                type="nextPage", props=SectionPatch(page_width_px=816, page_height_px=1056)
            ),
        ),
    )
    doc = replace(
        doc,
        blocks=(*doc.blocks[:20], last_first, *doc.blocks[21:]),
        section=replace(doc.section, page_width_px=500, page_height_px=800),
    )
    editor = build(doc=doc)
    image_id = _insert_image(editor, "sw-image:section", 200.0, 100.0)
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    editor.runtime.dispatch(anchor_image_at(image_id, 120.0, 900.0))
    editor.window.resize(1200, 900)
    editor.window.show()
    qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    assert editor.tree.pages[0].width_px == 816
    assert editor.tree.pages[1].width_px == 500
    editor.view.verticalScrollBar().setValue(650)
    qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)

    source = object_rect(editor.tree, image_id)
    assert source is not None and source.page_index == 0
    start = _client(editor, image_id, 50, 50)
    target = editor.view.mapFromScene(editor.view.surfaces[1].mapToScene(450, 100))
    assert editor.view.viewport().rect().contains(start)
    assert editor.view.viewport().rect().contains(target)
    editor.select_object(None)
    assert send(editor, _press(start.x(), start.y()))
    send(editor, _move(target.x(), target.y()))
    editor.object_frame._flush_move_preview()
    assert editor.object_frame_view._move_ghost.parentItem() is editor.view.surfaces[1]
    send(editor, _release(target.x(), target.y()))
    for _ in range(20):
        qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    landed = object_rect(editor.tree, image_id)
    assert landed is not None and landed.page_index == 1
    assert landed == object_rect(create_layout_engine().layout(editor.runtime.doc), image_id)
    assert sum(
        block.block_id == image_id for page in editor.tree.pages for block in page.blocks
    ) == 1
    assert 0 <= landed.x <= editor.tree.pages[1].width_px - landed.width
    assert 0 <= landed.y <= editor.tree.pages[1].height_px - landed.height
    editor.runtime.undo()
    assert object_rect(editor.tree, image_id) == source


def test_pointer_image_drag_back_across_shorter_section(build: Any, qapp: Any) -> None:
    doc = doc_of(*(["paragraph"] * 60))
    boundary = doc.blocks[20]
    boundary = replace(
        boundary,
        style=replace(
            boundary.style,
            section_break=SectionBreak(
                type="nextPage", props=SectionPatch(page_width_px=816, page_height_px=1056)
            ),
        ),
    )
    doc = replace(
        doc,
        blocks=(*doc.blocks[:20], boundary, *doc.blocks[21:]),
        section=replace(doc.section, page_width_px=500, page_height_px=800),
    )
    editor = build(doc=doc)
    image_id = _insert_image(editor, "sw-image:section-back", 200.0, 100.0)
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    editor.runtime.dispatch(anchor_image_at(image_id, 120.0, 900.0))
    editor.apply_object_move(image_id, 120.0, 1106.0, False)
    editor.window.resize(1200, 900)
    editor.window.show()
    qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    editor.view.verticalScrollBar().setValue(650)
    qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    source = object_rect(editor.tree, image_id)
    assert source is not None and source.page_index == 1 and source.y == 50
    start = _client(editor, image_id, 50, 50)
    target = editor.view.mapFromScene(editor.view.surfaces[0].mapToScene(170, 950))
    assert editor.view.viewport().rect().contains(start)
    assert editor.view.viewport().rect().contains(target)
    editor.select_object(None)
    assert send(editor, _press(start.x(), start.y()))
    send(editor, _move(target.x(), target.y()))
    editor.object_frame._flush_move_preview()
    assert editor.object_frame_view._move_ghost.parentItem() is editor.view.surfaces[0]
    send(editor, _release(target.x(), target.y()))
    for _ in range(20):
        qapp.processEvents(QEventLoop.ProcessEventsFlag.AllEvents, 20)
    landed = object_rect(editor.tree, image_id)
    assert landed is not None and landed.page_index == 0
    assert abs(landed.y - 900) <= 2
    assert landed == object_rect(create_layout_engine().layout(editor.runtime.doc), image_id)
    editor.runtime.undo()
    assert object_rect(editor.tree, image_id) == source


def test_page_offset_crosses_varying_heights() -> None:
    pages = tuple(SimpleNamespace(height_px=height) for height in (1000, 600, 800, 500))
    app = SimpleNamespace(tree=SimpleNamespace(pages=pages))
    assert EditorApp._page_and_offset(app, 0, 1650, 1000) == (2, 50)
    assert EditorApp._page_and_offset(app, 2, -650, 800) == (0, 950)
    assert EditorApp._page_and_offset(app, 1, -2000, 600) == (0, -1000)
    assert EditorApp._page_and_offset(app, 1, 2100, 600) == (3, 700)


def test_image_nudge_clamps_to_narrower_section(build: Any) -> None:
    doc = doc_of(*(["paragraph"] * 60))
    boundary = doc.blocks[20]
    boundary = replace(
        boundary,
        style=replace(
            boundary.style,
            section_break=SectionBreak(
                type="nextPage", props=SectionPatch(page_width_px=816, page_height_px=1056)
            ),
        ),
    )
    doc = replace(
        doc,
        blocks=(*doc.blocks[:20], boundary, *doc.blocks[21:]),
        section=replace(doc.section, page_width_px=500, page_height_px=800),
    )
    editor = build(doc=doc)
    image_id = _insert_image(editor, "sw-image:nudge-section", 200.0, 100.0)
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    editor.runtime.dispatch(anchor_image_at(image_id, 600.0, 900.0))
    source = object_rect(editor.tree, image_id)
    assert source is not None and source.page_index == 0
    editor.select_object(image_id)
    assert editor.nudge_selected_object(0, 200)
    landed = object_rect(editor.tree, image_id)
    assert landed is not None and landed.page_index == 1
    assert landed.x == 300 and landed.y == 44
    editor.runtime.undo()
    assert object_rect(editor.tree, image_id) == source
