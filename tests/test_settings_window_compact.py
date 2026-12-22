# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""SW-P-D-B3 regression: standalone Settings fits a portrait phone viewport."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QWidget,
)

from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.settings_window import SETTINGS_WINDOW_WIDTH


def _assert_horizontal_fit(window: QWidget, page: QWidget, controls: list[QWidget]) -> None:
    for control in controls:
        assert control.width() > 0 and control.height() > 0
        pos = control.mapTo(page, QPoint(0, 0))
        assert pos.x() >= 0, f"{control!r} starts outside page: x={pos.x()}"
        assert pos.x() + control.width() <= page.width() + 1, (
            f"{control!r} overflows page horizontally: "
            f"{pos.x()}+{control.width()} > {page.width()}"
        )
        win_pos = control.mapTo(window, QPoint(0, 0))
        assert win_pos.x() >= 0
        assert win_pos.x() + control.width() <= window.width() + 1, (
            f"{control!r} overflows window horizontally: "
            f"{win_pos.x()}+{control.width()} > {window.width()}"
        )


def test_settings_window_compact_phone(build: Any, qapp: Any) -> None:
    """Settings clamps to phone widths, stacks content and keeps every control reachable."""
    set_preference_store(MemoryPreferenceStore())
    editor = build(doc=doc_of("phone settings window"))
    try:
        ctl = editor._ribbon_ctl
        assert ctl is not None
        for width, height in ((360, 740), (412, 915)):
            editor.window.resize(width, height)
            editor.window.show()
            if hasattr(editor, "apply_responsive_layout"):
                editor.apply_responsive_layout(width, height, touch_sim=True)
            qapp.processEvents()
            ctl.open_settings()
            handle = ctl._settings_dlg
            assert handle is not None
            window = handle.window
            try:
                qapp.processEvents()
                assert window.width() <= width, (window.width(), width)
                assert window.width() <= min(SETTINGS_WINDOW_WIDTH, width)
                assert window.height() <= height, (window.height(), height)
                assert window._rail_scroll.isVisible() is False
                assert window._compact_strip.isVisible() is True

                # Footer and Done stay inside the window and focusable.
                footer_controls = [window.done_button]
                if window.shortcuts_button is not None:
                    footer_controls.append(window.shortcuts_button)
                for button in footer_controls:
                    assert button.isVisible()
                    assert button.focusPolicy() != Qt.FocusPolicy.NoFocus
                    pos = button.mapTo(window, QPoint(0, 0))
                    assert pos.x() >= 0 and pos.x() + button.width() <= window.width() + 1
                    assert pos.y() >= 0 and pos.y() + button.height() <= window.height() + 1

                # The compact category strip can scroll to every category.
                titles = [button.text() for button in window._nav_buttons]
                assert "Meshranium" in titles and "CLI & MCP" in titles
                assert len(window._compact_buttons) == len(titles)
                strip = window._compact_strip
                assert strip.horizontalScrollBarPolicy() == Qt.ScrollBarPolicy.ScrollBarAsNeeded
                strip_bar = strip.horizontalScrollBar()
                assert strip_bar.maximum() > 0, "compact category strip has no horizontal scroll"
                strip_bar.setValue(strip_bar.maximum())
                qapp.processEvents()
                last_pill = window._compact_buttons[-1]
                pill_pos = last_pill.mapTo(strip.viewport(), QPoint(0, 0))
                assert pill_pos.x() >= 0
                assert pill_pos.x() + last_pill.width() <= strip.viewport().width() + 1
                last_pill.click()
                qapp.processEvents()
                assert window._content.currentIndex() == len(titles) - 1

                for index, title in enumerate(titles):
                    window._select_group(index)
                    qapp.processEvents()
                    pill = window._compact_buttons[index]
                    assert pill.isChecked()
                    assert pill.focusPolicy() != Qt.FocusPolicy.NoFocus
                    # The selected pill is scrolled into view.
                    pill_pos = pill.mapTo(strip.viewport(), QPoint(0, 0))
                    assert pill_pos.x() + pill.width() > 0
                    assert pill_pos.x() < strip.viewport().width()

                    scroll = window._content.currentWidget()
                    assert isinstance(scroll, QScrollArea)
                    assert scroll.horizontalScrollBarPolicy() == (
                        Qt.ScrollBarPolicy.ScrollBarAlwaysOff
                    )
                    assert scroll.horizontalScrollBar().maximum() == 0
                    page = scroll.widget()
                    assert isinstance(page, QWidget)
                    assert page.width() <= scroll.viewport().width() + 1
                    assert scroll.verticalScrollBar().maximum() >= 0

                    controls: list[QWidget] = []
                    for child in page.findChildren(QWidget):
                        if not child.isVisibleTo(page):
                            continue
                        if isinstance(
                            child,
                            (
                                QPushButton,
                                QComboBox,
                                QLineEdit,
                                QCheckBox,
                                QPlainTextEdit,
                                QTableWidget,
                            ),
                        ):
                            controls.append(child)
                    _assert_horizontal_fit(window, page, controls)
                    for control in controls:
                        if not control.isEnabled():
                            continue
                        if (
                            isinstance(control, QPushButton)
                            and control.objectName() == "sw-set-seg-btn"
                        ):
                            continue  # roving tabindex: only the active segment focusable
                        assert control.focusPolicy() != Qt.FocusPolicy.NoFocus, (
                            f"{control!r} in {title!r} is not focusable"
                        )
                    for row in window.rows:
                        active_segments = [
                            button
                            for button in row.buttons
                            if button.property("active") is True
                        ]
                        assert len(active_segments) == 1
                        assert (
                            active_segments[0].focusPolicy() == Qt.FocusPolicy.StrongFocus
                        )

                    if title == "Meshranium":
                        panel = page.findChild(QWidget, "sw-meshranium-diagnostics")
                        assert panel is not None
                        assert (
                            panel.findChild(QPushButton, "sw-meshranium-advanced-toggle")
                            is None
                        )
                        for label in (
                            "Test Connection",
                            "Send Active Document",
                            "Enable for 5 Minutes",
                            "Turn Off Relay",
                        ):
                            button = next(
                                b for b in panel.findChildren(QPushButton) if b.text() == label
                            )
                            assert button.isVisible()
                            assert button.focusPolicy() != Qt.FocusPolicy.NoFocus
                            pos = button.mapTo(page, QPoint(0, 0))
                            assert pos.x() + button.width() <= page.width() + 1
                            scroll.ensureWidgetVisible(button, 8, 8)
                            qapp.processEvents()
                            view_pos = button.mapTo(scroll.viewport(), QPoint(0, 0))
                            assert view_pos.x() >= 0
                            assert view_pos.x() + button.width() <= scroll.viewport().width() + 1
                            assert view_pos.y() >= 0
                            assert view_pos.y() + button.height() <= scroll.viewport().height() + 1

                    if title == "CLI & MCP":
                        for name in ("sw-mcp-copy-btn", "sw-mcp-guide-btn"):
                            button = page.findChild(QPushButton, name)
                            assert button is not None
                            assert button.focusPolicy() != Qt.FocusPolicy.NoFocus
                            pos = button.mapTo(page, QPoint(0, 0))
                            assert pos.x() + button.width() <= page.width() + 1
                            scroll.ensureWidgetVisible(button, 8, 8)
                            qapp.processEvents()
                            view_pos = button.mapTo(scroll.viewport(), QPoint(0, 0))
                            assert view_pos.y() >= 0
                            assert view_pos.y() + button.height() <= scroll.viewport().height() + 1
                        table = page.findChild(QTableWidget, "sw-mcp-tools-table")
                        assert table is not None
                        table_pos = table.mapTo(page, QPoint(0, 0))
                        assert table_pos.x() + table.width() <= page.width() + 1
            finally:
                handle.close()
    finally:
        reset_preference_store()
