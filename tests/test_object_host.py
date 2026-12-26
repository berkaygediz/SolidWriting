# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Object selection, movement, resizing and deletion on the editor host.

These tests pin the user-visible result of the host wiring: ``EditorApp``
binds object selection, and ``refresh_object_frame`` /
``refresh_multi_select_overlay`` raise the frame over a freshly inserted
shape. The implementation lives in ``solidwriting/ui/main_window.py``,
``solidwriting/ui/object_frame.py`` and the ribbon's select-after-insert
path in ``solidwriting/ui/ribbon_commands.py``."""

from __future__ import annotations

import math
from typing import Any

import pytest
from e2e_helpers import build as build  # the shared mount fixture (re-export; ruff-safe)
from e2e_helpers import doc_of, named_key, send
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow
from unified_libs.math.mathml.parse import parse_mathml

from solidwriting.editor.commands import (
    anchor_image_at,
    insert_image,
    move_anchored_shape,
    set_shape_layer,
    tr,
)
from solidwriting.editor.state import Command, EditorState, Transaction
from solidwriting.input.object_controller import HANDLES
from solidwriting.layout.geometry import object_rect
from solidwriting.model.ops import (
    ImagePropsPatch,
    SetImagePropsOp,
    SetShapePropsOp,
    ShapePropsPatch,
    locate_equation,
    locate_image,
    locate_shape,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import block_by_id, style_of_char_at, text_of_runs

# --- the pointer kit (tests/test_main_window_mouse_detail.py's shape) ----------


def _mouse(
    etype: QEvent.Type,
    x: float,
    y: float,
    button: Qt.MouseButton,
    buttons: Qt.MouseButton,
    mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> QMouseEvent:
    """A 6-arg ``QMouseEvent`` in VIEWPORT coordinates (the real route)."""
    p = QPointF(x, y)
    return QMouseEvent(etype, p, p, button, buttons, mods)


def _press(
    x: float, y: float, mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier
) -> QMouseEvent:
    return _mouse(
        QEvent.Type.MouseButtonPress, x, y, Qt.MouseButton.LeftButton,
        Qt.MouseButton.LeftButton, mods,
    )


def _move(
    x: float, y: float, mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier
) -> QMouseEvent:
    return _mouse(
        QEvent.Type.MouseMove, x, y, Qt.MouseButton.NoButton,
        Qt.MouseButton.LeftButton, mods,
    )


def _release(x: float, y: float) -> QMouseEvent:
    return _mouse(
        QEvent.Type.MouseButtonRelease, x, y, Qt.MouseButton.LeftButton,
        Qt.MouseButton.NoButton,
    )


# --- document / geometry helpers ----------------------------------------------


def _caret(editor: Any) -> None:
    """A collapsed top-level caret - the precondition ``insert_shape`` checks."""
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=0),
            focus=DocPosition(block_id="p0", offset=0),
        )
    )


def _shapes(editor: Any) -> list[str]:
    doc = editor.runtime.doc
    return [b.id for b in doc.blocks if locate_shape(doc, b.id) is not None]


def _insert_shape(editor: Any, item_id: str, name: str) -> str:
    """The ribbon's own insert path (``RibbonCommands._insert_shape``) → its id."""
    before = set(_shapes(editor))
    _caret(editor)
    editor._ribbon_ctl._insert_shape(item_id, name)  # noqa: SLF001 - the seam under test
    fresh = [i for i in _shapes(editor) if i not in before]
    assert len(fresh) == 1, f"the insert landed {fresh} (shapes before={sorted(before)})"
    return fresh[0]


def _client(editor: Any, block_id: str, dx: float = 0.0, dy: float = 0.0) -> QPointF:
    """A viewport point ``dx``/``dy`` into ``block_id``'s laid-out rect."""
    rect = object_rect(editor.tree, block_id)
    assert rect is not None, f"{block_id} has no laid-out rect"
    page = editor.view.surfaces[rect.page_index]
    return editor.view.mapFromScene(page.mapToScene(rect.x + dx, rect.y + dy))


def _handle_client(editor: Any, name: str) -> QPointF:
    """The viewport point at handle ``name``'s centre (frame box, not the rect)."""
    frame = editor.object_frame_view.frame_item
    index = next(i for i, spec in enumerate(HANDLES) if spec.name == name)
    page = frame.parentItem()
    assert page is not None, "the frame is not mounted on a page"
    return editor.view.mapFromScene(page.mapToScene(frame.handle_center(index)))


def _rotate_client(editor: Any) -> QPointF:
    """The viewport point at the rotate circle's centre."""
    frame = editor.object_frame_view.frame_item
    page = frame.parentItem()
    assert page is not None, "the frame is not mounted on a page"
    return editor.view.mapFromScene(page.mapToScene(frame.rotate_center()))


def _shape_of(editor: Any, block_id: str) -> Any:
    loc = locate_shape(editor.runtime.doc, block_id)
    assert loc is not None, f"{block_id} is not a shape"
    return loc.block


