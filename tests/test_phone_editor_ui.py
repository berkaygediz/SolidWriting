# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for phone/read-mode/touch editor UI audit findings."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QEventPoint, QKeyEvent, QPointingDevice, QTouchEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QLabel,
    QMenu,
    QPushButton,
    QWidget,
)

from solidwriting.editor.commands import insert_table
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.android_entry import AndroidLifecycleBridge
from solidwriting.ui.context_menu import ContextMenuHandle, MenuEntry, MenuItem, MenuSubmenu
from solidwriting.ui.phase3_dialogs import MailMergeDialog


def _flush() -> None:
    app = QApplication.instance()
    if app is not None:
        for _ in range(2):
            app.processEvents()


def _show_phone(editor: Any, width: int = 360, height: int = 780) -> None:
    editor.window.resize(width, height)
    editor.window.show()
    _flush()
    editor.apply_responsive_layout(width, height, touch_sim=True)
    _flush()


def test_read_mode_toolbar_interactive_and_exits(
    build: Any, qapp: Any, tmp_path: Path
) -> None:
    editor = build(doc=doc_of("Read mode regression"), ribbon=True)
    _show_phone(editor)
    assert editor.toggle_read_mode(True) is True
    _flush()
    bar = editor._reading_mode_bar
    assert bar is not None and bar.isVisible()
    assert bar.parentWidget() is editor.view.viewport()

    before_paper = editor.view.layer.theme.screen_paper
    bar._paper.setCurrentText("Sepia")
    _flush()
    assert editor.view.layer.theme.screen_paper != before_paper
    assert getattr(editor, "_read_mode_paper_color", None) == "Sepia"

    bar._scale.setCurrentText("130%")
    _flush()
    assert editor.view.layer.get_zoom() == pytest.approx(1.3, abs=0.01)

    for control in (bar._paper, bar._scale, bar._exit_btn):
        assert control.isVisible()
        center = control.mapTo(bar, control.rect().center())
        assert bar.rect().contains(center)

    QTest.mouseClick(bar._exit_btn, Qt.MouseButton.LeftButton)
    _flush()
    assert editor._read_mode_active is False
    assert editor.runtime.mode == "edit"
    assert bar.isHidden()
    assert editor.view.layer.theme.screen_paper == before_paper

    assert editor.toggle_read_mode(True) is True
    _flush()
    bridge = AndroidLifecycleBridge(editor)
    outcome = bridge.handle_back_pressed()
    assert outcome != "exit"
    assert editor._read_mode_active is False
    assert editor.runtime.mode == "edit"

    assert editor.toggle_read_mode(True) is True
    _flush()
    event = QKeyEvent(
        QEvent.Type.KeyPress,
        int(Qt.Key.Key_Escape),
        Qt.KeyboardModifier.NoModifier,
        "",
        False,
        1,
    )
    assert editor.handle_key_press(event) is True
    assert editor._read_mode_active is False


def test_read_mode_toolbar_layout_portrait_and_landscape(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("Read mode layout"), ribbon=True)
    _show_phone(editor, 360, 780)
    assert editor.toggle_read_mode(True) is True
    _flush()
    bar = editor._reading_mode_bar
    assert bar is not None and bar.isVisible()
    portrait_height = bar.height()
    assert bar.width() <= editor.view.viewport().width() + 1
    assert portrait_height >= 60
    for control in (bar._paper, bar._scale, bar._exit_btn):
        center = control.mapTo(bar, control.rect().center())
        assert bar.rect().contains(center)

    editor.window.resize(800, 360)
    _flush()
    editor.apply_responsive_layout(800, 360, touch_sim=True)
    _flush()
    landscape_height = bar.height()
    assert landscape_height <= 60
    assert landscape_height < portrait_height
    assert bar.width() <= editor.view.viewport().width() + 1
    for control in (bar._paper, bar._scale, bar._exit_btn):
        center = control.mapTo(bar, control.rect().center())
        assert bar.rect().contains(center)


def test_pane_close_restores_zoom(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of("Pane zoom restore"), ribbon=True)
    _show_phone(editor, 390, 780)
    editor.auto_fit = True
    editor.apply_fit_width()
    _flush()
    original = editor.view.layer.get_zoom()
    assert original > 0.35

    editor.set_review_open(True)
    _flush()
    editor.apply_responsive_layout(390, 780, touch_sim=True)
    _flush()
    assert not editor.review.isHidden()

    editor.set_review_open(False)
    _flush()
    assert editor.review.isHidden()
    restored = editor.view.layer.get_zoom()
    assert restored == pytest.approx(original, abs=0.02)


