# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Paket 1: shell bugs, Light theme, docked panes, Read Mode, zoom."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model.document import Document
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import iter_paragraphs, text_of_runs
from solidwriting.ui.command_palette import PaletteCommand, show_command_palette
from solidwriting.ui.dialog_shell import _viewport_bounds
from solidwriting.ui.main_window import PANE_WIDTHS, ViewOptions, mount_editor


def _doc_of(*texts: str) -> Document:
    builder = DocumentBuilder.create()
    for text in texts:
        builder.paragraph(text)
    return builder.build()


def _doc_text(doc: Document) -> str:
    return "\n".join(text_of_runs(p.runs) for p in iter_paragraphs(doc))


@pytest.fixture()
def build(qapp: QApplication) -> Iterator[Callable[..., Any]]:
    created: list[Any] = []

    def factory(doc: Document | None = None, **kwargs: Any) -> Any:
        kwargs.setdefault("view", ViewOptions(zoom=1.0))
        kwargs.setdefault("ribbon", True)
        ed = mount_editor(doc if doc is not None else _doc_of("Hello world"), **kwargs)
        created.append(ed)
        return ed

    yield factory
    for ed in reversed(created):
        ed.destroy()
    qapp.processEvents()


def test_focus_view_and_print_layout_buttons_never_compound_zoom(
    build: Any, qapp: QApplication
) -> None:
    ed = build()
    ed.window.resize(1200, 800)
    ed.window.show()
    qapp.processEvents()
    ed.set_zoom(1.0)
    qapp.processEvents()

    for _ in range(6):
        QTest.mouseClick(ed.focus_view_btn, Qt.MouseButton.LeftButton)
        qapp.processEvents()
    assert ed.view.layer.get_zoom() == pytest.approx(1.0, abs=0.01)

    for _ in range(4):
        QTest.mouseClick(ed.print_layout_btn, Qt.MouseButton.LeftButton)
        qapp.processEvents()
    assert ed.view.layer.get_zoom() == pytest.approx(1.0, abs=0.01)


def test_escape_key_never_inserts_control_glyph_into_document(
    build: Any, qapp: QApplication
) -> None:
    ed = build(_doc_of("Alpha"))
    p0 = ed.runtime.doc.blocks[0]
    ed.set_selection(
        DocSelection(
            anchor=DocPosition(block_id=p0.id, offset=5),
            focus=DocPosition(block_id=p0.id, offset=5),
        )
    )
    for _ in range(5):
        ev = QKeyEvent(
            QEvent.Type.KeyPress,
            int(Qt.Key.Key_Escape),
            Qt.KeyboardModifier.NoModifier,
            "\x1b",
            False,
            1,
        )
        ed.handle_key_press(ev)
        qapp.processEvents()
    assert _doc_text(ed.runtime.doc) == "Alpha"
    assert "\x1b" not in _doc_text(ed.runtime.doc)


def test_inspector_repeated_toggles_keep_exact_width_without_shrinking(
    build: Any, qapp: QApplication
) -> None:
    ed = build()
    ed.window.resize(1280, 800)
    ed.window.show()
    qapp.processEvents()

    expected_w = PANE_WIDTHS["inspector"][0]
    for _ in range(16):
        ed.set_inspector_open(True)
        qapp.processEvents()
        assert ed._pane_target_widths["inspector"] == expected_w
        assert ed.inspector.width() >= expected_w - 4
        ed.set_inspector_open(False)
        qapp.processEvents()


def test_mouse_move_without_left_button_clears_stale_drag_state(
    build: Any, qapp: QApplication
) -> None:
    ed = build(_doc_of("First word second word third word"))
    ed.window.resize(1000, 700)
    ed.window.show()
    qapp.processEvents()

    ed._dragging = True
    move = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(180.0, 140.0),
        QPointF(180.0, 140.0),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    ed._route_mouse(move)
    assert ed._dragging is False
    assert ed.selection._drag is None