def _drop_anchor(block_id: str) -> Command:
    """De-anchor a shape so a test can pin the in-flow (non-floating) path.

    A fresh insert is anchored; the patch sentinel ``None`` clears the
    anchor field, exactly what the wrap toggle does."""

    def command(state: EditorState) -> Transaction | None:
        return tr(
            [SetShapePropsOp(block_id=block_id, patch=ShapePropsPatch(anchor=None))],
            state.selection,
            "command",
        )

    return command


def _images(editor: Any) -> list[str]:
    doc = editor.runtime.doc
    return [b.id for b in doc.blocks if locate_image(doc, b.id) is not None]


def _insert_image(editor: Any, src: str, width_px: float, height_px: float) -> str:
    """The command the ribbon's Insert Image fires (it seeds an anchor)."""
    before = set(_images(editor))
    _caret(editor)
    editor.runtime.dispatch(insert_image(src, width_px, height_px))
    fresh = [i for i in _images(editor) if i not in before]
    assert len(fresh) == 1, f"the insert landed {fresh} (images before={sorted(before)})"
    return fresh[0]


def _image_of(editor: Any, block_id: str) -> Any:
    loc = locate_image(editor.runtime.doc, block_id)
    assert loc is not None, f"{block_id} is not an image"
    return loc.image


def _drop_image_anchor(block_id: str) -> Command:
    """De-anchor an image so a test can pin the in-flow (non-floating) path."""

    def command(state: EditorState) -> Transaction | None:
        return tr(
            [SetImagePropsOp(block_id=block_id, patch=ImagePropsPatch(anchor=None))],
            state.selection,
            "command",
        )

    return command


def _separate(editor: Any, block_id: str, dy: float) -> None:
    """Park an anchored shape ``dy`` px below its current offset.

    Fresh inserts all seed at the same centred spot, so two of them
    overlap exactly and the second press hits the first shape again; tests
    that need two pickable shapes must part them first."""
    shp = _shape_of(editor, block_id)
    assert shp.anchor is not None
    editor.runtime.dispatch(
        move_anchored_shape(block_id, shp.anchor.offset_x_px, shp.anchor.offset_y_px + dy)
    )


# --- select --------------------------------------------------------------------


def test_inserting_a_shape_selects_it_and_pins_the_frame(build: Any) -> None:
    """``insertShapeAndSelect`` - insert ⇒ select ⇒ frame.

The ribbon mints the id, the insert commits, and the shape becomes the
    selected object with the frame pinned over its rect (± the 2px border)
    plus all 8 handles and the rotate circle - the state the old stub never reached."""
    editor = build()
    shape_id = _insert_shape(editor, "rect", "Rectangle")

    assert editor.selected_object_id() == shape_id
    assert editor.has_selected_object() is True
    assert editor.selected_is_shape() is True

    frame = editor.object_frame_view.frame_item
    assert frame.isVisible() is True, "the selection frame never rose"
    assert frame.has_box is True

    rect = object_rect(editor.tree, shape_id)
    assert rect is not None
    box = frame.box
    # objectController ``frame.style`` = the rect outset by its 2px border.
    assert (
        box.left(), box.top(), box.width(), box.height()
    ) == (
        rect.x - 2.0, rect.y - 2.0, rect.width + 4.0, rect.height + 4.0
    )
    assert [frame.handle_shown(i) for i in range(8)] == [True] * 8
    assert frame.rotate_shown is True


def test_a_body_press_selects_the_shape_under_the_pointer(build: Any) -> None:
    """A press inside the shape's body selects it (and is consumed).

    Before this fix the same press fell through to the text-selection path, which
    is why a shape could not be picked up at all.
    """
    editor = build()
    shape_id = _insert_shape(editor, "rect", "Rectangle")
    rect = object_rect(editor.tree, shape_id)
    assert rect is not None

    editor.select_object(None)
    assert editor.object_frame_view.frame_item.isVisible() is False

    pt = _client(editor, shape_id, rect.width / 2, rect.height / 2)
    assert send(editor, _press(pt.x(), pt.y())) is True, "the body press leaked to Qt"
    assert editor.selected_object_id() == shape_id
    assert editor.object_frame_view.frame_item.isVisible() is True
    send(editor, _release(pt.x(), pt.y()))
    assert editor.object_frame_view.active_capture is None


# --- move ------------------------------------------------------------------------


def test_dragging_the_body_moves_the_freshly_inserted_shape(build: Any) -> None:
    """A fresh insert is anchored, so pressing inside the shape's body
    and dragging commits a real offset change - the drag an inline shape can
    never arm. Snap-to-grid is off by default, so the delta lands exactly
    (whole pixels: the controller rounds the committed offset)."""
    editor = build()
    shape_id = _insert_shape(editor, "rect", "Rectangle")
    shp = _shape_of(editor, shape_id)
    assert shp.anchor is not None, "a fresh insert must be draggable"
    base_x, base_y = shp.anchor.offset_x_px, shp.anchor.offset_y_px

    rect = object_rect(editor.tree, shape_id)
    assert rect is not None
    pt = _client(editor, shape_id, rect.width / 2, rect.height / 2)
    assert send(editor, _press(pt.x(), pt.y())) is True, "the body press leaked to Qt"
    assert editor.selected_object_id() == shape_id
    send(editor, _move(pt.x() + 40, pt.y() + 30))
    send(editor, _release(pt.x() + 40, pt.y() + 30))

    shp = _shape_of(editor, shape_id)
    assert shp.anchor is not None
    assert shp.anchor.offset_x_px == math.floor(base_x + 40 + 0.5)
    assert shp.anchor.offset_y_px == math.floor(base_y + 30 + 0.5)
    moved = object_rect(editor.tree, shape_id)
    assert moved is not None and (moved.x, moved.y) != (rect.x, rect.y)