def test_overlay_geometry_phone_after_open(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of("Overlay geometry regression"), ribbon=True)
    _show_phone(editor, 390, 780)
    overlays = [
        editor.open_accessibility_checker(),
        editor.open_document_tree_inspector(),
        editor.toggle_markdown_source(True),
    ]
    _flush()
    win = editor.window
    for overlay in overlays:
        assert not overlay.isHidden()
        assert overlay.x() == 0
        assert overlay.width() == win.width()
        assert overlay.y() > 0
        assert overlay.y() + overlay.height() <= win.height()

    editor.window.resize(768, 1024)
    _flush()
    editor.apply_responsive_layout(768, 1024, touch_sim=True)
    _flush()
    for overlay in overlays:
        assert not overlay.isHidden()
        assert overlay.x() > 0
        assert overlay.x() + overlay.width() <= win.width()
        assert overlay.y() == 0
        assert overlay.height() == win.height()


def test_narrow_top_strip_export_reachable(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("Narrow export reachable"), ribbon=True)
    _show_phone(editor, 360, 780)
    assert editor.toolbar.header_review.isHidden()
    compact = editor.toolbar.compact_actions_btn
    assert compact.isVisibleTo(editor.window)
    menu = compact.menu()
    assert menu is not None
    labels = [action.text() for action in menu.actions()]
    export_action = next(action for action in labels if "Export" in action)
    assert export_action

    handle = editor.open_start_screen(page="export")
    _flush()
    backstage = handle.dialog
    assert editor.root_stack.currentWidget() is backstage
    assert backstage._active_page == "export"
    assert backstage._back_btn.isVisibleTo(editor.window)
    backstage._back_btn.click()
    _flush()
    assert editor.root_stack.currentWidget() is editor.editor_shell
    handle.close()


def _touch_tap(
    controller: Any, device: Any, pt: QPointF
) -> None:
    down = QEventPoint(0, QEventPoint.State.Pressed, pt, pt)
    up = QEventPoint(0, QEventPoint.State.Released, pt, pt)
    controller.handle_event(
        QTouchEvent(
            QEvent.Type.TouchBegin,
            device,
            Qt.KeyboardModifier.NoModifier,
            [down],
        )
    )
    controller.handle_event(
        QTouchEvent(
            QEvent.Type.TouchEnd,
            device,
            Qt.KeyboardModifier.NoModifier,
            [up],
        )
    )


def _touch_device() -> QPointingDevice:
    return QPointingDevice(
        "touchscreen",
        2,
        QPointingDevice.DeviceType.TouchScreen,
        QPointingDevice.PointerType.Finger,
        QPointingDevice.Capability.Position,
        10,
        3,
    )


def test_touch_double_tap_selects_word(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of("Hello Android World"), ribbon=True)
    editor.window.resize(1000, 700)
    editor.window.show()
    _flush()
    editor.set_touch_simulation(True)
    block = editor.runtime.doc.blocks[0]
    rect = editor._seam_caret_rect(DocPosition(block_id=block.id, offset=8))
    assert rect is not None
    xy = editor._page_to_viewport_xy(rect.page_index, rect.x, rect.y + rect.height / 2.0)
    assert xy is not None
    pt = QPointF(xy[0], xy[1])
    ctrl = editor._touch_controller
    dev = _touch_device()

    _touch_tap(ctrl, dev, pt)
    _flush()
    first = editor.runtime.selection
    assert first is not None and first.is_collapsed

    _touch_tap(ctrl, dev, pt)
    _flush()
    sel = editor.runtime.selection
    assert sel is not None and not sel.is_collapsed
    text = "".join(run.text for run in block.runs)
    start = min(sel.anchor.offset, sel.focus.offset)
    end = max(sel.anchor.offset, sel.focus.offset)
    assert text[start:end] == "Android"


def _menu_labels(entries: list[MenuEntry]) -> list[str]:
    out: list[str] = []
    for entry in entries:
        if isinstance(entry, MenuItem):
            out.append(entry.label)
        elif isinstance(entry, MenuSubmenu):
            out.append(entry.label)
            out.extend(_menu_labels(list(entry.items)))
    return out


