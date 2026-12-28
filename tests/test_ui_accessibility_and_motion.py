# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Stage 5 regression tests for responsive layout, chevrons, themes, and mobile dialogs."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QScrollArea, QWidget

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.ui.main_window import mount_editor
from solidwriting.ui.native_theme import THEME_NAMES
from solidwriting.ui.preference_store import MemoryPreferenceStore, set_preference_store
from solidwriting.ui.start_screen import (
    BackstageOptions,
    BackstageView,
    _render_template_thumbnail,
)


def _flush() -> None:
    app = QApplication.instance()
    if app is not None:
        app.processEvents()


def test_wave5_phase1_min_width_360_zoom25_sharp_and_desktop_no_touch_handles() -> None:
    """Narrow desktop keeps 360px min-width, crisp 25% floor zoom, and no touch teardrops."""
    set_preference_store(MemoryPreferenceStore())
    doc = DocumentBuilder.create().paragraph("Phase 1 verification line").build()
    app = mount_editor(doc, ribbon=True)
    try:
        assert app.window.minimumWidth() == 360
        assert app.window.minimumSizeHint().width() <= 360

        app.window.resize(400, 700)
        app.window.show()
        app.apply_responsive_layout(400, 700, touch_sim=False)
        _flush()
        assert app._touch_controller.state.enabled is False
        assert app.toolbar._header_review.isVisible() is False

        app.set_zoom(0.25)
        app.set_zoom(0.10)  # Extra zoom-out at 25% floor must keep 0.25 scale on QGraphicsView
        _flush()
        assert app.view.layer.get_zoom() == pytest.approx(0.25, abs=1e-4)
        assert app.view.transform().m11() == pytest.approx(0.25, abs=1e-4)
    finally:
        set_preference_store(MemoryPreferenceStore())
        app.destroy()


def test_wave5_phase2_vector_chevrons_and_backstage_real_previews_and_360_recent() -> None:
    """Ribbon buttons avoid literal caret glyphs and Backstage shows real thumbnails cleanly."""
    set_preference_store(MemoryPreferenceStore())
    doc = DocumentBuilder.create().paragraph("Phase 2 ribbon check").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1360, 860)
        app.window.show()
        _flush()
        ctl = app._ribbon_ctl
        assert ctl is not None
        for node_id in ("home.clipboard.paste", "home.paragraph.paragraph-tools"):
            btn = ctl.items_by_id[node_id].widget
            assert isinstance(btn, QWidget)
            assert "\u25be" not in btn.text()  # type: ignore[attr-defined]
    finally:
        set_preference_store(MemoryPreferenceStore())
        app.destroy()

    bs = BackstageView(
        BackstageOptions(
            theme="dark",
            on_back=lambda: None,
            on_new_template=lambda _tid: None,
            on_open_file=lambda: None,
            on_open_recent=lambda _p: None,
        )
    )
    try:
        bs.resize(360, 640)
        bs.show()
        _flush()
        home_page = bs._pages["home"]
        home_lay = home_page.layout()
        if home_lay is not None:
            home_lay.activate()
        bs.grab()
        _flush()
        brand = bs.findChild(QWidget, "sw-backstage-brand")
        assert brand is not None and brand.isVisible() is True

        report_thumb = _render_template_thumbnail("report")
        assert not report_thumb.isNull()
        assert report_thumb.width() > 100 and report_thumb.height() > 120

        open_sel = home_page.findChild(QPushButton, "sw-start-open-selected")
        filter_box = home_page.findChild(QWidget, "sw-start-filter")
        assert open_sel is not None and filter_box is not None
        assert open_sel.y() > filter_box.geometry().bottom()
        assert not open_sel.geometry().intersects(filter_box.geometry())
        assert open_sel.mapTo(bs, open_sel.rect().bottomRight()).x() <= bs.width()
    finally:
        bs.close()