# --- resize / rotate -----------------------------------------------------------


def test_dragging_the_se_handle_resizes_the_shape(build: Any) -> None:
    """Dragging the se handle resizes the shape."""
    editor = build()
    shape_id = _insert_shape(editor, "rect", "Rectangle")
    shp = _shape_of(editor, shape_id)
    assert (shp.width_px, shp.height_px) == (180.0, 120.0)

    se = _handle_client(editor, "se")
    assert editor.object_frame_view.handle_at(se.x(), se.y()) == "se"
    assert send(editor, _press(se.x(), se.y())) is True
    assert editor.object_frame_view.active_capture == "handle:se"

    send(editor, _move(se.x() + 40, se.y() + 30))
    send(editor, _release(se.x() + 40, se.y() + 30))

    shp = _shape_of(editor, shape_id)
    assert (shp.width_px, shp.height_px) == (225.0, 150.0)
    assert editor.object_frame_view.active_capture is None, "the capture never released"


def test_dragging_the_rotate_handle_rotates_the_shape(build: Any) -> None:
    """Dragging the rotate handle rotates the shape."""
    editor = build()
    shape_id = _insert_shape(editor, "rect", "Rectangle")
    assert _shape_of(editor, shape_id).rotation is None

    rc = _rotate_client(editor)
    assert editor.object_frame_view.rotate_at(rc.x(), rc.y()) is True
    viewport = editor.view.viewport()
    assert send(editor, _press(rc.x(), rc.y())) is True
    assert editor.object_frame_view.active_capture == "rotate"
    assert viewport.cursor().shape() == Qt.CursorShape.ClosedHandCursor

    send(editor, _move(rc.x(), rc.y() + 60))
    send(editor, _release(rc.x(), rc.y() + 60))

    shp = _shape_of(editor, shape_id)
    assert shp.rotation is not None
    # The pointer vector FROM THE SHAPE CENTRE: the rotate circle sits 17px past
    # the frame's right edge (8px gap + 18/2), the frame is the rect outset 2px,
    # so it starts 90 + 2 + 17 = 109px east of centre and is dragged 60px south.
    expected = math.degrees(math.atan2(60.0, 90.0 + 2.0 + 17.0))
    assert abs(shp.rotation - expected) < 1e-6, shp.rotation
    assert editor.object_frame_view.active_capture is None
    assert viewport.cursor().shape() != Qt.CursorShape.ClosedHandCursor


# --- multi-select + delete ------------------------------------------------------


def test_shift_clicking_a_second_shape_builds_the_multi_select(build: Any) -> None:
    """``toggleObjectSelection`` +.

A plain click re-selects the first shape; shift-clicking a second demotes
    the first into the co-selected set, makes the clicked one primary (it
    keeps the handles) and outlines every co-selected shape on its page."""
    editor = build()
    first = _insert_shape(editor, "rect", "Rectangle")
    second = _insert_shape(editor, "ellipse", "Ellipse")
    assert second != first
    _separate(editor, second, 400.0)

    pt = _client(editor, first, 40, 40)
    send(editor, _press(pt.x(), pt.y()))
    send(editor, _release(pt.x(), pt.y()))
    assert editor.selected_object_id() == first, "the plain click missed the first shape"

    pt = _client(editor, second, 40, 40)
    send(editor, _press(pt.x(), pt.y(), Qt.KeyboardModifier.ShiftModifier))
    send(editor, _release(pt.x(), pt.y()))

    ids = editor.all_selected_object_ids()
    assert len(ids) == 2 and ids[-1] == second, f"multi-select wrong: {ids}"
    assert editor.can_group_selection() is True
    assert editor.selected_shape_ids() == [first, second]

    shown = [item for item in editor.co_select_overlay.items if item.shown]
    assert len(shown) == len(ids) - 1, "one outline per co-selected (non-primary) shape"
    rect = object_rect(editor.tree, first)
    assert rect is not None
    box = shown[0].box
    assert (box.left(), box.top(), box.width(), box.height()) == (
        rect.x - 2.0, rect.y - 2.0, rect.width + 4.0, rect.height + 4.0
    )
    assert shown[0].parentItem() is editor.view.surfaces[rect.page_index]


