# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Dalga 2 UI/UX rework (title bar, 12+ tabs, Backstage, TR i18n)."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QDoubleSpinBox,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton,
)

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import iter_paragraphs
from solidwriting.model.units import pt_to_px
from solidwriting.ui.i18n import set_active_locale, tl
from solidwriting.ui.main_window import mount_editor
from solidwriting.ui.platform_profile import ANDROID_PROFILE, DESKTOP_PROFILE
from solidwriting.ui.preference_store import preference_store
from solidwriting.ui.start_screen import BackstageOptions, BackstageView
from solidwriting.ui.units import cm_to_px


def test_wave2_ui_rework_two_row_title_bar_and_mobile_narrow_guard() -> None:
    doc = DocumentBuilder.create().paragraph("Title bar test").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        QApplication.processEvents()
        QApplication.processEvents()
        title_bar = app.window.findChild(QLabel, "sw-doc-title-status")
        assert title_bar is not None
        assert title_bar.text().startswith("Untitled - ")
        assert "Saved" in title_bar.text()

        ctl = app._ribbon_ctl
        assert ctl is not None
        assert ctl._ribbon_palette_button is not None
        assert ctl._ribbon_palette_button.text() == ""
        assert ctl._overflow_btn is not None and not ctl._overflow_btn.isVisible()

        props_node = ctl.items_by_id["insert.controls.content-control-properties-content"]
        assert props_node.widget.isEnabled() is False
        assert props_node.widget.property("_swInkPinned") is True

        search_box = app.window.findChild(QLineEdit, "sw-title-search")
        assert search_box is not None
        # Desktop window owns document title; extra title bar stays hidden on desktop.
        assert app.toolbar._title_bar.isVisibleTo(app.window) is False
        assert app.toolbar._qat_slot.isVisibleTo(app.window) is True

        export_btn = app.window.findChild(QPushButton, "sw-header-export")
        assert export_btn is not None
        assert export_btn.text() == "Export"

        # Narrow desktop/touch-sim keeps the desktop title bar (no mobile chrome).
        app.apply_responsive_layout(
            384, 780, touch_sim=True, platform_profile=DESKTOP_PROFILE
        )
        assert app.toolbar._title_bar.isVisibleTo(app.window) is False

        # A mobile shell profile reveals the compact mobile document title strip.
        app.apply_responsive_layout(384, 780, platform_profile=ANDROID_PROFILE)
        assert app.toolbar._title_bar.isVisibleTo(app.window) is True

        # Restores cleanly on desktop width (title bar hidden again).
        app.apply_responsive_layout(
            1280, 820, touch_sim=False, platform_profile=DESKTOP_PROFILE
        )
        assert app.toolbar._title_bar.isVisibleTo(app.window) is False
    finally:
        app.destroy()


def test_wave2_ui_rework_new_tabs_layout_spins_and_dark_page() -> None:
    preference_store().set_item("sw-dark-paper", "off")
    doc = DocumentBuilder.create().paragraph("Tab rework test").build()
    app = mount_editor(doc, ribbon=True)
    try:
        ctl = app._ribbon_ctl
        assert ctl is not None
        for tab_id in ("draw", "help"):
            assert tab_id in ctl.tabs_by_id
            btn = app.toolbar.button(tab_id)
            assert btn is not None
            btn.click()
            assert app.toolbar.active_tab == tab_id
        for excluded in ("mailings", "citations"):
            assert excluded not in ctl.tabs_by_id
            assert app.toolbar.button(excluded) is None

        first_p = next(iter_paragraphs(app.runtime.doc))
        pos = DocPosition(first_p.id, 0)
        app.set_selection(DocSelection(pos, pos))

        # Layout live Paragraph spinboxes dispatch Indent and Spacing updates.
        app.toolbar.button("layout").click()
        indent_left = app.window.findChild(QDoubleSpinBox, "sw-layout-indent-left")
        space_after = app.window.findChild(QDoubleSpinBox, "sw-layout-space-after")
        assert indent_left is not None and space_after is not None
        indent_left.setValue(1.5)
        space_after.setValue(18.0)
        para = next(iter_paragraphs(app.runtime.doc))
        assert abs(para.style.indent_left_px - cm_to_px(1.5)) < 0.5
        assert abs(para.style.space_after_px - pt_to_px(18.0)) < 0.5

        # View -> Dark Page toggles sw-dark-paper and updates canvas paper.
        app.toolbar.button("view").click()
        dark_page_btn = app.window.findChild(QToolButton, "sw-view-dark-page")
        assert dark_page_btn is not None
        dark_page_btn.click()
        assert app.setting_value("sw-dark-paper", "off") == "on"
        assert app.view.layer.theme.screen_paper == "#25262a"
        dark_page_btn.click()
        assert app.setting_value("sw-dark-paper", "off") == "off"
    finally:
        preference_store().set_item("sw-dark-paper", "off")
        app.destroy()