def test_wave5_phase3_five_themes_options_and_six_tab_about_guide() -> None:
    """All 5 themes, CLI/MCP Options controls, and 6-tab About/Guide work cleanly."""
    set_preference_store(MemoryPreferenceStore())
    doc = DocumentBuilder.create().paragraph("Phase 3 theme & help check").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(1280, 760)
        app.window.show()
        _flush()
        ctl = app._ribbon_ctl
        assert ctl is not None

        for theme_name in THEME_NAMES:
            ctl.set_theme_row_pref(theme_name)
            _flush()
            assert app.theme_name == theme_name

        ctl.open_settings()
        settings = ctl._settings_dlg
        assert settings is not None
        try:
            theme_row = settings.row("appearance.theme")
            assert theme_row is not None
            assert [b.text() for b in theme_row.buttons] == [
                "Light",
                "Dark",
                "High Contrast",
                "Frutiger Aero",
                "Classic 98",
                "Luna",
                "Aqua",
                "System",
            ]
            assert settings.row("appearance.palette") is None
            cli_nav = next(
                b
                for b in settings.window.findChildren(QPushButton)
                if b.accessibleName() == "CLI & MCP settings"
            )
            cli_nav.click()
            _flush()
            assert settings.window.findChild(QWidget, "sw-mcp-tools-table") is not None
            assert settings.window.findChild(QWidget, "sw-mcp-config-snippet") is not None
            assert settings.window.findChild(QPushButton, "sw-mcp-guide-btn") is not None
        finally:
            settings.close()

        about_h = app.open_about_guide_dialog(initial_tab="about")
        try:
            tabs = about_h.dialog.findChild(QWidget, "sw-about-tabs")
            assert tabs is not None and tabs.count() == 6  # type: ignore[attr-defined]
            cards = about_h.dialog.findChildren(QLabel)
            assert any(lbl.pixmap() and not lbl.pixmap().isNull() for lbl in cards)
        finally:
            about_h.close()
    finally:
        set_preference_store(MemoryPreferenceStore())
        app.destroy()


def test_wave5_phase4_mobile_clamped_dialogs_and_style_manager_switcher() -> None:
    """Dialogs clamp inside 360x640 windows and Style Manager exposes 3 mobile tabs."""
    set_preference_store(MemoryPreferenceStore())
    doc = DocumentBuilder.create().paragraph("Phase 4 mobile dialogs").build()
    app = mount_editor(doc, ribbon=True)
    try:
        app.window.resize(360, 640)
        app.window.show()
        app.window.activateWindow()
        app.apply_responsive_layout(360, 640)
        _flush()
        ctl = app._ribbon_ctl
        assert ctl is not None

        for opener in (ctl.open_font_dialog, ctl.open_paragraph_dialog, ctl.open_page_layout):
            opener()
            _flush()
            dlg = next(
                w
                for w in QApplication.topLevelWidgets()
                if w.objectName().endswith("-modal") and w.isVisible()
            )
            assert dlg.width() <= 360
            assert dlg.height() <= 640
            assert dlg.findChild(QScrollArea) is not None
            dlg.close()
            _flush()

        ctl.open_style_manager()
        _flush()
        sm_dlg = next(
            w
            for w in QApplication.topLevelWidgets()
            if w.objectName() == "sw-sm-modal" and w.isVisible()
        )
        try:
            assert sm_dlg.width() <= 360
            mobile_bar = sm_dlg.findChild(QWidget, "sw-sm-mobile-tabs")
            assert mobile_bar is not None and mobile_bar.isVisible() is True
            preview = sm_dlg.findChild(QWidget, "sw-sm-preview")
            prev_tab = sm_dlg.findChild(QPushButton, "sw-sm-tab-preview")
            styles_tab = sm_dlg.findChild(QPushButton, "sw-sm-tab-styles")
            assert preview is not None and prev_tab is not None and styles_tab is not None
            assert preview.isVisible() is False
            prev_tab.click()
            _flush()
            assert preview.isVisible() is True
            styles_tab.click()
            _flush()
            assert sm_dlg.findChild(QWidget, "sw-sm-list").isVisible() is True  # type: ignore[union-attr]
        finally:
            sm_dlg.close()
    finally:
        set_preference_store(MemoryPreferenceStore())
        app.destroy()
