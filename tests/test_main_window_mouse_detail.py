# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression: host ``MouseEvent.detail`` pacing - a click selects the whole
paragraph, and a drag can select across paragraphs.

The tests below route REAL ``QMouseEvent`` payloads through
``EditorApp.eventFilter`` (the shipped path), with a fake clock patched over
``solidwriting.ui.main_window._now_ms`` so the 500 ms click window is deterministic.

Harness rules: session ``qapp`` (tests/conftest.py), offscreen platform, no
event loop, no ``-q`` overrides, no new skips."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest
from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import doc_of, send
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow
from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import insert_inline_equation
from solidwriting.input import PagePoint
from solidwriting.layout.geometry import caret_rect, object_rect, selection_rects
from solidwriting.model.document import (
    EquationBlock,
    Paragraph,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.position import DocPosition, DocSelection

#: Two short paragraphs - "hello brave world" gives an interior word to select
#: ("brave" starts at UTF-16 offset 6, ends at 11) and a second paragraph to
#: drag/shift into.
TEXT_1 = "hello brave world"
TEXT_2 = "second paragraph text"

_LEFT = Qt.MouseButton.LeftButton
_NO_BTN = Qt.MouseButton.NoButton


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


class _Clock:
    """A deterministic ``Date.now`` - 40 ms per read, always inside the
    500 ms ``CLICK_DETAIL_WINDOW_MS`` (unless a test widens the gap)."""

    def __init__(self, start: int = 100_000, step: int = 40) -> None:
        self.now = start
        self.step = step

    def __call__(self) -> int:
        self.now += self.step
        return self.now


@pytest.fixture()
def clock(monkeypatch: pytest.MonkeyPatch) -> _Clock:
    """Pin ``mouse_event``'s host clock (the click-window source of truth)."""
    fake = _Clock()
    monkeypatch.setattr("solidwriting.ui.main_window._now_ms", fake)
    return fake


def _client_of(editor: Any, block_id: str, offset: int) -> tuple[float, float]:
    """Viewport-local px of a doc position - what a user would click on.

    ``caret_rect`` → ``PaintLayer.caret_to_container`` (the same mapping the
    probe that found the bug used: clicking the result lands on ``offset``).
    """
    rect = caret_rect(
        editor.tree, DocPosition(block_id=block_id, offset=offset), None
    )
    assert rect is not None, f"no caret rect for {block_id}:{offset}"
    left, top = editor.view.layer.caret_to_container(rect)
    return (left, top)


def _qmouse(
    etype: QEvent.Type,
    x: float,
    y: float,
    *,
    button: Qt.MouseButton = _NO_BTN,
    buttons: Qt.MouseButton = _NO_BTN,
    mods: Qt.KeyboardModifier = Qt.KeyboardModifier.NoModifier,
) -> QMouseEvent:
    return QMouseEvent(etype, QPointF(x, y), QPointF(x, y), button, buttons, mods)


def _record_kinds(editor: Any) -> list[tuple[str, int]]:
    """Wrap ``mouse_event`` to capture ``(kind, detail)`` as it is built."""
    calls: list[tuple[str, int]] = []
    original = editor.mouse_event

    def recording(kind: str, x: float, y: float, **kwargs: Any) -> Any:
        event = original(kind, x, y, **kwargs)
        calls.append((kind, event.detail))
        return event

    editor.mouse_event = recording  # type: ignore[method-assign]
    return calls


def _selection(editor: Any):
    sel = editor.runtime.selection
    assert sel is not None, "the click placed no selection"
    return sel


def _pos(block_id: str, offset: int) -> DocPosition:
    return DocPosition(block_id=block_id, offset=offset)


def _send_equation_double_click(editor: Any, x: float, y: float) -> None:
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x, y, button=_LEFT, buttons=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, button=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonDblClick, x, y, button=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, button=_LEFT))


# ---------------------------------------------------------------------------
# Detail pacing through the shipped route
# ---------------------------------------------------------------------------


