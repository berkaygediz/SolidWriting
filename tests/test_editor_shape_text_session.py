# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""``_shape_has_text`` / ``_enter_shape_text`` / ``set_primary_object`` are the
state machine behind the click the controller sends through
``deps.enter_shape_text``: WHICH shapes may open a session, WHAT the app flags
when one opens, and WHAT a different object selection does to it."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from PySide6.QtCore import QObject

from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.geometry import ShapeScope
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.main_window import EditorApp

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


def para(block_id: str, text: str) -> Paragraph:
    """A one-run body paragraph (the ``tests/test_input_selection_controller.py`` shape)."""
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def shape(block_id: str, text: tuple[Paragraph, ...] | None) -> ShapeBlock:
    """A top-level shape, with or without a text box body."""
    return ShapeBlock(
        id=block_id,
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=200,
        height_px=80,
        align="left",
        text=ShapeTextBody(blocks=text) if text is not None else None,
    )


def blocks() -> tuple[Any, ...]:
    """``p0`` body, ``shp1`` with a box body, ``shp2`` without one, and a table
    whose cell holds ``cellbox`` - the cell-nested shape Enter must refuse."""
    cell_shape = shape("cellbox", (para("cellboxpar", "boxed"),))
    table = TableBlock(
        id="tbl",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(id="c0", blocks=(para("cellp", "cell"), cell_shape)),
                )
            ),
        ),
    )
    return (
        para("p0", "hello world"),
        shape("shp1", (para("boxp", "in shape"),)),
        shape("shp2", None),
        table,
    )


class _View(QObject):
    """Stand-in for the ``PaintView``: a QObject (so ``announce_politely``
    accepts it) whose ``viewport().setFocus()`` records the focus hand-off."""

    def __init__(self) -> None:
        super().__init__()
        self.focus_calls = 0

    def viewport(self) -> _View:
        return self

    def setFocus(self) -> None:
        self.focus_calls += 1


def _app() -> tuple[Any, list[tuple[str, Any, Any]], Any]:
    """A bare ``EditorApp`` (no ``__init__`` - no widgets are touched by the
    methods under test) with a recording seam log: each shadow appends
    ``(seam_name, _active_shape_text_at_that_moment, detail)``."""
    doc = Document(section=SECTION, blocks=blocks())
    app = EditorApp.__new__(EditorApp)
    log: list[tuple[str, Any, Any]] = []

    def note(seam: str, detail: Any = None) -> None:
        log.append((seam, app._active_shape_text, detail))

    app.runtime = SimpleNamespace(  # type: ignore[attr-defined]
        doc=doc,
        mode="edit",
        selection=None,
        cell_selection=None,
        pending_style=None,
        state=lambda: SimpleNamespace(selection=None, cell_selection=None),
        dispatch=lambda command: note("dispatch", command),
    )
    app.readonly = False
    app.tree = create_layout_engine().layout(doc)
    app.object_frame = SimpleNamespace(is_cropping=lambda: False)
    app._selected_object = None
    app._active_shape_text = None
    app._co_selected = []
    view = _View()
    app.view = view
    # --- recording shadows for the chrome-only seams (module docstring) ------
    app._seam_refresh_selection_visuals = lambda state: note(  # type: ignore[method-assign]
        "refresh_selection_visuals"
    )
    app._seam_mirror_sync = lambda state: note("mirror_sync")  # type: ignore[method-assign]
    app._seam_notify_change = lambda: note("notify_change")  # type: ignore[method-assign]
    app._seam_on_selection_change = lambda sel: note(  # type: ignore[method-assign]
        "on_selection_change", sel
    )
    app.refresh_object_frame = lambda: note("refresh_object_frame")  # type: ignore[method-assign]
    app.notify_change = lambda: note("notify_change_public")  # type: ignore[method-assign]
    app.refresh_multi_select_overlay = lambda: note("multi_select_overlay")  # type: ignore[method-assign]
    return app, log, view


# ---------------------------------------------------------------------------


