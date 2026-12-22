# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression: viewport ``Leave`` routing (Qt bare ``QEvent`` vs synthesized ``QMouseEvent``).

Real-session bug this pins (first interactive run of ``run_editor.py``)::
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)
from solidwriting.ui.main_window import mount_editor
from solidwriting.ui.surface_manager import has_open_surface

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


@pytest.fixture()
def build(qapp: Any) -> Iterator[Any]:
    """Mount one real shell and tear it down (``EditorApp.destroy`` is idempotent)."""
    document = Document(
        section=SECTION,
        blocks=(
            Paragraph(id="p0", revision=0, runs=(Run(text="hello world", style=CHAR),), style=PARA),
        ),
    )
    editor = mount_editor(document)
    yield editor
    editor.destroy()
    assert not has_open_surface(), "a test leaked an open managed surface"


def _move_event(x: float, y: float) -> QMouseEvent:
    """A viewport-local move, the way the suite synthesizes mouse traffic."""
    return QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(x, y),
        QPointF(x, y),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )


def test_a_bare_qevent_leave_reaches_the_router_without_raising(build: Any) -> None:
    """The real Qt ``Leave`` payload must not raise through ``eventFilter``.

    Pre-fix this exact call raised ``AttributeError: 'QEvent' object has no
    attribute 'position'`` (the router cast to ``QMouseEvent`` first); the
    traceback surfaced once per mouse exit as
    ``Error calling Python override of QObject::eventFilter()``.
    """
    editor = build
    viewport = editor.view.viewport()
    assert viewport is editor._viewport, "the filter is installed on view.viewport()"
    # the pre-fix line, verbatim in spirit: eventFilter -> _route_mouse(Leave)
    assert editor.eventFilter(viewport, QEvent(QEvent.Type.Leave)) is False


def test_the_leave_falls_back_to_the_last_seen_position(build: Any) -> None:
    """Bare ``Leave`` routes ``kind="leave"`` with the last move coordinates."""
    editor = build
    calls: list[tuple[str, float, float]] = []
    original = editor.mouse_event

    def recording(kind: str, x: float, y: float, **kwargs: Any) -> Any:
        calls.append((kind, x, y))
        return original(kind, x, y, **kwargs)

    editor.mouse_event = recording  # type: ignore[method-assign]

    viewport = editor.view.viewport()
    assert editor.eventFilter(viewport, _move_event(123.0, 45.0)) is False
    assert editor._last_mouse == (123.0, 45.0)

    assert editor.eventFilter(viewport, QEvent(QEvent.Type.Leave)) is False
    assert calls[-1] == ("leave", 123.0, 45.0)


def test_a_synthesized_qmouseevent_leave_still_routes(build: Any) -> None:
    """The suite's historical ``QMouseEvent``-Leave keeps working (no behavior cut).

    ``_route_mouse`` branches on ``event.type()`` BEFORE touching the payload,
    so a Leave delivered as either bare ``QEvent`` or ``QMouseEvent`` follows
    the same coordinate-free path - this pins that the fix did not special-case
    only the bare variant.
    """
    editor = build
    calls: list[str] = []
    original = editor.mouse_event

    def recording(kind: str, x: float, y: float, **kwargs: Any) -> Any:
        calls.append(kind)
        return original(kind, x, y, **kwargs)

    editor.mouse_event = recording  # type: ignore[method-assign]

    leave = QMouseEvent(
        QEvent.Type.Leave,
        QPointF(7.0, 9.0),
        QPointF(7.0, 9.0),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    viewport = editor.view.viewport()
    assert editor.eventFilter(viewport, leave) is False
    assert calls == ["leave"]
