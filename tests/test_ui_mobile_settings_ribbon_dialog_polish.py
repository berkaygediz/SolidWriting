# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression coverage for settings, ribbon popovers, mobile sizing and dialog edges."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of, place_caret
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QPushButton,
    QScrollArea,
    QWidget,
)

from solidwriting.model.ops import locate_shape
from solidwriting.model.text import text_of_runs
from solidwriting.ui import command_palette as command_palette_mod
from solidwriting.ui import dialog_shell
from solidwriting.ui.command_palette import PaletteCommand, show_command_palette
from solidwriting.ui.dialog_shell import DialogShellOptions, create_dialog_shell
from solidwriting.ui.mobile_sheet import finish_touch_scroll
from solidwriting.ui.object_position_overlays import LayoutOptionsFlyout
from solidwriting.ui.platform_profile import ANDROID_PROFILE
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.scroll_kinetics import KineticScrollController
from solidwriting.ui.ui_tokens import style_primary_button


@pytest.fixture(autouse=True)
def _fresh_store() -> Iterator[None]:
    set_preference_store(MemoryPreferenceStore())
    yield
    reset_preference_store()


def test_settings_theme_is_one_seven_palette_picker_and_migrates_legacy_key(
    build: Any, qapp: Any
) -> None:
    """Theme + legacy palette rows collapse into one seven-palette preference."""
    preference_store().set_item("appearance.palette", "Warm Paper")
    editor = build(doc=doc_of("legacy theme migration"))
    ctl = editor._ribbon_ctl
    assert ctl is not None
    ctl.open_settings()
    handle = ctl._settings_dlg
    assert handle is not None
    try:
        qapp.processEvents()
        row = handle.row("appearance.theme")
        assert row is not None
        assert handle.row("appearance.palette") is None
        assert [b.text() for b in row.buttons] == [
            "Light",
            "Dark",
            "High Contrast",
            "Frutiger Aero",
            "Classic 98",
            "Luna",
            "Aqua",
            "System",
        ]
        # Legacy spelling/row id migrated to the canonical key and applied.
        assert preference_store().get_item("sw-theme") == "light"
        assert editor.theme_name == "light"
        assert [b.text() for b in row.buttons if b.property("active") is True] == [
            "Light"
        ]
        row.buttons[2].click()
        qapp.processEvents()
        assert editor.theme_name == "high_contrast"
        assert preference_store().get_item("sw-theme") == "high_contrast"
        assert [b.text() for b in row.buttons if b.property("active") is True] == [
            "High Contrast"
        ]
    finally:
        handle.close()


def test_settings_mobile_typography_touch_targets_and_theme_styling(
    build: Any, qapp: Any
) -> None:
    """Phone settings keep 44px controls, compact headings and themed controls."""
    set_preference_store(MemoryPreferenceStore())
    editor = build(doc=doc_of("phone settings polish"))
    ctl = editor._ribbon_ctl
    assert ctl is not None
    editor.set_platform_profile(ANDROID_PROFILE)
    editor.window.resize(360, 640)
    editor.window.show()
    editor.apply_responsive_layout(360, 640, platform_profile=ANDROID_PROFILE)
    qapp.processEvents()
    ctl.open_settings()
    handle = ctl._settings_dlg
    assert handle is not None
    window = handle.window
    try:
        qapp.processEvents()
        assert window._mobile_presentation is True
        heading = next(
            lab
            for lab in window.findChildren(QLabel, "sw-set-group-ttl")
            if lab.isVisibleTo(window)
        )
        assert 12 <= heading.font().pixelSize() <= 18
        assert window.search_input.height() >= 44
        assert window.done_button.height() >= 44
        assert all(button.height() >= 44 for button in window._compact_buttons)
        theme_row = handle.row("appearance.theme")
        assert theme_row is not None
        combo = theme_row.wrap.findChild(QWidget, "sw-set-combo")
        assert combo is not None and combo.height() >= 44
        assert "sw-set-seg-btn:checked" in window._content.styleSheet()
        page_scroll = window._content.currentWidget()
        assert isinstance(page_scroll, QScrollArea)
        page = page_scroll.widget()
        assert page is not None
        layout = page.layout()
        assert layout is not None and layout.contentsMargins().bottom() >= 12
        assert page.width() <= page_scroll.viewport().width() + 1
        assert page_scroll.property("_swMobileTouchScroll") is True
    finally:
        handle.close()


