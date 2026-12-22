# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression for the table-grip hover: the controller fires
``container.set_cursor("col-resize"/"row-resize")`` right AFTER the guide
callback arms SizeHor/SizeVer on the same viewport.  The mapping would
miss both names and the ``shapes.get`` fallback reset the viewport to the
I-beam, so the resize cursor only appeared while the button was held (the
drag path is guarded from hover and never hit the fallback)."""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import Qt

from solidwriting.ui.main_window import _ViewContainer


class _Viewport:
    def __init__(self) -> None:
        self.cursor: Qt.CursorShape | None = None

    def setCursor(self, shape: Qt.CursorShape) -> None:  # noqa: N802 - Qt API
        self.cursor = shape


def _container() -> tuple[_ViewContainer, _Viewport]:
    viewport = _Viewport()
    container = _ViewContainer.__new__(_ViewContainer)
    container._app = SimpleNamespace(view=SimpleNamespace(viewport=lambda: viewport))
    container._cursor = ""
    return container, viewport


def test_col_resize_lands_on_the_horizontal_resize_cursor() -> None:
    container, viewport = _container()
    container.set_cursor("col-resize")
    assert viewport.cursor == Qt.CursorShape.SizeHorCursor


def test_row_resize_lands_on_the_vertical_resize_cursor() -> None:
    container, viewport = _container()
    container.set_cursor("row-resize")
    assert viewport.cursor == Qt.CursorShape.SizeVerCursor


def test_the_plain_text_fallback_still_wears_the_ibeam() -> None:
    container, viewport = _container()
    container.set_cursor("text")
    assert viewport.cursor == Qt.CursorShape.IBeamCursor


def test_the_pointer_alias_keeps_the_pointing_hand() -> None:
    container, viewport = _container()
    container.set_cursor("pointer")
    assert viewport.cursor == Qt.CursorShape.PointingHandCursor


def test_the_move_alias_lands_on_the_size_all_cursor() -> None:
    # The table move handle fires "move" from the hover chain AFTER the
    # corner callback armed SizeAll - the mapping must not wipe it back to the
    # I-beam, exactly like col-resize/row-resize above.
    container, viewport = _container()
    container.set_cursor("move")
    assert viewport.cursor == Qt.CursorShape.SizeAllCursor


def test_the_nwse_corner_alias_wears_the_back_diagonal() -> None:
    # The bottom-RIGHT corner drag (width + height) fires "nwse-resize" from
    # the hover chain: the "\" cursor, same guard as the resize names above.
    container, viewport = _container()
    container.set_cursor("nwse-resize")
    assert viewport.cursor == Qt.CursorShape.SizeBDiagCursor


def test_the_nesw_corner_alias_wears_the_forward_diagonal() -> None:
    # The bottom-LEFT corner drag (height only) fires "nesw-resize": the "/"
    # cursor, the mirror of the one above.
    container, viewport = _container()
    container.set_cursor("nesw-resize")
    assert viewport.cursor == Qt.CursorShape.SizeFDiagCursor