def test_delete_removes_every_selected_shape_and_clears_the_frame(build: Any) -> None:
    """Delete removes every selected shape and clears the frame."""
    editor = build()
    first = _insert_shape(editor, "rect", "Rectangle")
    second = _insert_shape(editor, "ellipse", "Ellipse")
    _separate(editor, second, 400.0)

    pt = _client(editor, first, 40, 40)
    send(editor, _press(pt.x(), pt.y()))
    send(editor, _release(pt.x(), pt.y()))
    pt = _client(editor, second, 40, 40)
    send(editor, _press(pt.x(), pt.y(), Qt.KeyboardModifier.ShiftModifier))
    send(editor, _release(pt.x(), pt.y()))
    assert len(editor.all_selected_object_ids()) == 2

    editor.handle_key_press(named_key(Qt.Key.Key_Delete))

    assert _shapes(editor) == [], "Delete left a selected shape behind"
    assert editor.selected_object_id() is None
    assert editor.has_selected_object() is False
    assert editor.object_frame_view.frame_item.isVisible() is False
    assert not any(item.shown for item in editor.co_select_overlay.items)


# --- nudge ----------------------------------------------------------------------


def test_nudging_an_in_flow_shape_falls_through_to_text_navigation(build: Any) -> None:
    """A fresh insert is anchored now, so the in-flow
    half de-anchors the shape explicitly - the patch sentinel ``None`` clears
    the anchor - and every later assertion stands unchanged."""
    editor = build()
    shape_id = _insert_shape(editor, "rect", "Rectangle")
    editor.runtime.dispatch(_drop_anchor(shape_id))
    assert _shape_of(editor, shape_id).anchor is None, "the de-anchor did not land"

    rect = object_rect(editor.tree, shape_id)
    assert rect is not None
    assert editor.nudge_selected_object(10.0, 10.0) is False
    moved = object_rect(editor.tree, shape_id)
    assert moved is not None and (moved.x, moved.y) == (rect.x, rect.y)

    # Lift it into the anchored layer (``set_shape_layer``) and it nudges for real.
    editor.runtime.dispatch(set_shape_layer(shape_id, False))
    shp = _shape_of(editor, shape_id)
    assert shp.anchor is not None, "set_shape_layer did not anchor the shape"
    before = object_rect(editor.tree, shape_id)
    assert before is not None
    assert editor.nudge_selected_object(10.0, 10.0) is True
    after = object_rect(editor.tree, shape_id)
    assert after is not None
    assert (after.x, after.y) == (before.x + 10.0, before.y + 10.0)


def test_nudging_an_anchored_image_moves_it_like_a_shape(build: Any) -> None:
    """Arrow keys nudge an ANCHORED image exactly like a shape (keyboard
    half). ``nudge_selected_object`` carried only a shape branch, so the arrows
    were consumed by the frame yet moved nothing for a floating image even
    though ``move_anchored_image`` fully supports it. The same 24px overhang
    clamp applies to both kinds."""
    editor = build()
    image_id = _insert_image(editor, "sw-image:pw", 160.0, 120.0)
    editor.select_object(image_id)
    img = _image_of(editor, image_id)
    assert img.anchor is not None, "a fresh insert must be draggable"
    base_x, base_y = img.anchor.offset_x_px, img.anchor.offset_y_px

    rect = object_rect(editor.tree, image_id)
    assert rect is not None
    assert editor.nudge_selected_object(10.0, 10.0) is True
    moved = object_rect(editor.tree, image_id)
    assert moved is not None
    assert (moved.x, moved.y) == (rect.x + 10.0, rect.y + 10.0)
    img = _image_of(editor, image_id)
    assert img.anchor is not None
    assert img.anchor.offset_x_px == base_x + 10.0
    assert img.anchor.offset_y_px == base_y + 10.0

    # An in-flow image falls through to text navigation, like an in-flow shape.
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    assert _image_of(editor, image_id).anchor is None, "the de-anchor did not land"
    assert editor.nudge_selected_object(10.0, 10.0) is False


def test_a_nudge_can_carry_an_anchored_image_onto_the_next_page(build: Any) -> None:
    """An anchored object's PAGE is decided by document order, never by its
    offset: the engine appends it to whatever page is current when the block is
    reached and measures ``offset_y_px`` from THAT page's top. The nudge would
    clamp to the starting page, so a photo could never leave it - measured, an
    offset of 2200 on a 1056px page still landed on the same page, 1144px past
    the paper. The nudge now resolves the target page and re-sequences the
    block so it really lays out there, which is what OOXML does when a floating
    object is dragged past the bottom of its page."""
    # ~60 paragraphs of a full 624px line spills to several pages.
    editor = build(doc=doc_of(*(["word " * 80] * 60)))
    assert len(editor.tree.pages) > 2, "the fixture must span several pages"

    image_id = _insert_image(editor, "sw-image:pw", 200.0, 100.0)
    # ``anchor_image_at`` only lifts an IN-FLOW image, and a fresh insert is
    # already anchored - so drop that anchor first or the command no-ops.
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    editor.runtime.dispatch(anchor_image_at(image_id, 0.0, 900.0))
    editor.select_object(image_id)
    img = _image_of(editor, image_id)
    assert img.anchor is not None
    start = object_rect(editor.tree, image_id)
    assert start is not None
    assert (start.page_index, start.y) == (0, 900.0)

    # +200 lands 44px past the bottom of a 1056px page: one page down, same spot.
    assert editor.nudge_selected_object(0.0, 200.0) is True
    landed = object_rect(editor.tree, image_id)
    assert landed is not None
    assert landed.page_index == 1, "the nudge stayed clamped to the starting page"
    assert landed.y == 900.0 + 200.0 - 1056.0

    # However far the drop runs it lands at a valid spot on a real page - never
    # past the bottom of the paper, which is where a bare oversized offset would
    # leave it, since the page is fixed by document order and not by the offset.
    # The paper is a hard boundary now: no overhang past either edge.
    assert editor.nudge_selected_object(0.0, 10_000.0) is True
    bottom = object_rect(editor.tree, image_id)
    assert bottom is not None
    assert 0 <= bottom.page_index < len(editor.tree.pages)
    assert bottom.y <= 1056.0 - 100.0


