# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Stage 4 UI/UX rework, multi-page pagination, and mobile scaling."""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QEnterEvent, QMouseEvent, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QWidget,
)

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model.text import iter_paragraphs
from solidwriting.ui.context_menu import MenuItem, build_context_menu
from solidwriting.ui.main_window import mount_editor
from solidwriting.ui.platform_profile import ANDROID_PROFILE
from solidwriting.ui.preference_store import reset_preference_store
from solidwriting.ui.shortcuts_cheatsheet import show_shortcuts_cheatsheet
from solidwriting.ui.start_screen import read_recent_documents, record_recent_document


def _flush() -> None:
    for _ in range(4):
        QApplication.processEvents()


def test_wave4_ui_twopage_page2_click_and_hruler_sync() -> None:
    """Clicking Page 2 in side-by-side mode places caret on Page 2 and aligns HRuler."""
    reset_preference_store()
    doc = (
        DocumentBuilder.create()
        .paragraph("First page heading", style={"bold": True, "font_size_px": 20.0})
        .paragraph("Page one body paragraph")
        .page_break()
        .paragraph("Second page heading", style={"bold": True, "font_size_px": 20.0})
        .paragraph("Target text on second page")
        .build()
    )
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        _flush()

        app.apply_multiple_pages_zoom()
        _flush()
        geom = app.view.layer._geometry
        assert len(geom) == 2
        assert geom[0][1] == geom[1][1]
        assert geom[1][0] > geom[0][0]

        p2_left, p2_top, p2_w, _p2_h = geom[1]
        scene_pt = QPointF(p2_left + p2_w * 0.45, p2_top + 110.0)
        vp_pt = app.view.mapFromScene(scene_pt)
        posf = QPointF(vp_pt)
        QApplication.sendEvent(
            app.view.viewport(),
            QMouseEvent(
                QEvent.Type.MouseButtonPress,
                posf,
                app.view.viewport().mapToGlobal(vp_pt),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        QApplication.sendEvent(
            app.view.viewport(),
            QMouseEvent(
                QEvent.Type.MouseButtonRelease,
                posf,
                app.view.viewport().mapToGlobal(vp_pt),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
            ),
        )
        _flush()
        # Navigation glides by default; wait for the caret bar to settle on page 2.
        deadline = time.monotonic() + 2.0
        while app.view.layer._caret_page != 1 and time.monotonic() < deadline:
            QApplication.processEvents()
            time.sleep(0.004)

        paras = list(iter_paragraphs(app.runtime.doc))
        assert app.runtime.selection is not None
        assert app.runtime.selection.focus.block_id in {paras[2].id, paras[3].id}
        assert app.view.layer._caret_page == 1
        assert "Page 2 of 2" in app.page_item.text()

        p2_box = app._page_client_box(1)
        assert p2_box is not None
        assert app.ruler._geom is not None
        assert abs(app.ruler._geom.page_left - p2_box[0]) <= 2.0
    finally:
        reset_preference_store()
        app.destroy()


def test_wave4_ui_zoom_25_alignment_and_slider_sync() -> None:
    """25% zoom syncs status slider and keeps centered page box inside viewport."""
    reset_preference_store()
    doc = DocumentBuilder.create().paragraph("Zoom 25 alignment check").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        _flush()

        app.set_zoom(0.25)
        _flush()
        assert app.zoom_slider.minimum() == 25
        assert app.zoom_slider.value() == 25
        assert app.zoom_label.text() == "25%"

        box = app._page_client_box(0)
        assert box is not None
        left, top, width, height = box
        assert left > 0
        assert left + width < app.view.viewport().width()
        assert top >= 0 and height > 0
        assert app.ruler._geom is not None
        assert abs(app.ruler._geom.page_left - left) <= 2.0
    finally:
        reset_preference_store()
        app.destroy()


def test_wave4_ui_dark_context_menu_disabled_row_has_no_hover_fill() -> None:
    """Disabled items in dark context menu keep muted ink and never flash white on hover."""
    menu = build_context_menu(
        [
            MenuItem(kind="item", label="Cut", on_click=lambda: None),
            MenuItem(
                kind="item",
                label="Insert Hyperlink...",
                disabled=True,
                on_click=lambda: None,
            ),
        ],
        theme="dark",
    )
    menu.show()
    _flush()
    try:
        rows = [w for w in menu.findChildren(QWidget) if w.objectName() == "sw-menu-item"]
        assert len(rows) == 2
        disabled_row = rows[1]
        assert not disabled_row.isEnabled()
        QApplication.sendEvent(
            disabled_row,
            QEnterEvent(QPointF(10, 10), QPointF(10, 10), QPointF(10, 10)),
        )
        _flush()
        assert disabled_row.autoFillBackground() is False
        assert disabled_row.palette().color(QPalette.ColorRole.WindowText).name() == "#b0b7c3"
        disabled_hl = menu.palette().color(
            QPalette.ColorGroup.Disabled, QPalette.ColorRole.Highlight
        )
        assert disabled_hl.name() == "#1e1f22"
    finally:
        menu.close()


def test_wave4_ui_window_title_uniform_ribbon_height_and_help_dialog() -> None:
    """Window title, uniform desktop ribbon height, and About & Guide dialog behave consistently.
    """
    reset_preference_store()
    doc = DocumentBuilder.create().paragraph("Uniform desktop chrome").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        _flush()

        assert app.window.minimumSizeHint().width() < 320
        assert "\u2014" not in app.toolbar.title_status_label.text()
        assert " - " in app.toolbar.title_status_label.text()
        assert app.window.windowTitle() == "Untitled - SolidWriting"
        app.set_doc_title("Quarter Notes")
        assert app.window.windowTitle() == "Quarter Notes - SolidWriting"

        heights: list[int] = []
        for tab_id in ("home", "insert", "draw", "design", "layout", "view", "help"):
            app.toolbar.button(tab_id).click()
            _flush()
            heights.append(app.toolbar._bodies_scroll.height())
        assert len(set(heights)) == 1
        assert heights[0] >= 106

        help_dlg = app.open_about_guide_dialog(initial_tab="guide")
        assert help_dlg.dialog.isVisible() is True
        assert help_dlg.dialog.windowTitle() == "User Guide & About"
        tabs = help_dlg.dialog.findChild(QWidget, "sw-about-tabs")
        assert tabs is not None and tabs.count() == 6
        help_dlg.close()
    finally:
        reset_preference_store()
        app.destroy()


def test_wave4_ui_mobile_landscape_hides_review_and_fits_width() -> None:
    """Phone landscape keeps collapsed ribbon accessible, hides review clutter, and fits width."""
    reset_preference_store()
    doc = DocumentBuilder.create().paragraph("Mobile landscape framing").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        _flush()

        app.window.resize(640, 360)
        app.apply_responsive_layout(640, 360, touch_sim=True)
        _flush()

        assert app.toolbar.isVisible() is True
        assert app.toolbar._collapsed is True
        assert app.toolbar._title_bar.isVisible() is False
        assert app.toolbar._header_review.isVisible() is False
        assert app.view.layer.get_zoom() < 0.99
    finally:
        reset_preference_store()
        app.destroy()


def test_wave4_ui_backstage_home_slider_and_embedded_options(tmp_path: Path) -> None:
    """Backstage Home uses a horizontal slider; embedded Options uses horizontal pills."""
    reset_preference_store()
    doc = DocumentBuilder.create().paragraph("Backstage integration").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        _flush()

        handle = app.open_start_screen(page="home")
        _flush()
        labels_text = [lbl.text() for lbl in handle.dialog.findChildren(QLabel)]
        assert not any("Start a new document from a template" in t for t in labels_text)
        sliders = handle.dialog.findChildren(QScrollArea, "sw-start-tpl-slider")
        assert len(sliders) >= 1

        handle.dialog.select_page("export")
        _flush()
        export_btns = [
            b.text()
            for b in handle.dialog.findChildren(QPushButton)
            if b.objectName().startswith("sw-backstage-export-")
        ]
        assert export_btns and not any(t.startswith("Export ") for t in export_btns)

        sample = tmp_path / "recent_sample.docx"
        sample.write_bytes(b"")
        record_recent_document(sample)
        assert read_recent_documents() == (str(sample),)

        app.open_start_screen(page="options")
        _flush()
        opt = handle.dialog._options_page
        assert opt is not None
        assert opt._rail_scroll.isVisible() is False
        assert opt._compact_strip.isVisible() is True
        assert opt.findChild(QComboBox, "sw-set-cat-combo") is None

        cat_btns = opt.findChildren(QPushButton, "sw-set-cat-btn")
        cat_items = [b.text() for b in cat_btns]
        assert "Save" in cat_items
        assert "CLI & MCP" in cat_items

        combos = opt.findChildren(QComboBox, "sw-set-combo")
        assert len(combos) >= 3
        recent_row = next((r for r in opt.rows if r.row_id == "sw-recent-enabled"), None)
        assert recent_row is not None
        clear_btn = opt.findChild(QPushButton, "sw-clear-recent-docs")
        assert clear_btn is not None
        clear_btn.click()
        assert read_recent_documents() == ()

        app.set_theme("dark")
        handle.dialog.select_page("print")
        _flush()
        print_page = handle.dialog._live_pages["print"]
        assert print_page.autoFillBackground() is True
        assert print_page.palette().color(QPalette.ColorRole.Window).name() == "#1e1f22"
        assert print_page._preview.palette().color(QPalette.ColorRole.Base).name() == "#18191c"

        handle.close()
    finally:
        reset_preference_store()
        app.destroy()


def test_wave4_ui_shortcuts_filter_and_style_manager_narrow_collapse() -> None:
    """Shortcuts filter narrows built-in groups and Manage Styles hides preview below 680px."""
    reset_preference_store()
    sc = show_shortcuts_cheatsheet(theme="light")
    try:
        assert len(sc.groups) == 8
        search = sc.dialog.findChild(QLineEdit, "sw-keys-search")
        assert search is not None
        search.setText("Zoom")
        _flush()
        assert sc.groups[6].widget.isVisible() is True  # View & Zoom
        assert sc.groups[0].widget.isVisible() is False  # Formatting
        search.setText("")
        _flush()
        assert sc.groups[0].widget.isVisible() is True
    finally:
        sc.close()

    doc = DocumentBuilder.create().paragraph("Style manager responsive test").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        _flush()
        ctl = app._ribbon_ctl
        assert ctl is not None
        ctl.open_style_manager()
        _flush()
        dlg = next(
            w
            for w in QApplication.topLevelWidgets()
            if w.objectName() == "sw-sm-modal" and w.isVisible()
        )
        preview = dlg.findChild(QWidget, "sw-sm-preview")
        assert preview is not None
        assert preview.isVisible() is True
        dlg.setMinimumWidth(0)
        dlg.setFixedWidth(560)
        dlg.resize(560, 520)
        _flush()
        assert preview.isVisible() is False
        dlg.close()
    finally:
        reset_preference_store()
        app.destroy()


def test_wave4_ui_mobile_ratios_9_16_and_21_9() -> None:
    """Phone 9:16 portrait and 21:9 landscape scale cleanly without min-width lock."""
    reset_preference_store()
    doc = DocumentBuilder.create().paragraph("Mobile multi-ratio check").build()
    app = mount_editor(doc, ribbon=True)
    app.set_platform_profile(ANDROID_PROFILE)
    try:
        app.window.show()
        _flush()

        # 9:16 portrait phone (360x640)
        app.window.resize(360, 640)
        app.apply_responsive_layout(360, 640, touch_sim=True)
        _flush()
        assert app.window.width() == 360
        assert app.toolbar.isVisible() is True

        # Backstage Options in 360x640 keeps horizontal rail + horizontal category slider
        handle = app.open_start_screen(page="options")
        _flush()
        assert handle.dialog._compact_rail is True
        opt = handle.dialog._options_page
        assert opt is not None
        assert opt._compact_strip.isVisible() is True
        assert app.window.width() == 360
        handle.close()

        # 21:9 phone landscape (840x360)
        app.window.resize(840, 360)
        app.apply_responsive_layout(840, 360, touch_sim=True)
        _flush()
        assert app.toolbar.isVisible() is True
        assert app.toolbar._collapsed is True
        assert app.view.viewport().height() / max(1, app.window.height()) >= 0.70
    finally:
        reset_preference_store()
        app.destroy()