def test_a_mouse_double_click_on_nested_display_equation_enters_math_caret(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A nested display equation enters its in-place math editor on double-click."""
    equation = MathEquation(
        root=MathRow(children=(MathIdent(text="x"),)), display=True
    )
    nested = EquationBlock(id="eq-cell", revision=0, equation=equation)
    table = TableBlock(
        id="table-with-equation",
        revision=0,
        rows=(
            TableRow(
                cells=(TableCell(id="cell-with-equation", blocks=(nested,)),)
            ),
        ),
    )
    base = doc_of(TEXT_1)
    editor = build(doc=replace(base, blocks=(*base.blocks, table)))
    rect = object_rect(editor.tree, nested.id)
    assert rect is not None
    point = PagePoint(
        page_index=rect.page_index,
        x=rect.x + rect.width / 2,
        y=rect.y + rect.height / 2,
        inside=True,
    )
    monkeypatch.setattr(editor, "_client_to_page", lambda _x, _y: point)
    mouse_calls = _record_kinds(editor)
    controller = editor.ribbon_controller
    assert controller is not None

    _send_equation_double_click(editor, 20.0, 20.0)

    assert mouse_calls == [("down", 1), ("up", 1)]
    session = editor._math_edit_session
    assert session is not None
    assert session.block_id == nested.id
    assert editor.view.layer._caret is not None
    assert controller._equation_dlg is None


def test_a_mouse_double_click_on_inline_equation_enters_math_caret(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A double-click on an inline U+FFFC enters its in-place math editor."""
    editor = build(doc=doc_of(TEXT_1))
    equation = MathEquation(
        root=MathRow(children=(MathIdent(text="y"),)), display=False
    )
    editor.set_selection(
        DocSelection(anchor=_pos("p0", 5), focus=_pos("p0", 5))
    )
    editor.runtime.dispatch(insert_inline_equation(equation))
    paragraph = editor.runtime.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    text = "".join(run.text for run in paragraph.runs)
    assert "\uFFFC" in text
    offset = text.index("\uFFFC")
    c0 = caret_rect(editor.tree, _pos(paragraph.id, offset))
    c1 = caret_rect(editor.tree, _pos(paragraph.id, offset + 1))
    assert c0 is not None and c1 is not None
    point = PagePoint(
        page_index=c0.page_index,
        x=(c0.x + c1.x) / 2,
        y=c0.y + c0.height / 2,
        inside=True,
    )
    monkeypatch.setattr(editor, "_client_to_page", lambda _x, _y: point)
    mouse_calls = _record_kinds(editor)
    controller = editor.ribbon_controller
    assert controller is not None

    _send_equation_double_click(editor, 20.0, 20.0)

    assert mouse_calls == [("down", 1), ("up", 1)]
    session = editor._math_edit_session
    assert session is not None
    assert session.block_id == paragraph.id
    assert session.inline_offset == offset
    assert editor.view.layer._caret is not None
    assert controller._equation_dlg is None


def test_a_hover_before_the_press_leaves_a_collapsed_caret_mid_paragraph(
    build: Any, clock: _Clock
) -> None:
    """A stationary hover must not inflate the click - the caret lands where
    the user clicked."""
    editor = build(doc=doc_of(TEXT_1))
    calls = _record_kinds(editor)
    x, y = _client_of(editor, "p0", 8)  # inside "brave"
    send(editor, _qmouse(QEvent.Type.MouseMove, x, y))  # hover: no buttons
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x, y, button=_LEFT, buttons=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, button=_LEFT))

    assert calls == [("hover", 0), ("down", 1), ("up", 1)]
    sel = _selection(editor)
    assert sel.anchor == _pos("p0", 8)
    assert sel.focus == _pos("p0", 8)


def test_press_release_press_reports_two_not_three(build: Any, clock: _Clock) -> None:
    """The click-pacing mechanism itself: press→release→press at the same point is a
    DOUBLE click (detail 2 → word), never a triple (detail 3 → paragraph)."""
    editor = build(doc=doc_of(TEXT_1))
    calls = _record_kinds(editor)
    x, y = _client_of(editor, "p0", 8)
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x, y, button=_LEFT, buttons=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, button=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x, y, button=_LEFT, buttons=_LEFT))

    # The RELEASE reported the press's count and never advanced it.
    assert calls == [("down", 1), ("up", 1), ("down", 2)]

    sel = _selection(editor)
    # OOXML selection (anchor != focus), NOT the paragraph (0..len) and NOT a
    # collapsed caret (which would mean detail 1 - the click window missed).
    assert sel.anchor.offset != 0, "detail 3 selected the whole paragraph"
    assert sel.focus.offset < len(TEXT_1), "detail 3 selected the whole paragraph"
    assert sel.anchor != sel.focus, "detail 1 placed a caret — the window missed"


def test_a_qt_double_click_route_selects_the_word(build: Any, clock: _Clock) -> None:
    """Qt substitutes ``MouseButtonDblClick`` for the second press.

    A real double-click therefore reports detail 1, then detail 2.
    """
    editor = build(doc=doc_of(TEXT_1))
    calls = _record_kinds(editor)
    x, y = _client_of(editor, "p0", 8)
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x, y, button=_LEFT, buttons=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, button=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonDblClick, x, y, button=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, button=_LEFT))

    downs = [detail for kind, detail in calls if kind == "down"]
    assert downs == [1, 2]
    sel = _selection(editor)
    assert sel.anchor != sel.focus, "a double click selects the word, not a caret"
    assert sel.anchor.offset != 0, "detail 3 selected the whole paragraph"