def test_shape_has_text_is_true_only_for_a_top_level_shape_that_has_a_body():
    """Shape has text is true only for a top level shape that has a body."""
    app, _, _ = _app()
    assert app._shape_has_text("shp1") is True
    assert app._shape_has_text("shp2") is False  # a shape with no text box
    assert app._shape_has_text("cellbox") is False  # cell-nested
    assert app._shape_has_text("p0") is False  # not a shape at all
    # The box's paragraphs are what the session navigates (getShapeTextParagraphs).
    assert [p.id for p in app._shape_text_paragraphs("shp1")] == ["boxp"]
    assert app._shape_text_paragraphs("shp2") == ()


def test_enter_shape_text_refuses_view_mode():
    """View-only is read-only: no session, no selection change, no focus."""
    app, log, view = _app()
    app.runtime.mode = "view"
    assert app._enter_shape_text("shp1", DocPosition(block_id="boxp", offset=0)) is False
    assert app._active_shape_text is None
    assert app.runtime.selection is None
    assert [entry for entry in log if entry[0] == "on_selection_change"] == []
    assert view.focus_calls == 0


def test_enter_shape_text_refuses_a_shape_without_an_editable_body():
    """In edit mode the body gate still refuses (no box body / cell-nested)."""
    app, _, view = _app()
    assert app._enter_shape_text("shp2", DocPosition(block_id="boxp", offset=0)) is False
    assert app._enter_shape_text("cellbox", DocPosition(block_id="cellboxpar", offset=0)) is False
    assert app._active_shape_text is None
    assert app.runtime.selection is None
    assert view.focus_calls == 0


def test_enter_shape_text_leaves_object_mode_flags_the_box_then_drops_the_caret():
    """Enter shape text leaves object mode flags the box then drops the caret."""
    app, log, view = _app()
    app._selected_object = "shp2"  # some object IS selected when we enter
    target = DocPosition(block_id="boxp", offset=2)
    assert app._enter_shape_text("shp1", target) is True
    assert app._active_shape_text == "shp1"
    assert app._selected_object is None  # select_object(None) really ran
    # REAL set_selection ran: the runtime now carries the collapsed caret.
    assert app.runtime.selection == DocSelection(anchor=target, focus=target)
    assert view.focus_calls == 1
    # ORDER: the frame teardown happens while NO box is active (object mode is
    # dropped first) ...
    assert ("refresh_object_frame", None, None) in log
    # ... and by the time set_selection notifies, the box is already flagged -

    assert ("on_selection_change", "shp1", DocSelection(anchor=target, focus=target)) in log


def test_selecting_a_different_object_drops_the_active_shape_text_session():
    """Selecting a different object drops the active shape text session."""
    app, log, _ = _app()
    app._active_shape_text = "shp1"
    app._selected_object = "shp1"
    app.runtime.selection = DocSelection(
        anchor=DocPosition(block_id="boxp", offset=0),
        focus=DocPosition(block_id="boxp", offset=3),
    )
    app.set_primary_object("shp2")
    assert app._active_shape_text is None
    assert app._selected_object == "shp2"
    assert app.runtime.selection is None
    # The chrome refreshed only AFTER the session was dropped.
    assert ("refresh_object_frame", None, None) in log
    # No selection notification survives: the text selection is gone, not moved.
    assert [entry for entry in log if entry[0] == "on_selection_change"] == []


def test_selecting_the_very_same_shape_keeps_the_active_shape_text_session():
    """Selecting the very same shape keeps the active shape text session."""
    app, log, _ = _app()
    app._active_shape_text = "shp1"
    app._selected_object = "shp1"
    app.set_primary_object("shp1")
    assert app._active_shape_text == "shp1"
    assert app._selected_object == "shp1"
    # The same-id path only re-pins the frame - with the session still live.
    assert ("refresh_object_frame", "shp1", None) in log


def test_shape_scope_is_none_outside_a_session_and_pins_the_box_page_inside():
    """Shape scope is none outside a session and pins the box page inside."""
    app, _, _ = _app()
    assert app._shape_scope() is None
    app._active_shape_text = "shp1"
    assert app._shape_scope() == ShapeScope(shape="shp1", page_index=0)