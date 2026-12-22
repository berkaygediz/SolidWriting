# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for v2 shell (in-window Backstage, Focus View, Ruler guides & table grips)."""

from __future__ import annotations

from PySide6.QtWidgets import QApplication

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model.document import TabStop
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.main_window import ViewOptions, mount_editor
from solidwriting.ui.tabs_dialog import TabsDialogOptions, show_tabs_dialog


def _pump() -> None:
    app = QApplication.instance()
    if app is not None:
        for _ in range(4):
            app.processEvents()


def test_v2_backstage_opens_in_window_not_modal_dialog(qapp):
    doc = DocumentBuilder.create().paragraph("Hello Backstage").build()
    ed = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        assert ed.root_stack.currentIndex() == 0
        ed.open_start_screen(page="home")
        _pump()
        assert ed.root_stack.currentIndex() == 1
        assert ed._backstage is not None
        assert ed._backstage.isVisible() or ed.root_stack.currentWidget() is ed._backstage

        ed._backstage.select_page("export")
        _pump()
        ed.close_start_screen()
        _pump()
        assert ed.root_stack.currentIndex() == 0
    finally:
        ed.destroy()


def test_v2_focus_view_toggles_chrome_cleanly(qapp):
    doc = DocumentBuilder.create().paragraph("Focus view test").build()
    ed = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.set_inspector_open(True)
        _pump()
        assert not ed.focus_view_btn.isChecked()
        ed.toggle_focus_view()
        _pump()
        assert ed.focus_view_btn.isChecked()
        ed.toggle_focus_view()
        _pump()
        assert not ed.focus_view_btn.isChecked()
    finally:
        ed.destroy()


def test_v2_hruler_table_col_edges_and_guide_overlay(qapp):
    b = DocumentBuilder.create()
    b.paragraph("Outside table")
    b.table([["A", "B", "C"], ["1", "2", "3"]])
    doc = b.build()
    ed = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.window.resize(1200, 800)
        ed.window.show()
        _pump()

        # Outside table -> no column divider edges
        p0 = DocPosition(block_id=doc.blocks[0].id, offset=0)
        ed.set_selection(DocSelection(anchor=p0, focus=p0))
        ed.refresh_ruler()
        assert ed.ruler._geom is not None
        assert ed.ruler._geom.table_col_edges == ()

        # Inside 3-column table -> 2 internal column divider edges
        tbl = doc.blocks[1]
        cell_para = tbl.rows[0].cells[0].blocks[0]
        p_tbl = DocPosition(block_id=cell_para.id, offset=0)
        ed.set_selection(DocSelection(anchor=p_tbl, focus=p_tbl))
        ed.refresh_ruler()
        assert ed.ruler._geom is not None
        assert len(ed.ruler._geom.table_col_edges) == 2

        # Guide overlay vertical/horizontal/clear
        ed._ruler_guide.show_vertical(200.0)
        assert ed._ruler_guide._x == 200.0
        assert ed._ruler_guide._y is None
        ed._ruler_guide.show_horizontal(150.0)
        assert ed._ruler_guide._y == 150.0
        assert ed._ruler_guide._x is None
        ed._ruler_guide.clear()
        assert ed._ruler_guide._x is None
        assert ed._ruler_guide._y is None
    finally:
        ed.destroy()


def test_v2_tabs_dialog_select_index_preselects_stop(qapp):
    stops = (
        TabStop(pos_px=96.0, align="left"),
        TabStop(pos_px=192.0, align="right"),
    )
    handle = show_tabs_dialog(
        TabsDialogOptions(
            initial_stops=stops,
            on_apply=lambda _stops: None,
            select_index=1,
        ),
    )
    try:
        assert handle.stops_list.currentRow() == 1
    finally:
        handle.shell.close()


def test_v2_band_edit_switch_toggles_header_and_footer(qapp):
    doc = DocumentBuilder.create().paragraph("Band switch test").build()
    ed = mount_editor(doc, view=ViewOptions(zoom=1.0), ribbon=True)
    try:
        ed.enter_band_story("header")
        _pump()
        assert "header" in ed.band_edit_label.text().lower()
        ed.band_edit_switch.click()
        _pump()
        assert "footer" in ed.band_edit_label.text().lower()
        ed.band_edit_switch.click()
        _pump()
        assert "header" in ed.band_edit_label.text().lower()
        ed.exit_band_story()
    finally:
        ed.destroy()