def test_drag_preview_moves_the_image_and_frame_onto_the_target_page(build: Any) -> None:
    """Cross-page drag is an overlay preview; the committed model stays put."""
    editor = build(doc=doc_of(*(["word " * 80] * 60)))
    image_id = _insert_image(editor, "sw-image:pw", 200.0, 100.0)
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    editor.runtime.dispatch(anchor_image_at(image_id, 0.0, 900.0))
    editor.select_object(image_id)

    image = _image_of(editor, image_id)
    assert image.anchor is not None
    source = object_rect(editor.tree, image_id)
    assert source is not None and (source.page_index, source.y) == (0, 900.0)
    original_anchor = image.anchor
    original_tree_rect = source

    editor._begin_object_move_preview(image_id)
    editor._preview_object_move(
        image_id,
        original_anchor.offset_x_px,
        original_anchor.offset_y_px + 200.0,
    )
    editor.object_frame._flush_move_preview()

    # The pointer preview crossed onto page 1 (y=44), but neither the command
    # model nor the laid-out source object has moved before mouse release.
    assert _image_of(editor, image_id).anchor == original_anchor
    assert object_rect(editor.tree, image_id) == original_tree_rect

    view = editor.view
    overlay = editor.object_frame_view
    source_page = view.surfaces[0]
    target_page = view.surfaces[1]
    source_ghost = overlay._ghost
    target_ghost = overlay._move_ghost
    assert source_ghost.parentItem() is source_page
    assert source_ghost.isVisible()
    assert source_ghost._draw_backdrop is True
    assert source_ghost._draw_image is False
    assert source_ghost._box.x() == source.x
    assert source_ghost._box.y() == source.y
    assert target_ghost.parentItem() is target_page
    assert target_ghost.isVisible()
    assert target_ghost._draw_backdrop is False
    assert target_ghost._draw_image is True
    assert target_ghost._box.x() == 0.0
    assert target_ghost._box.y() == 44.0
    assert overlay._frame.parentItem() is target_page

    # Returning to the origin page hides the destination layer and restores
    # the ordinary single-page composite preview and selection frame.
    editor._preview_object_move(
        image_id,
        original_anchor.offset_x_px,
        original_anchor.offset_y_px + 20.0,
    )
    editor.object_frame._flush_move_preview()
    assert not target_ghost.isVisible()
    assert overlay._frame.parentItem() is source_page
    assert source_ghost.isVisible()
    assert source_ghost._draw_backdrop is True
    assert source_ghost._draw_image is True

    editor._end_object_move_preview()


def test_a_small_nudge_keeps_an_anchored_image_on_its_page(build: Any) -> None:
    """The page crossing is only reached when the drop really crosses: a nudge
    that stays inside the page must not shuffle the block in document order, or
    every arrow key would re-sequence the body for no reason."""
    editor = build(doc=doc_of(*(["word " * 80] * 60)))
    image_id = _insert_image(editor, "sw-image:pw", 200.0, 100.0)
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    editor.runtime.dispatch(anchor_image_at(image_id, 0.0, 200.0))
    editor.select_object(image_id)
    start = object_rect(editor.tree, image_id)
    assert start is not None and (start.page_index, start.y) == (0, 200.0)

    assert editor.nudge_selected_object(0.0, 40.0) is True
    moved = object_rect(editor.tree, image_id)
    assert moved is not None
    assert (moved.page_index, moved.y) == (0, 240.0)