def test_wave2_ui_rework_turkish_i18n_settings_and_backstage(tmp_path: Path) -> None:
    doc = DocumentBuilder.create().paragraph("Turkish i18n test").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.apply_interface_language("tr")
        expected_tabs = {
            "home": "Giri\u015f",
            "draw": "\u00c7iz",
            "design": "Tasar\u0131m",
            "layout": "D\u00fczen",
            "references": "Ba\u015fvurular",
            "review": "\u0130ncele",
            "view": "G\u00f6r\u00fcn\u00fcm",
            "help": "Yard\u0131m",
        }
        for tid, tr_label in expected_tabs.items():
            btn = app.toolbar.button(tid)
            assert btn is not None and btn.text() == tr_label
        for excluded in ("mailings", "citations"):
            assert app.toolbar.button(excluded) is None

        app.open_start_screen(page="home")
        autosave_btn = app.window.findChild(QAbstractButton, "sw-qat-autosave")
        assert autosave_btn is not None and autosave_btn.text() == "Otomatik Kaydet"
        app.close_start_screen()
        export_btn = app.window.findChild(QPushButton, "sw-header-export")
        assert export_btn is not None and export_btn.text() == "D\u0131\u015fa Aktar"

        # Settings include AutoSave row and Live MCP endpoint reference.
        ctl = app._ribbon_ctl
        assert ctl is not None
        opts = ctl._settings_options()
        row_ids = {r.id for g in opts.groups for r in g.rows}
        assert "sw-autosave" in row_ids
        cli_panel = opts.panels["CLI & MCP"]()
        cli_ref = cli_panel.findChild(QLabel, "sw-cli-reference")
        assert cli_ref is not None and "live_status" in cli_ref.text()

        # Backstage accent rail + localized greeting.
        backstage = BackstageView(
            BackstageOptions(
                theme="light",
                on_back=lambda: None,
                on_new_template=lambda _tid: None,
                on_open_file=lambda: None,
                on_open_recent=lambda _p: None,
            )
        )
        rail_color = backstage._rail.palette().window().color().name().lower()
        assert rail_color == "#f1f1ee"
        assert tl("Recent documents", lang="tr") == "Son Kullan\u0131lanlar"
        backstage.close()
    finally:
        app.apply_interface_language("en")
        set_active_locale("en")
        app.destroy()


def test_wave2_ui_rework_ribbon_menus_popovers_and_layout_arrange() -> None:
    """Verify v3 ribbon dropdown/menu buttons open clean popovers and gate properly."""
    doc = DocumentBuilder.create().paragraph("Ribbon v3 check").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        QApplication.processEvents()
        ctl = app._ribbon_ctl
        assert ctl is not None

        # Design Page Color uses a clickable _SelectMenuButton instead of raw combo stack.
        app.toolbar.button("design").click()
        color_btn = ctl.items_by_id["design.page-background.page-colour"].widget
        assert isinstance(color_btn, QToolButton)
        assert color_btn.isEnabled()
        color_btn.click()
        QApplication.processEvents()
        assert any(
            type(w).__name__ == "_Popover" and w.isVisible() for w in QApplication.topLevelWidgets()
        )
        ctl.close_pop()

        # Layout Margins opens popover and Arrange -> Selection Pane opens pane.
        app.toolbar.button("layout").click()
        margins_btn = ctl.items_by_id["layout.page-setup.margins"].widget
        assert isinstance(margins_btn, QToolButton)
        margins_btn.click()
        QApplication.processEvents()
        assert any(
            type(w).__name__ == "_Popover" and w.isVisible() for w in QApplication.topLevelWidgets()
        )
        ctl.close_pop()

        sel_pane_btn = next(
            ctl.items_by_id[iid].widget
            for iid in ctl.items("layout.arrange")
            if getattr(ctl.items_by_id[iid].widget, "text", lambda: "")().replace("\n", " ")
            == "Selection Pane"
        )
        assert sel_pane_btn.isEnabled()

        # Draw -> Thickness is disabled until a shape is selected.
        app.toolbar.button("draw").click()
        thickness_btn = next(
            ctl.items_by_id[iid].widget
            for iid in ctl.items("draw.drawing-tools")
            if "Thickness" in getattr(ctl.items_by_id[iid].widget, "text", lambda: "")()
        )
        assert thickness_btn.isEnabled() is False
    finally:
        app.destroy()
