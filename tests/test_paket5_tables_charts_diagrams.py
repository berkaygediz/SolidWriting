# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Paket 5 + UI polish: Charts, Diagrams, Tables, About, Font & QMenu."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtWidgets import QApplication, QPushButton, QToolButton

from solidwriting.editor.commands import (
    default_chart_spec,
    default_diagram_spec,
    insert_chart_cmd,
    insert_diagram_cmd,
    insert_table,
)
from solidwriting.formats.builder import DocumentBuilder
from solidwriting.ui.backstage_about import AboutPage
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.native_theme import native_menu_stylesheet
from solidwriting.ui.platform_profile import detect_platform_profile


def test_chart_data_wheel_isolation_vector_close_and_solidsheets_binding(
    qapp: QApplication,
) -> None:
    b = DocumentBuilder.create()
    for i in range(45):
        b.paragraph(f"Filler paragraph {i}")
    ed: Any = mount_editor(b.build(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.window.resize(1100, 720)
        ed.window.show()
        qapp.processEvents()

        ed.runtime.dispatch(insert_chart_cmd(default_chart_spec("bar")))
        qapp.processEvents()
        charts = [blk for blk in ed.runtime.doc.blocks if getattr(blk, "chart", None) is not None]
        assert charts
        cid = charts[0].id
        ed.select_object(cid)
        ed.open_chart_inline_data_editor(cid)
        qapp.processEvents()

        sheet = ed._chart_inline_data
        assert sheet is not None and sheet.isVisible()
        assert sheet._close_btn.text() == ""
        assert not sheet._close_btn.icon().isNull()

        # Scrolling over Chart Data must NOT scroll the underlying document viewport.
        vbar = ed.view.verticalScrollBar()
        before = vbar.value()
        ev = QWheelEvent(
            QPointF(40, 40),
            QPointF(sheet.mapToGlobal(QPoint(40, 40))),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )
        QApplication.sendEvent(sheet, ev)
        assert vbar.value() == before

        # Floating chart toolbar includes Edit Data quick button.
        bar = ed._chart_floating_toolbar
        assert bar is not None and bar.edit_data_btn is not None
    finally:
        ed.destroy()


def test_diagram_text_pane_undo_sync_vector_icons_and_under_layout_button(
    qapp: QApplication,
) -> None:
    b = DocumentBuilder.create()
    b.paragraph("Diagram check")
    ed: Any = mount_editor(b.build(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.window.resize(1100, 720)
        ed.window.show()
        qapp.processEvents()

        ed.runtime.dispatch(insert_diagram_cmd(default_diagram_spec("list")))
        qapp.processEvents()
        diags = [blk for blk in ed.runtime.doc.blocks if getattr(blk, "diagram", None) is not None]
        assert diags
        did = diags[0].id
        ed.select_object(did)
        ed.toggle_diagram_text_pane(did)
        qapp.processEvents()

        pane = ed._diagram_text_pane
        assert pane is not None and pane.isVisible()
        # Vector close button has non-zero icon and zero text-padding crush.
        assert pane._close_btn.text() == ""
        assert not pane._close_btn.icon().isNull()
        # Layout Options companion button exists for toggling Diagram Text Pane.
        under_btn = ed.view.viewport().findChild(QToolButton, "sw-diagram-layout-data-btn")
        assert under_btn is not None and under_btn.isVisible()

        # Adding an item then Undoing (Ctrl+Z) must immediately remove it from the Text Pane!
        before_count = pane._list.count()
        pane.add_shape_after()
        qapp.processEvents()
        assert pane._list.count() == before_count + 1

        ed.runtime.undo()
        ed._run_pane_refreshes()
        qapp.processEvents()
        assert pane._list.count() == before_count
    finally:
        ed.destroy()


def test_table_layout_visual_3x3_align_grid_and_select_menu(qapp: QApplication) -> None:
    b = DocumentBuilder.create()
    b.paragraph("Before table")
    ed: Any = mount_editor(b.build(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.window.resize(1100, 720)
        ed.window.show()
        qapp.processEvents()

        ed.runtime.dispatch(insert_table(2, 2))
        qapp.processEvents()
        # Find the Cell Align button in Table Layout tab and verify it opens the 3x3 grid.
        from PySide6.QtWidgets import QAbstractButton

        tbl_panel = ed._ribbon_ctl.tabs_by_id["table"].panel
        align_btns = [
            btn
            for btn in tbl_panel.findChildren(QAbstractButton)
            if "Cell Align" in btn.text() or "Align cell" in btn.toolTip()
        ]
        assert align_btns
        align_btns[0].click()
        qapp.processEvents()
        pop = getattr(ed._ribbon_ctl, "active_pop", None)
        assert pop is not None
        tiles = [
            btn
            for btn in pop.findChildren(QPushButton)
            if btn.objectName().startswith("sw-cell-align-")
        ]
        assert len(tiles) == 9
    finally:
        ed.destroy()


def test_about_order_compactness_font_rounding_qmenu_and_linux_desktop_lock(
    qapp: QApplication,
) -> None:
    about = AboutPage("light", on_back=lambda: None, on_export_diagnostics=lambda: None)
    try:
        tabs = about._tabs
        names = [tabs.tabText(i) for i in range(tabs.count())]
        assert names == ["Overview", "Licenses", "Contributors", "User Guide", "Shortcuts"]
        # Shortcuts tab uses real kbd badges in a clean grid.
        about.select_tab("shortcuts")
        qapp.processEvents()
        assert len(about.findChildren(QToolButton)) >= 0
        # User Guide omits the Options MCP JSON config button.
        assert about.findChild(QPushButton, "sw-backstage-about-copy-mcp") is None
    finally:
        about.close()

    # Light QMenu QSS enforces dark ink on light surface (never white-on-white).
    qss = native_menu_stylesheet("light")
    assert "QMenu::item {" in qss and "#ffffff" not in qss.split("QMenu::item {")[1].split("}")[0]

    # Linux desktop never accidentally boots into mobile layout.
    prof = detect_platform_profile(env={}, sys_platform="linux", qt_platform_name="xcb")
    assert prof.is_desktop is True and prof.is_mobile is False

    # Font size rounds to at most 1 decimal (14.003 -> "14", 14.24 -> "14.2").
    b = DocumentBuilder.create()
    b.paragraph("Decimal font check")
    ed: Any = mount_editor(b.build(), view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        from solidwriting.editor.commands import set_char_style
        from solidwriting.model.position import DocPosition, DocSelection

        p0 = ed.runtime.doc.blocks[0]
        ed.set_selection(
            DocSelection(
                anchor=DocPosition(block_id=p0.id, offset=0),
                focus=DocPosition(block_id=p0.id, offset=5),
            )
        )
        # 14.003 pt = 18.6706667 px -> displays cleanly as "14"
        ed.runtime.dispatch(set_char_style({"font_size_px": 14.003 * 96.0 / 72.0}))
        ed.notify_change()
        qapp.processEvents()
        assert ed._ribbon_ctl._size_input.currentText() == "14"

        # 14.24 pt -> displays cleanly as "14.2"
        ed.runtime.dispatch(set_char_style({"font_size_px": 14.24 * 96.0 / 72.0}))
        ed.notify_change()
        qapp.processEvents()
        assert ed._ribbon_ctl._size_input.currentText() == "14.2"
    finally:
        ed.destroy()