def test_a_drag_cannot_park_an_object_off_the_paper(build: Any) -> None:
    """The PAPER is a hard boundary on both axes, for BOTH entry points.

    An object may sit anywhere ON the sheet - including in the margin, which
    is where OOXML parks a floating picture - but it may never hang off an
    edge: a inactive 24px overhang let a drag park a box partly off-page, and
    the arrow keys had the same hole on X. Past the bottom the move still
    crosses onto the next page (see the test above), landing inside that
    page's own paper; past the top it stops dead, which is also what keeps a
    10px Up at y=0 from wrapping around: the landing offset is measured from
    the page the block REALLY lands on (measured, it would return 1046,
    clamped to 956, so the arrow teleported the object to the bottom of the
    very page it was already on)."""
    editor = build(doc=doc_of(*(["word " * 80] * 60)))
    page = editor.tree.pages[0]
    page_w, page_h = float(page.width_px), float(page.height_px)

    def page_framed() -> str:
        """A fresh image pinned page-absolute at (100, 200) on the first page.

        Each case gets its OWN object: a big move takes the previous one to
        another page, and a page-framed anchor then keeps its page on a reset.
        """
        image_id = _insert_image(editor, "sw-image:edge", 200.0, 100.0)
        # ``anchor_image_at`` only lifts an IN-FLOW image, and a fresh insert is
        # already anchored - so drop that anchor first or the command no-ops.
        editor.runtime.dispatch(_drop_image_anchor(image_id))
        editor.runtime.dispatch(anchor_image_at(image_id, 100.0, 200.0))
        editor.select_object(image_id)
        at = object_rect(editor.tree, image_id)
        assert at is not None and (at.page_index, at.x, at.y) == (0, 100.0, 200.0)
        return image_id

    def rect(block_id: str) -> Any:
        r = object_rect(editor.tree, block_id)
        assert r is not None
        return r

    def drag(block_id: str, dx: float, dy: float) -> None:
        # ``apply_object_move`` takes the anchor's own offset space, which for
        # a page-framed anchor IS page coordinates, so a delta is a page delta.
        a = _image_of(editor, block_id).anchor
        assert a is not None
        editor.apply_object_move(
            block_id, a.offset_x_px + dx, a.offset_y_px + dy, False
        )

    # Far LEFT: the left edge stops flush with the sheet, never into the gutter.
    left_id = page_framed()
    assert editor.nudge_selected_object(-5000.0, 0.0) is True
    assert rect(left_id).x == 0.0
    # Far RIGHT: the right edge stops flush with the sheet.
    right_id = page_framed()
    assert editor.nudge_selected_object(5000.0, 0.0) is True
    right = rect(right_id)
    assert right.x + right.width == page_w
    # Far UP: the top edge, and no wrap-around onto the bottom of the page.
    up_id = page_framed()
    assert editor.nudge_selected_object(0.0, -5000.0) is True
    up = rect(up_id)
    assert (up.page_index, up.y) == (0, 0.0)
    # A 10px Up AT the edge stops dead too: the landing offset would be
    # measured from a phantom page the block never reached (1046, clamped to
    # 956), so the arrow teleported the object to the bottom of its own page.
    assert editor.nudge_selected_object(0.0, -10.0) is True
    pinned = rect(up_id)
    assert (pinned.page_index, pinned.y) == (0, 0.0), "the arrow wrapped to the bottom"
    # Far DOWN still crosses onto the next page, inside that page's paper.
    down_id = page_framed()
    assert editor.nudge_selected_object(0.0, 10_000.0) is True
    down = rect(down_id)
    assert down.page_index > 0
    assert 0.0 <= down.y <= page_h - down.height

    # The mouse path clamps exactly the same way.
    left_id = page_framed()
    drag(left_id, -5000.0, 0.0)
    assert rect(left_id).x == 0.0
    right_id = page_framed()
    drag(right_id, 5000.0, 0.0)
    right = rect(right_id)
    assert right.x + right.width == page_w
    up_id = page_framed()
    drag(up_id, 0.0, -5000.0)
    up = rect(up_id)
    assert (up.page_index, up.y) == (0, 0.0)
    drag(up_id, 0.0, -10.0)
    pinned = rect(up_id)
    assert (pinned.page_index, pinned.y) == (0, 0.0), "the drag wrapped to the bottom"
    down_id = page_framed()
    drag(down_id, 0.0, 10_000.0)
    down = rect(down_id)
    assert down.page_index > 0
    assert 0.0 <= down.y <= page_h - down.height