def test_a_host_paced_triple_click_selects_the_whole_paragraph(
    build: Any, clock: _Clock
) -> None:
    """The controller-level twin
    (``test_input_selection_controller.py::
    test_triple_click_selects_the_whole_paragraph_counting_utf16_units``) hands
    the controller a hand-built ``detail=3``; nothing pinned that the HOST
    reaches 3 through ``eventFilter`` with Qt's ``MouseButtonDblClick``
    substitution in the loop - the pacing fix (only ``kind == "down"`` advances)
    could have regressed the count the other way and this is the guard."""
    editor = build(doc=doc_of(TEXT_1))
    calls = _record_kinds(editor)
    x, y = _client_of(editor, "p0", 8)
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x, y, button=_LEFT, buttons=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, button=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonDblClick, x, y, button=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, button=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x, y, button=_LEFT, buttons=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x, y, button=_LEFT))

    downs = [detail for kind, detail in calls if kind == "down"]
    assert downs == [1, 2, 3], f"the host paced {downs}, not 1/2/3"
    sel = _selection(editor)
    assert sel.anchor == _pos("p0", 0), "triple-click starts the paragraph"
    assert sel.focus == _pos("p0", u16_len(TEXT_1)), "…and ends at its UTF-16 end"


def test_hover_move_and_leave_report_detail_zero(build: Any, clock: _Clock) -> None:
    """Mouse-event detail semantics per kind: 0 for hover/move/leave, the paired
    press's count for release - and the count survives them all.

    Pre-fix ``up``/``leave`` themselves advanced the counter, so the press
    after them reported 3 (triple) instead of 2 (double).
    """
    editor = build(doc=doc_of(TEXT_1))
    assert editor.mouse_event("hover", 10.0, 10.0).detail == 0
    assert editor.mouse_event("move", 11.0, 10.0).detail == 0
    assert editor.mouse_event("down", 12.0, 10.0).detail == 1
    assert editor.mouse_event("up", 12.0, 10.0).detail == 1  # the press's count
    assert editor.mouse_event("leave", 12.0, 10.0).detail == 0
    # None of the above reset or inflated the window: this is click #2.
    assert editor.mouse_event("down", 13.0, 10.0).detail == 2


# ---------------------------------------------------------------------------
# Dragging across paragraphs after ordinary mouse traffic
# ---------------------------------------------------------------------------


def test_a_drag_from_a_hovered_paragraph_selects_across_paragraphs(
    build: Any, clock: _Clock
) -> None:
    """Press in p0, drag into p1: the anchor is the PRESS point and the focus
    lands in the second paragraph."""
    editor = build(doc=doc_of(TEXT_1, TEXT_2))
    x0, y0 = _client_of(editor, "p0", 8)  # inside "brave"
    x1, y1 = _client_of(editor, "p1", 3)
    send(editor, _qmouse(QEvent.Type.MouseMove, x0, y0))  # hover first (the click-pacing cause)
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x0, y0, button=_LEFT, buttons=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseMove, x1, y1, buttons=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x1, y1, button=_LEFT))

    sel = _selection(editor)
    assert sel.anchor == _pos("p0", 8), "the press point must stay the anchor"
    assert sel.focus.block_id == "p1", "the drag must reach the second paragraph"
    assert sel.focus == _pos("p1", 3)
    rects = selection_rects(editor.tree, sel, None)
    assert len(rects) >= 2, "a cross-paragraph selection paints one rect per line"


def test_a_shift_click_extends_the_caret_across_paragraphs(build: Any, clock: _Clock) -> None:
    """A shift click extends the caret across paragraphs."""
    editor = build(doc=doc_of(TEXT_1, TEXT_2))
    x0, y0 = _client_of(editor, "p0", 5)
    x1, y1 = _client_of(editor, "p1", 4)
    send(editor, _qmouse(QEvent.Type.MouseButtonPress, x0, y0, button=_LEFT, buttons=_LEFT))
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x0, y0, button=_LEFT))
    send(
        editor,
        _qmouse(
            QEvent.Type.MouseButtonPress, x1, y1, button=_LEFT, buttons=_LEFT,
            mods=Qt.KeyboardModifier.ShiftModifier,
        ),
    )
    send(editor, _qmouse(QEvent.Type.MouseButtonRelease, x1, y1, button=_LEFT))

    sel = _selection(editor)
    assert sel.anchor == _pos("p0", 5), "shift+click must extend, not re-anchor"
    assert sel.focus == _pos("p1", 4)
    rects = selection_rects(editor.tree, sel, None)
    assert len(rects) >= 2, "the extended selection crosses the paragraph break"
