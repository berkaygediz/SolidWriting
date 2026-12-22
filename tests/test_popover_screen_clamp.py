# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for multi-screen popover placement and scrollable link dialogs."""

from __future__ import annotations

from typing import Any

import pytest
from e2e_helpers import build as build
from PySide6.QtCore import QPoint, QRect
from PySide6.QtWidgets import QApplication, QLabel, QScrollArea, QWidget

MARGIN = 6


class _FakeScreen:
    def __init__(self, geometry: QRect) -> None:
        self._geometry = QRect(geometry)

    def availableGeometry(self) -> QRect:  # noqa: N802 - Qt API
        return QRect(self._geometry)


def _within(rect: QRect, available: QRect) -> bool:
    inner = available.adjusted(MARGIN, MARGIN, -MARGIN, -MARGIN)
    return (
        rect.left() >= inner.left()
        and rect.top() >= inner.top()
        and rect.right() <= inner.right()
        and rect.bottom() <= inner.bottom()
    )


def _close(editor: Any, qapp: Any) -> None:
    editor._ribbon_ctl.close_pop()
    for _ in range(3):
        qapp.processEvents()


def test_popover_uses_screen_at_anchor_and_clamps_to_secondary_screen(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    primary = _FakeScreen(QRect(0, 0, 800, 800))
    secondary = _FakeScreen(QRect(1200, 100, 640, 480))
    calls: list[QPoint] = []

    monkeypatch.setattr(QApplication, "primaryScreen", staticmethod(lambda: primary))

    def screen_at(point: QPoint) -> Any:
        calls.append(QPoint(point))
        return secondary if point.x() >= 1200 else primary

    monkeypatch.setattr(QApplication, "screenAt", staticmethod(screen_at))
    editor = build()
    anchor = QRect(1200 + 590, 100 + 430, 40, 30)
    content = QLabel("Popover")
    content.setFixedSize(220, 160)

    try:
        pop = editor._ribbon_ctl.open_pop(anchor, content)
        qapp.processEvents()
        geo = pop.geometry()

        assert calls and calls[0] == anchor.center()
        assert secondary.availableGeometry().contains(geo)
        assert _within(geo, secondary.availableGeometry())
        assert geo.left() >= 1200  # never clamped to the primary screen
        assert geo.bottom() < anchor.top()  # flipped above near the bottom edge
    finally:
        _close(editor, qapp)


def test_popover_near_top_left_and_right_edges_stays_onscreen(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    primary = _FakeScreen(QRect(0, 0, 800, 600))
    monkeypatch.setattr(QApplication, "primaryScreen", staticmethod(lambda: primary))
    monkeypatch.setattr(QApplication, "screenAt", staticmethod(lambda _point: primary))
    editor = build()

    for anchor in (QRect(0, 0, 50, 24), QRect(760, 0, 40, 24)):
        content = QLabel("Edge popover")
        content.setFixedSize(180, 100)
        try:
            pop = editor._ribbon_ctl.open_pop(anchor, content)
            qapp.processEvents()
            geo = pop.geometry()
            assert _within(geo, primary.availableGeometry())
            assert geo.top() >= anchor.bottom()  # below the ribbon anchor
        finally:
            _close(editor, qapp)


def test_popover_falls_back_to_primary_screen_when_screen_at_misses(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    primary = _FakeScreen(QRect(0, 0, 800, 600))
    calls: list[QPoint] = []

    def screen_at(point: QPoint) -> Any:
        calls.append(QPoint(point))
        return None

    monkeypatch.setattr(QApplication, "primaryScreen", staticmethod(lambda: primary))
    monkeypatch.setattr(QApplication, "screenAt", staticmethod(screen_at))
    editor = build()
    anchor = QRect(740, 540, 40, 30)
    content = QLabel("Fallback")
    content.setFixedSize(200, 180)

    try:
        pop = editor._ribbon_ctl.open_pop(anchor, content)
        qapp.processEvents()
        geo = pop.geometry()
        assert calls and calls[0] == anchor.center()
        assert _within(geo, primary.availableGeometry())
    finally:
        _close(editor, qapp)


def test_popover_tall_content_fits_and_scrolls_on_short_screen(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    screen = _FakeScreen(QRect(0, 0, 640, 360))
    monkeypatch.setattr(QApplication, "primaryScreen", staticmethod(lambda: screen))
    monkeypatch.setattr(QApplication, "screenAt", staticmethod(lambda _point: screen))
    editor = build()
    anchor = QRect(300, 160, 40, 30)
    content = QWidget()
    content.setFixedSize(500, 1200)

    try:
        pop = editor._ribbon_ctl.open_pop(anchor, content)
        for _ in range(3):
            qapp.processEvents()
        geo = pop.geometry()
        assert _within(geo, screen.availableGeometry())
        assert pop.height() <= screen.availableGeometry().height() - 2 * MARGIN
        assert pop.width() <= screen.availableGeometry().width() - 2 * MARGIN
        scroll = pop.findChild(QScrollArea)
        assert scroll is not None
        assert scroll.verticalScrollBar().maximum() > 0
    finally:
        _close(editor, qapp)


def test_link_dialog_fits_and_scrolls_on_short_screen(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    screen = _FakeScreen(QRect(0, 0, 420, 180))
    monkeypatch.setattr(QApplication, "primaryScreen", staticmethod(lambda: screen))
    monkeypatch.setattr(QApplication, "screenAt", staticmethod(lambda _point: screen))
    editor = build()

    try:
        editor.open_link_dialog("#intro")
        for _ in range(3):
            qapp.processEvents()
        pop = editor._ribbon_ctl.active_pop
        assert pop is not None
        geo = pop.geometry()
        assert _within(geo, screen.availableGeometry())
        scroll = pop.findChild(QScrollArea)
        assert scroll is not None
        assert scroll.verticalScrollBar().maximum() > 0
    finally:
        _close(editor, qapp)