def test_touch_long_press_in_table_opens_table_context_menu(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from solidwriting.ui import format_context_menu as fcm
    from solidwriting.ui import mini_toolbar as mini_mod

    editor = build(doc=doc_of("Outside table"), ribbon=True)
    editor.window.resize(1000, 700)
    editor.window.show()
    _flush()
    p0 = editor.runtime.doc.blocks[0]
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(p0.id, 2),
            focus=DocPosition(p0.id, 2),
        )
    )
    editor.runtime.dispatch(insert_table(2, 2))
    _flush()
    table = next(
        b for b in editor.runtime.doc.blocks if getattr(b, "kind", "") == "table"
    )
    cell_p = next(
        b for b in table.rows[0].cells[0].blocks if getattr(b, "kind", "") == "paragraph"
    )
    rect = editor._seam_caret_rect(DocPosition(cell_p.id, 0))
    assert rect is not None
    xy = editor._page_to_viewport_xy(rect.page_index, rect.x + 2, rect.y + rect.height / 2.0)
    assert xy is not None
    point = QPoint(round(xy[0]), round(xy[1]))

    captured: dict[str, list[MenuEntry]] = {}
    fake_handle = ContextMenuHandle(menu=QMenu(), close=lambda: None)

    def fake_show(x: int, y: int, entries: list[MenuEntry], *, theme: Any = None) -> Any:
        del x, y, theme
        captured["entries"] = entries
        return fake_handle

    monkeypatch.setattr(fcm, "show_context_menu", fake_show)
    monkeypatch.setattr(
        mini_mod,
        "show_mini_toolbar",
        lambda *a, **k: SimpleNamespace(bar=QWidget(), close=lambda: None),
    )
    keyboard_calls: list[bool] = []
    monkeypatch.setattr(
        editor, "_show_soft_keyboard", lambda: keyboard_calls.append(True)
    )

    editor._open_touch_context_menu(point)
    labels = _menu_labels(captured.get("entries", []))
    assert "Table Properties…" in labels
    assert not keyboard_calls

    # Long-press with a collapsed caret also targets the pressed table cell.
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(p0.id, 0),
            focus=DocPosition(p0.id, 0),
        )
    )
    captured.clear()
    editor._open_touch_context_menu(point)
    labels = _menu_labels(captured.get("entries", []))
    assert "Table Properties…" in labels
    assert not keyboard_calls
    fake_handle.menu.close()


def test_mail_merge_recipient_loader_ui(
    build: Any, qapp: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = build(doc=doc_of("Hello {{Name}}"), ribbon=True)
    dlg = editor.open_mail_merge_dialog(show_modal=False)
    try:
        assert isinstance(dlg, MailMergeDialog)
        csv_path = tmp_path / "recipients.csv"
        csv_path.write_text(
            "Name,City\nAda,London\nGrace,New York\n", encoding="utf-8"
        )
        json_path = tmp_path / "recipients.json"
        json_path.write_text(
            json.dumps(
                [
                    {"Name": "Linus", "City": "Portland"},
                    {"Name": "Margaret", "City": "Arlington"},
                    {"Name": "Alan", "City": "London"},
                ]
            ),
            encoding="utf-8",
        )
        bad_path = tmp_path / "broken.json"
        bad_path.write_text("{not json", encoding="utf-8")

        next_pick: list[str] = [str(csv_path)]
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            staticmethod(lambda *_a, **_k: (next_pick[0], "Recipient files")),
        )

        load_btn = dlg.findChild(QPushButton, "sw-mail-merge-load")
        assert load_btn is not None
        load_btn.click()
        _flush()
        assert len(dlg.engine.records) == 2
        assert dlg.engine.fields == ("Name", "City")
        assert [dlg._field_combo.itemText(i) for i in range(dlg._field_combo.count())] == [
            "Name",
            "City",
        ]
        assert "2" in dlg._rec_lbl.text()
        assert "Hello Ada" in dlg._preview.toPlainText()

        # Reload re-reads the currently selected file after it changes on disk.
        csv_path.write_text("Name,City\nAda,Paris\n", encoding="utf-8")
        reload_btn = dlg.findChild(QPushButton, "sw-mail-merge-reload")
        assert reload_btn is not None
        reload_btn.click()
        _flush()
        assert len(dlg.engine.records) == 1
        assert "1" in dlg._rec_lbl.text()
        assert "Hello Ada" in dlg._preview.toPlainText()

        next_pick[0] = str(json_path)
        load_btn.click()
        _flush()
        assert len(dlg.engine.records) == 3
        assert dlg.engine.fields == ("Name", "City")
        assert [dlg._field_combo.itemText(i) for i in range(dlg._field_combo.count())] == [
            "Name",
            "City",
        ]
        assert "3" in dlg._rec_lbl.text()
        assert "Hello Linus" in dlg._preview.toPlainText()

        next_pick[0] = str(bad_path)
        load_btn.click()
        _flush()
        error = dlg.findChild(QLabel, "sw-mail-merge-error")
        assert error is not None and error.text().strip()
        assert len(dlg.engine.records) == 3
    finally:
        dlg.close()
        _flush()
