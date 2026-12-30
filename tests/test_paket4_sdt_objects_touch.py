# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Paket 4: SDT controls, Properties dialog, inline W/H/Rot & mobile touch."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEventPoint, QInputDevice, QKeyEvent, QPointingDevice, QTouchEvent
from PySide6.QtWidgets import QApplication, QCheckBox, QDoubleSpinBox, QPushButton, QTableWidget

from solidwriting.editor.commands import insert_content_control, insert_shape
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model.sdt import SdtListItem, SdtProps
from solidwriting.model.text import block_by_id, text_of_runs
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.sdt_inspector import (
    SdtInspectorData,
    SdtInspectorOptions,
    show_sdt_inspector,
)


def _touch_device() -> QPointingDevice:
    return QPointingDevice(
        "test-touch-p4",
        77,
        QInputDevice.DeviceType.TouchScreen,
        QPointingDevice.PointerType.Finger,
        QPointingDevice.Capability.Position,
        10,
        3,
    )


def test_checkbox_sdt_allows_adjacent_typing_space_delete_and_no_nesting(
    qapp: QApplication,
) -> None:
    b = DocumentBuilder.create()
    b.paragraph("Task: ")
    ed: Any = mount_editor(b.build(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.window.resize(900, 640)
        ed.window.show()
        qapp.processEvents()
        # Move caret to end of "Task: " and insert a Check Box control.
        p0 = ed.runtime.doc.blocks[0]
        from solidwriting.model.position import DocPosition, DocSelection

        end = DocPosition(block_id=p0.id, offset=6)
        ed.set_selection(DocSelection(anchor=end, focus=end))
        ed.runtime.dispatch(insert_content_control("checkbox", {"alias": "Agree"}))
        qapp.processEvents()

        # Caret must sit collapsed AFTER the checkbox so immediate typing writes label text.
        assert ed.runtime.selection is not None
        assert ed.runtime.selection.is_collapsed
        ed.insert_with_auto_correct(" Agree to terms")
        qapp.processEvents()
        updated = block_by_id(ed.runtime.doc, p0.id)
        assert updated is not None
        full_text = text_of_runs(updated.runs)
        assert "Agree to terms" in full_text
        # The typed label text must NOT be trapped inside the checkbox's sdt_path.
        assert updated.runs[-1].style.sdt_path is None

        # Inserting a second checkbox does NOT nest inside the first.
        ed.runtime.dispatch(insert_content_control("checkbox", {"alias": "Second"}))
        qapp.processEvents()
        updated2 = block_by_id(ed.runtime.doc, p0.id)
        assert updated2 is not None
        paths = [r.style.sdt_path for r in updated2.runs if r.style.sdt_path]
        assert all(len(p) == 1 for p in paths)

        # Backspace right after the unlocked checkbox deletes it cleanly instead of blocking.
        before_len = len(text_of_runs(updated2.runs))
        ed._on_delete_backward()
        qapp.processEvents()
        updated3 = block_by_id(ed.runtime.doc, p0.id)
        assert updated3 is not None
        assert len(text_of_runs(updated3.runs)) < before_len
    finally:
        ed.destroy()


def test_escape_exits_inline_sdt_for_clean_adjacent_typing(qapp: QApplication) -> None:
    b = DocumentBuilder.create()
    b.paragraph("")
    ed: Any = mount_editor(b.build(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        from solidwriting.model.position import DocPosition, DocSelection

        p0 = ed.runtime.doc.blocks[0]
        start = DocPosition(block_id=p0.id, offset=0)
        ed.set_selection(DocSelection(anchor=start, focus=start))
        ed.runtime.dispatch(insert_content_control("plainText", {"alias": "Name"}))
        ed.insert_with_auto_correct("Alice")
        qapp.processEvents()
        # Pressing Escape exits the inline SDT cleanly so next typing is plain text.
        ev = QKeyEvent(
            QEvent.Type.KeyPress,
            Qt.Key.Key_Escape,
            Qt.KeyboardModifier.NoModifier,
            "\x1b",
        )
        ed._input_for_key(ev)
        ed.insert_with_auto_correct(" outside")
        qapp.processEvents()
        p0_after = ed.runtime.doc.blocks[0]
        assert "Alice outside" in text_of_runs(p0_after.runs)
        assert p0_after.runs[-1].style.sdt_path is None
    finally:
        ed.destroy()


def test_sdt_properties_dialog_modern_controls_table_and_presets(qapp: QApplication) -> None:
    saved: list[SdtProps] = []
    props = SdtProps(
        type="dropDown",
        alias="Status",
        tag="status",
        list_items=(
            SdtListItem(display="Open", value="open"),
            SdtListItem(display="Done", value="done"),
        ),
    )
    data = SdtInspectorData(
        id="sdt-1",
        props=props,
        text="Open",
        paragraph_count=1,
        char_count=4,
    )
    handle = show_sdt_inspector(
        data,
        SdtInspectorOptions(on_save_props=lambda p: saved.append(p) or True),
        theme="light",
    )
    try:
        table = handle.dialog.findChild(QTableWidget, "sw-sdt-edit-list-table")
        assert table is not None and table.rowCount() == 2
        add_btn = handle.dialog.findChild(QPushButton, "sw-sdt-add-list-item")
        assert add_btn is not None
        add_btn.click()
        qapp.processEvents()
        assert table.rowCount() == 3

        temp_cb = handle.dialog.findChild(QCheckBox, "sw-sdt-edit-temporary")
        assert temp_cb is not None
        temp_cb.setChecked(True)

        assert handle.apply_props_btn is not None
        handle.apply_props_btn.click()
        qapp.processEvents()
        assert len(saved) == 1
        assert saved[0].temporary is True
        assert saved[0].list_items is not None and len(saved[0].list_items) == 3
    finally:
        handle.close()


def test_ribbon_inline_shape_size_spinboxes_and_touch_object_drag_gate(
    qapp: QApplication,
) -> None:
    b = DocumentBuilder.create()
    b.paragraph("Shape test")
    ed: Any = mount_editor(b.build(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.window.resize(1100, 720)
        ed.window.show()
        qapp.processEvents()

        ed.runtime.dispatch(insert_shape("rectangle"))
        qapp.processEvents()
        shapes = [blk for blk in ed.runtime.doc.blocks if blk.kind == "shape"]
        assert shapes
        shp = shapes[0]
        ed.select_object(shp.id)
        qapp.processEvents()

        w_spin = ed.window.findChild(QDoubleSpinBox, "sw-ribbon-shape-w")
        h_spin = ed.window.findChild(QDoubleSpinBox, "sw-ribbon-shape-h")
        rot_spin = ed.window.findChild(QDoubleSpinBox, "sw-ribbon-shape-rot")
        assert w_spin is not None and h_spin is not None and rot_spin is not None
        assert w_spin.isEnabled()
        assert round(w_spin.value()) == round(float(shp.width_px))
        w_spin.setValue(220.0)
        qapp.processEvents()
        from solidwriting.editor.commands import locate_shape

        updated_loc = locate_shape(ed.runtime.doc, shp.id)
        assert updated_loc is not None and round(float(updated_loc.block.width_px)) == 220

        # Mobile touch priority gate: touching a selected shape body enters object drag
        # instead of scrolling the page!
        ed._touch_controller.state.enabled = True
        from solidwriting.layout.geometry import object_rect

        rect = object_rect(ed.tree, shp.id)
        assert rect is not None
        xy = ed._page_to_viewport_xy(
            rect.page_index, rect.x + rect.width / 2.0, rect.y + rect.height / 2.0
        )
        assert xy is not None
        dev = _touch_device()
        pt = QEventPoint(
            0, QEventPoint.State.Pressed, QPointF(xy[0], xy[1]), QPointF(xy[0], xy[1])
        )
        ev = QTouchEvent(QEvent.Type.TouchBegin, dev, Qt.KeyboardModifier.NoModifier, [pt])
        assert ed._touch_controller.handle_event(ev) is True
        assert ed._touch_controller._object_drag_active is True
        end_pt = QEventPoint(
            0, QEventPoint.State.Released, QPointF(xy[0], xy[1]), QPointF(xy[0], xy[1])
        )
        ed._touch_controller.handle_event(
            QTouchEvent(QEvent.Type.TouchEnd, dev, Qt.KeyboardModifier.NoModifier, [end_pt])
        )
        assert ed._touch_controller._object_drag_active is False
    finally:
        ed.destroy()