def test_read_mode_exits_cleanly_on_close_document_and_styles_light_theme(
    build: Any, qapp: QApplication
) -> None:
    ed = build(_doc_of("Read mode body"))
    ed.window.resize(1000, 700)
    ed.window.show()
    qapp.processEvents()
    ed.set_theme("light")
    assert ed.toggle_read_mode(True) is True
    qapp.processEvents()
    bar = ed._reading_mode_bar
    assert bar is not None and bar.isVisible()
    assert "QComboBox" in bar.styleSheet()
    assert "sw-read-exit" in bar.styleSheet()
    assert bar._exit_btn.cursor().shape() == Qt.CursorShape.PointingHandCursor

    ed.close_document()
    qapp.processEvents()
    assert ed._read_mode_active is False
    assert bar.isHidden()


def test_markdown_source_and_a11y_dock_on_desktop_and_use_icon_close(
    build: Any, qapp: QApplication
) -> None:
    ed = build(_doc_of("Heading text"))
    ed.window.resize(1280, 800)
    ed.window.show()
    qapp.processEvents()
    ed.apply_responsive_layout(1280, 800, touch_sim=False)
    qapp.processEvents()

    md = ed.toggle_markdown_source(True)
    a11y = ed.open_accessibility_checker()
    qapp.processEvents()

    assert not ed.markdown_dock.isHidden()
    assert md.parentWidget() is ed.markdown_dock.widget()
    assert md._close_btn.text() == ""
    assert not md._close_btn.icon().isNull()

    assert not ed.a11y_dock.isHidden()
    assert a11y.parentWidget() is ed.a11y_dock.widget()
    assert a11y._close_btn.text() == ""
    assert not a11y._close_btn.icon().isNull()

    md._close_btn.click()
    a11y._close_btn.click()
    qapp.processEvents()
    assert ed.markdown_dock.isHidden()
    assert ed.a11y_dock.isHidden()


def test_command_palette_bounds_to_main_window_on_desktop(
    build: Any, qapp: QApplication
) -> None:
    ed = build()
    ed.window.setGeometry(120, 90, 980, 680)
    ed.window.show()
    qapp.processEvents()

    bx, by, bw, bh = _viewport_bounds(None)
    assert bw <= ed.window.width()
    assert bh <= ed.window.height()
    assert bx >= ed.window.x()
    assert by >= ed.window.y()

    handle = show_command_palette(
        commands=(PaletteCommand(id="save", label="Save", run=lambda: None),),
        theme="light",
    )
    try:
        assert handle.dialog.width() == bw
        assert handle.dialog.height() == bh
        assert handle.dialog.x() == bx
        assert handle.dialog.y() == by
    finally:
        handle.close()


def test_rapid_zoom_multipage_virtual_geometry_accounts_for_column_offset(
    build: Any, qapp: QApplication
) -> None:
    builder = DocumentBuilder.create()
    for i in range(4):
        builder.paragraph(f"Page {i + 1} content")
        if i < 3:
            builder.page_break()
    ed = build(builder.build())
    ed.window.resize(1400, 900)
    ed.window.show()
    qapp.processEvents()

    ed.set_page_layout_mode("multiple", restore_zoom=False)
    ed.set_zoom(0.5)
    qapp.processEvents()

    left0, _ = ed._virtual_zoom_page_geometry(0, 0.5)
    left1, _ = ed._virtual_zoom_page_geometry(1, 0.5)
    p0_w = ed.view.layer.page_geometry(0)[2]
    assert left1 == pytest.approx(left0 + p0_w + ed.view.layer.gap, abs=0.5)


def test_light_theme_band_edit_bar_and_header_controls_have_button_chrome(
    build: Any, qapp: QApplication
) -> None:
    ed = build()
    ed.set_theme("light")
    assert "sw-band-edit-close" in ed.band_edit_bar.styleSheet()
    assert ed.band_edit_switch.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert ed.band_edit_close.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert "sw-mode-select" in ed.mode_select.styleSheet()
    assert ed.mode_select.cursor().shape() == Qt.CursorShape.PointingHandCursor
    assert "sw-header-btn" in ed.inspector_btn.styleSheet()
    assert ed.inspector_btn.cursor().shape() == Qt.CursorShape.PointingHandCursor