def test_a_fresh_object_cannot_be_shoved_off_the_paper(build: Any) -> None:
    """A freshly inserted image/shape is framed on its ANCHOR PARAGRAPH
    (``_seed_floating_anchor`` -> ``anchor_for``), so its offsets are
    flow-relative and the page-framed clamp never saw it: measured, a 5000px
    shove up left it 4884px ABOVE the sheet, and the same shove down
    re-sequenced it 4160px past the bottom of the page it moved to. The
    landing is clamped first and only then converted into the anchor's own
    offset space; a drop that crosses a page lifts the anchor to a page frame
    AT that landing, which is what OOXML does to an object dropped on another
    page (flow+offset would place it wherever the flow happened to be)."""
    editor = build(doc=doc_of(*(["word " * 80] * 60)))
    page = editor.tree.pages[0]
    page_w, page_h = float(page.width_px), float(page.height_px)

    image_id = _insert_image(editor, "sw-image:fresh", 200.0, 100.0)
    editor.select_object(image_id)
    fresh = _image_of(editor, image_id).anchor
    assert fresh is not None and fresh.rel_from_v == "paragraph"
    start = object_rect(editor.tree, image_id)
    assert start is not None

    # Up: stops at the top edge instead of sailing above the sheet, and the
    # anchor keeps its frame - the object has not changed pages.
    assert editor.nudge_selected_object(0.0, -5000.0) is True
    up = object_rect(editor.tree, image_id)
    assert up is not None and (up.page_index, up.y) == (start.page_index, 0.0)
    assert _image_of(editor, image_id).anchor.rel_from_v == "paragraph"

    # Down: it still crosses onto another page - INSIDE that page's paper,
    # lifted to a page frame so the landing is a real spot on it.
    assert editor.nudge_selected_object(0.0, 10_000.0) is True
    down = object_rect(editor.tree, image_id)
    assert down is not None and down.page_index > start.page_index
    assert 0.0 <= down.y <= page_h - down.height
    assert _image_of(editor, image_id).anchor.rel_from_v == "page"

    # The mouse path, on a fresh object of its own.
    other = _insert_image(editor, "sw-image:fresh2", 200.0, 100.0)
    editor.select_object(other)
    a = _image_of(editor, other).anchor
    assert a is not None and a.rel_from_v == "paragraph"
    editor.apply_object_move(other, a.offset_x_px, a.offset_y_px - 5000.0, False)
    dragged = object_rect(editor.tree, other)
    assert dragged is not None and dragged.y == 0.0
    assert 0.0 <= dragged.x and dragged.x + dragged.width <= page_w


def test_dragging_an_in_flow_image_lifts_it_onto_the_floating_layer(build: Any) -> None:
    """Grabbing an IN-FLOW image and dragging past the dead zone seeds a
    page-absolute anchor at the grab spot, so the same drag keeps moving it and
    the committed offset lands exactly where the pointer left it."""
    editor = build()
    image_id = _insert_image(editor, "sw-image:lift", 160.0, 120.0)
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    assert _image_of(editor, image_id).anchor is None, "the de-anchor did not land"

    rect = object_rect(editor.tree, image_id)
    assert rect is not None
    pt = _client(editor, image_id, rect.width / 2, rect.height / 2)
    assert send(editor, _press(pt.x(), pt.y())) is True, "the body press leaked to Qt"
    send(editor, _move(pt.x() + 40, pt.y() + 30))
    send(editor, _release(pt.x() + 40, pt.y() + 30))

    img = _image_of(editor, image_id)
    assert img.anchor is not None, "the drag never lifted the image off the flow"
    assert img.anchor.rel_from_h == "page"
    assert img.anchor.rel_from_v == "page"
    assert img.anchor.behind is False
    assert img.anchor.offset_x_px == math.floor(rect.x + 40 + 0.5)
    assert img.anchor.offset_y_px == math.floor(rect.y + 30 + 0.5)


def test_clicking_an_in_flow_image_does_not_lift_it(build: Any) -> None:
    """A press that never leaves the dead zone is a plain click: the image is
    selected but stays in the flow - no anchor is seeded behind the user's back."""
    editor = build()
    image_id = _insert_image(editor, "sw-image:tap", 160.0, 120.0)
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    assert _image_of(editor, image_id).anchor is None, "the de-anchor did not land"

    rect = object_rect(editor.tree, image_id)
    assert rect is not None
    pt = _client(editor, image_id, rect.width / 2, rect.height / 2)
    assert send(editor, _press(pt.x(), pt.y())) is True
    send(editor, _release(pt.x(), pt.y()))

    assert editor.selected_object_id() == image_id
    assert _image_of(editor, image_id).anchor is None, "a mere click seeded an anchor"


def test_every_handle_on_an_in_flow_image_does_real_work(build: Any) -> None:
    """The frame on an IN-FLOW image is honest, not a false promise.
    The earlier fixes made each handle keep its word - the body drag lifts the object
    onto the floating layer (pinned above), and the SE handle commits a real
    width/height change even while the image stays in the flow, because the
    resize patch never required an anchor. Pulling the handles off in-flow
    objects would only delete working resize, so they stay."""
    editor = build()
    image_id = _insert_image(editor, "sw-image:honest", 160.0, 120.0)
    editor.runtime.dispatch(_drop_image_anchor(image_id))
    img = _image_of(editor, image_id)
    assert img.anchor is None and (img.width_px, img.height_px) == (160.0, 120.0)
    editor.select_object(image_id)

    se = _handle_client(editor, "se")
    assert editor.object_frame_view.handle_at(se.x(), se.y()) == "se"
    assert send(editor, _press(se.x(), se.y())) is True
    assert editor.object_frame_view.active_capture == "handle:se"
    send(editor, _move(se.x() + 40, se.y() + 30))
    send(editor, _release(se.x() + 40, se.y() + 30))

    img = _image_of(editor, image_id)
    assert img.width_px > 160.0 and img.height_px > 120.0, "the resize did not commit"
    assert img.anchor is None, "the resize quietly floated the image"
    assert editor.object_frame_view.active_capture is None, "the capture never released"


# --- equations (an inserted equation must be deletable) ----------------------