def test_layout_options_flyout_mobile_bounds_touch_targets_and_inline_radio_state(
    qapp: Any,
) -> None:
    """Layout Options fits a phone, uses 44px targets and disables fixed position inline."""
    host = QWidget()
    host.resize(360, 640)
    host.setProperty("mobile-shell", True)
    host.show()
    qapp.processEvents()
    wraps: list[str] = []
    fixed_changes: list[bool] = []
    fly = LayoutOptionsFlyout(
        host,
        on_wrap_selected=wraps.append,
        on_fix_position_changed=fixed_changes.append,
        on_see_more=lambda: None,
    )
    try:
        fly.sync_and_place(340, 220, wrap_mode="square", fixed_position=False)
        qapp.processEvents()
        assert fly.width() >= 44 and fly.height() >= 44
        fly.toggle_popover()
        qapp.processEvents()
        pop = fly.popover
        assert pop.isVisible()
        host_rect = host.rect().translated(host.mapToGlobal(QPoint(0, 0)))
        pop_rect = pop.rect().translated(pop.mapToGlobal(QPoint(0, 0)))
        assert host_rect.contains(pop_rect)
        assert len(fly._wrap_buttons) == 7
        for button in fly._wrap_buttons.values():
            assert button.width() >= 44 and button.height() >= 44
            assert button.accessibleName()
        fly.sync_and_place(340, 220, wrap_mode="inline", fixed_position=False)
        assert fly._rb_move.isEnabled() is False
        assert fly._rb_fix.isEnabled() is False
        fly._emit_fix_position(True)
        assert fixed_changes == []
        fly.sync_and_place(340, 220, wrap_mode="square", fixed_position=True)
        assert fly._rb_fix.isEnabled() is True
        assert fly._rb_fix.isChecked() is True
        if not fly.is_popover_open:
            fly.toggle_popover()
            qapp.processEvents()
        fly._wrap_buttons["tight"].click()
        qapp.processEvents()
        assert wraps == ["tight"]
        assert fly.is_popover_open is False

        # A press outside the popover closes it.
        fly.sync_and_place(340, 220, wrap_mode="square", fixed_position=False)
        fly.toggle_popover()
        qapp.processEvents()
        assert fly.is_popover_open is True
        outside = host.mapToGlobal(QPoint(12, 12))
        press = QMouseEvent(
            QEvent.Type.MouseButtonPress,
            QPointF(12.0, 12.0),
            QPointF(outside),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        QApplication.sendEvent(host, press)
        qapp.processEvents()
        assert fly.is_popover_open is False
    finally:
        fly.hide_all()
        host.close()


def test_ribbon_mobile_touch_targets_popover_cells_and_text_box_action(
    build: Any, qapp: Any
) -> None:
    """Mobile ribbon controls and table/shape popovers are touch-sized and actions work."""
    editor = build(doc=doc_of("mobile ribbon actions"))
    ctl = editor._ribbon_ctl
    assert ctl is not None
    editor.set_platform_profile(ANDROID_PROFILE)
    editor.window.resize(360, 640)
    editor.window.show()
    editor.apply_responsive_layout(360, 640, platform_profile=ANDROID_PROFILE)
    editor.ribbon.show_tab("insert")
    qapp.processEvents()

    box_node = next(n for n in ctl.items_by_id.values() if n.title == "Insert a text box")
    check_node = next(
        n for n in ctl.items_by_id.values() if n.title == "Check box content control"
    )
    assert box_node.widget.height() >= 44
    assert check_node.widget.height() >= 44
    anchor = box_node.widget

    ctl.table_grid_popover(anchor)
    qapp.processEvents()
    pop = ctl.active_pop
    assert pop is not None
    cells = pop.findChildren(QPushButton, "cell")
    assert len(cells) == 80
    assert all(cell.width() >= 44 and cell.height() >= 44 for cell in cells)
    assert cells[0].accessibleName().startswith("Insert 1 by 1")
    ctl.close_pop()
    qapp.processEvents()

    ctl.shapes_popover(anchor)
    qapp.processEvents()
    pop = ctl.active_pop
    assert pop is not None
    shape_buttons = [
        button
        for button in pop.findChildren(QPushButton)
        if button.accessibleName().startswith("Insert ")
    ]
    assert any(button.accessibleName() == "Insert Rectangle" for button in shape_buttons)
    assert all(button.width() >= 44 and button.height() >= 44 for button in shape_buttons)
    ctl.close_pop()
    qapp.processEvents()

    # Inline wrap menu is a themed non-blocking popover rather than QMenu.exec.
    place_caret(editor, "p0", 0)
    ctl._insert_shape("rect", "Rectangle")
    anchor2 = QPushButton()
    ctl._open_wrap_menu(anchor2)
    qapp.processEvents()
    menu_pop = ctl.active_pop
    assert menu_pop is not None
    labels = [b.text() for b in menu_pop.findChildren(QPushButton, "sw-menu-item")]
    assert any("In Line with Text" in label for label in labels)
    ctl.close_pop()
    anchor2.deleteLater()

    before = {
        block.id
        for block in editor.runtime.doc.blocks
        if locate_shape(editor.runtime.doc, block.id) is not None
    }
    place_caret(editor, "p0", 0)
    ctl._insert_shape("textbox", "Text Box")
    qapp.processEvents()
    text_boxes = [
        locate_shape(editor.runtime.doc, block.id).block  # type: ignore[union-attr]
        for block in editor.runtime.doc.blocks
        if block.id not in before
        and locate_shape(editor.runtime.doc, block.id) is not None
    ]
    assert len(text_boxes) == 1
    assert text_boxes[0].text is not None
    assert text_of_runs(text_boxes[0].text.blocks[0].runs) == ""


def test_dialog_shell_footer_margins_and_primary_button_artifact(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Footer buttons keep edge clearance and no square auto-fill block behind rounded faces."""
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "desktop")
    monkeypatch.setattr(dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 900, 700))
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (900, 700))
    shell = create_dialog_shell(
        DialogShellOptions(prefix="edge", title="Dialog edge", width=380)
    )
    try:
        shell.body_layout.addWidget(QLabel("Body", shell.body))
        done = QPushButton("Done")
        style_primary_button(done, "light")
        assert done.autoFillBackground() is True
        shell.foot_layout.addWidget(done)
        shell.show()
        qapp.processEvents()
        assert shell.dialog.styleSheet() == ""
        assert shell.body.styleSheet() == ""
        assert shell.foot.styleSheet() == ""
        margins = shell.foot_layout.contentsMargins()
        assert margins.right() >= 8 and margins.bottom() >= 8
        assert done.autoFillBackground() is False
        pos = done.mapTo(shell.dialog, QPoint(0, 0))
        assert pos.x() + done.width() <= shell.dialog.width() - margins.right() + 1
        assert pos.y() + done.height() <= shell.dialog.height() - margins.bottom() + 1
    finally:
        shell.close()


def test_dialog_shell_mobile_footer_scroll_and_touch_targets(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")
    monkeypatch.setattr(dialog_shell, "_viewport_bounds", lambda _w=None: (0, 0, 360, 640))
    monkeypatch.setattr(dialog_shell, "_viewport_size", lambda _w=None: (360, 640))
    shell = create_dialog_shell(
        DialogShellOptions(prefix="mobedge", title="Mobile edge", width=520)
    )
    try:
        for index in range(10):
            shell.body_layout.addWidget(QLabel(f"Row {index}", shell.body))
        done = QPushButton("Done")
        style_primary_button(done, "light")
        shell.foot_layout.addWidget(done)
        shell.show()
        qapp.processEvents()
        margins = shell.foot_layout.contentsMargins()
        assert margins.right() >= 8 and margins.bottom() >= 8
        assert done.height() >= 44
        pos = done.mapTo(shell.dialog, QPoint(0, 0))
        assert pos.x() + done.width() <= shell.dialog.width() - margins.right() + 1
        assert pos.y() + done.height() <= shell.dialog.height() - margins.bottom() + 1
        scroll = shell.dialog.findChild(QScrollArea, "mobedge-scroll")
        assert scroll is not None and scroll.isVisible()
        assert isinstance(
            getattr(scroll, "_sw_kinetic_scroller", None), KineticScrollController
        )
        assert scroll.property("_swMobileTouchScroll") is True
        finish_touch_scroll(scroll)
    finally:
        shell.close()


def test_command_palette_mobile_respects_keyboard_bottom_inset(
    qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SOLIDWRITING_PLATFORM_PROFILE", "android")
    monkeypatch.setattr(
        command_palette_mod, "_viewport_bounds", lambda _w=None: (0, 0, 360, 700)
    )
    monkeypatch.setattr(command_palette_mod, "keyboard_bottom_inset", lambda _w=None: 120)
    handle = show_command_palette(
        (
            PaletteCommand(id="a", label="Insert table", hint="Insert", run=lambda: None),
            PaletteCommand(id="b", label="Open settings", hint="File", run=lambda: None),
        )
    )
    try:
        qapp.processEvents()
        box = handle.dialog.findChild(QWidget, "sw-palette")
        assert box is not None
        bottom = box.mapTo(handle.dialog, QPoint(0, box.height())).y()
        assert bottom <= 700 - 120 - 8 + 2
        assert handle.list_area.property("_swMobileTouchScroll") is True
        assert handle.list_area.horizontalScrollBarPolicy() == (
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        assert handle.list_area.verticalScrollBarPolicy() == (
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )
    finally:
        handle.close()