def test_a_click_selects_the_inserted_equation_so_it_can_be_deleted(build: Any) -> None:
    """A click selects the inserted equation so it can be deleted."""
    editor = build()
    _caret(editor)
    equation = MathEquation(root=MathRow(children=(MathIdent(text="x"),)), display=True)
    editor._ribbon_ctl._apply_equation(equation)  # noqa: SLF001 - the seam under test

    doc = editor.runtime.doc
    ids = [b.id for b in doc.blocks if locate_equation(doc, b.id) is not None]
    assert len(ids) == 1, f"expected one inserted equation, got {ids}"
    editor.select_object(None)

    rect = object_rect(editor.tree, ids[0])
    assert rect is not None
    pt = _client(editor, ids[0], rect.width / 2, rect.height / 2)
    assert send(editor, _press(pt.x(), pt.y())) is True, "the equation body press leaked"
    assert editor.selected_object_id() == ids[0]
    assert editor.object_frame_view.frame_item.isVisible() is True
    send(editor, _release(pt.x(), pt.y()))

    editor.handle_key_press(named_key(Qt.Key.Key_Delete))

    assert locate_equation(editor.runtime.doc, ids[0]) is None, "Delete spared the equation"
    assert editor.selected_object_id() is None
    assert editor.object_frame_view.frame_item.isVisible() is False


def test_open_equation_editor_seeds_edit_and_routes_apply(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The edit-mode twin of the Insert-tab flow (the wired-up command layer).

    ``open_equation_editor(edit=...)`` seeds ``initial_mathml`` /
    ``editing`` / ``initial_display`` from the EXISTING equation, and Apply
    dispatches the undoable EDIT commands instead of an insert: display ->
    ``edit_equation_cmd`` on the same block (no new block, display normalized
    True), inline -> ``edit_inline_equation_cmd`` at the U+FFFC offset, which
    preserves the run style and forces ``display=False`` even when the panel
    was toggled to display while editing.
    """
    from solidwriting.ui import ribbon_commands as rc

    editor = build()
    _caret(editor)
    equation = MathEquation(root=MathRow(children=(MathIdent(text="x"),)), display=True)
    editor._ribbon_ctl._apply_equation(equation)  # noqa: SLF001 - the insert seam
    doc = editor.runtime.doc
    block_id = next(b.id for b in doc.blocks if locate_equation(doc, b.id) is not None)

    captured: dict[str, Any] = {}

    def _capture(options: Any, theme: Any = None, **_kw: Any) -> Any:
        captured["options"] = options
        return None  # _dialog(None) is a no-op

    monkeypatch.setattr(rc, "show_equation_editor", _capture)

    # --- display block: seed + in-place edit ---
    editor._ribbon_ctl.open_equation_editor(  # noqa: SLF001 - the ribbon seam
        edit=rc.EquationEdit(block_id=block_id, equation=equation)
    )
    opts = captured["options"]
    assert opts.editing is True and opts.initial_display is True
    assert opts.initial_mathml is not None
    assert parse_mathml(opts.initial_mathml).root == equation.root  # round-trip seed

    y = MathEquation(root=MathRow(children=(MathIdent(text="y"),)), display=True)
    opts.on_apply(y)
    doc = editor.runtime.doc
    assert [b.id for b in doc.blocks if locate_equation(doc, b.id) is not None] == [
        block_id
    ], "the edit created a second equation block"
    blk = next((b for b in doc.blocks if b.id == block_id), None)  # block_by_id: paragraphs only
    assert blk is not None and blk.kind == "equation"
    assert blk.equation.display is True and blk.equation.root.children == (
        MathIdent(text="y"),
    )

    # --- inline: seed + run replace at the U+FFFC offset ---
    _caret(editor)
    z = MathEquation(root=MathRow(children=(MathIdent(text="z"),)), display=False)
    editor._ribbon_ctl._apply_equation(z)  # noqa: SLF001 - display=False -> inline insert
    pid: str | None = None
    offset = -1
    for b in editor.runtime.doc.blocks:
        if b.kind != "paragraph":
            continue
        i = text_of_runs(b.runs).find("\N{OBJECT REPLACEMENT CHARACTER}")
        if i != -1:
            pid, offset = b.id, i
            break
    assert pid is not None and offset >= 0, "the inline insert left no U+FFFC run"

    editor._ribbon_ctl.open_equation_editor(  # noqa: SLF001 - the ribbon seam
        edit=rc.EquationEdit(block_id=pid, equation=z, offset=offset)
    )
    opts2 = captured["options"]
    assert opts2.editing is True and opts2.initial_display is False

    w = MathEquation(root=MathRow(children=(MathIdent(text="w"),)), display=True)
    opts2.on_apply(w)  # panel display toggle ON must not turn it into a block
    blk2 = block_by_id(editor.runtime.doc, pid)
    assert blk2 is not None
    assert text_of_runs(blk2.runs).count("\N{OBJECT REPLACEMENT CHARACTER}") == 1
    st = style_of_char_at(blk2.runs, offset)
    assert st is not None and st.equation is not None
    assert st.equation.root.children == (MathIdent(text="w"),)
    assert st.equation.display is False, "the inline edit must keep display=False"
