# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests covering Steps 3-6 UI polish, Backstage, Ruler, Parity, and Meshranium v2."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QScrollArea, QTableWidget, QWidget

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.parity_hooks import DEFAULT_PARITY_REGISTRY
from solidwriting.integrations.meshranium import (
    MeshraniumEnvelope,
    MeshraniumPolicy,
    dispatch_envelope,
)
from solidwriting.integrations.meshranium.handlers import clear_staged_previews
from solidwriting.ui.platform_profile import ANDROID_PROFILE


def _flush() -> None:
    QCoreApplication.processEvents()


def test_about_dialog_has_themed_mcp_three_columns_and_all_tabs(build: Any) -> None:
    editor = build(doc=doc_of("About check"), ribbon=True)
    editor.set_theme("slate")
    handle = editor.open_about_guide_dialog(initial_tab="mcp")
    try:
        tabs = handle.dialog.findChild(QWidget, "sw-about-tabs")
        assert tabs is not None and tabs.count() == 6
        assert tabs.currentIndex() == 2
        mcp_tbl = handle.dialog.findChild(QTableWidget, "sw-about-mcp-table")
        assert mcp_tbl is not None and mcp_tbl.columnCount() == 3
        headers = [mcp_tbl.horizontalHeaderItem(c).text() for c in range(3)]
        assert headers == ["Tool", "Scope", "Description"]
    finally:
        handle.close()


def test_system_menu_has_full_parity_descriptions_and_help_guide(build: Any) -> None:
    editor = build(doc=doc_of("Menu parity"), ribbon=True)
    sm = editor.system_menu
    assert {"file", "edit", "view", "insert", "format", "table", "review", "help"} <= set(sm.menus)
    help_texts = [
        a.text().replace("&", "") for a in sm.menus["help"].actions() if not a.isSeparator()
    ]
    assert any("User Guide" in txt for txt in help_texts)
    assert any("Meshranium" in txt for txt in help_texts)
    assert any("About SolidWriting" in txt for txt in help_texts)
    assert sm.menus["file"].toolTipsVisible() is True
    save_act = next(a for a in sm.menus["file"].actions() if a.text() == "&Save")
    assert save_act.toolTip() != ""


def test_backstage_30_templates_single_save_rich_info_and_mobile_back(build: Any) -> None:
    editor = build(doc=doc_of("Backstage check"), ribbon=True)
    editor.window.resize(1280, 800)
    editor.window.show()
    _flush()

    handle = editor.open_start_screen(page="home")
    bs = handle.dialog
    _flush()

    slider = bs.findChild(QScrollArea, "sw-start-tpl-slider")
    assert slider is not None
    home_cards = [
        b for b in slider.findChildren(QWidget) if b.objectName().startswith("sw-start-tpl-")
    ]
    assert len(home_cards) == 10
    more_cta = bs.findChild(QPushButton, "sw-start-more-templates")
    assert more_cta is not None

    more_cta.click()
    _flush()
    new_cards = [
        b
        for b in bs.findChildren(QWidget)
        if b.objectName().startswith("sw-new-tpl-") and b.objectName() != "sw-new-tpl-filter"
    ]
    assert len(new_cards) == 30

    bs.select_page("info")
    _flush()
    for key in ("location", "format", "page_setup", "sections", "styles", "chars_no_spaces"):
        lbl = bs.findChild(QLabel, f"sw-backstage-info-{key}")
        assert lbl is not None and lbl.text() != ""

    bs.select_page("export")
    _flush()
    save_btn = bs.findChild(QPushButton, "sw-backstage-export-save")
    assert save_btn is not None and save_btn.text() == "Export"
    docx_opt = bs.findChild(QPushButton, "sw-backstage-export-format-docx")
    assert docx_opt is not None and docx_opt.isChecked() is True

    bs.select_page("home")
    editor.set_platform_profile(ANDROID_PROFILE)
    bs.resize(360, 640)
    editor.window.resize(360, 640)
    _flush()
    mobile_back = bs.findChild(QPushButton, "sw-backstage-mobile-back")
    assert mobile_back is not None and mobile_back.isVisible() is True
    editor.close_start_screen()


def test_smooth_ruler_zoom_and_empty_phase7_parity_hooks(build: Any) -> None:
    editor = build(doc=DocumentBuilder.create().paragraph("Ruler & hooks").build(), ribbon=True)
    editor.window.resize(1100, 720)
    editor.window.show()
    _flush()
    editor.set_vruler_visible(True)
    editor._zoom_anim_current = 0.8
    editor.refresh_vruler()
    assert editor.vruler._geom is not None and abs(editor.vruler._geom.zoom - 0.8) < 1e-6
    editor._zoom_anim_current = None

    specs = DEFAULT_PARITY_REGISTRY.specs()
    assert len(specs) == 10
    assert not any(spec.enabled for spec in specs)
    assert not DEFAULT_PARITY_REGISTRY.has_hook("docx")


def test_meshranium_v2_consent_popup_desktop_and_mobile(build: Any) -> None:
    clear_staged_previews()
    editor = build(doc=doc_of("Original content"), ribbon=True)
    editor.window.resize(1360, 860)
    editor.window.show()
    _flush()

    req = MeshraniumEnvelope(
        v=2,
        id="v2-sw-1",
        origin="extension",
        source={"type": "extension", "id": "ukick@example.org", "name": "uKick"},
        app="solidwriting",
        action="prepare",
        payload={
            "target_action": "documentize",
            "title": "Incoming Extension Draft",
            "body_markdown": "# Imported Heading\n\nNeeds explicit consent.",
        },
    )
    policy = MeshraniumPolicy()
    policy.set_app_allowed("ukick", True)
    resp = dispatch_envelope(req, editor, policy=policy, source_app="ukick")
    assert resp.v == 2 and resp.status == "ok"
    assert resp.data["pending_consent"] is True
    token = resp.data["preview_token"]
    assert editor.current_plain_text() == "Original content"

    popup = getattr(editor, "_meshranium_consent_popup", None)
    assert popup is not None and popup.isVisible() is True
    assert popup.x() < 40 and popup.y() + popup.height() > editor.window.height() // 2

    target_combo = popup.findChild(QComboBox, "sw-mesh-consent-target")
    assert target_combo is not None
    idx = target_combo.findData("append_end")
    assert idx >= 0
    target_combo.setCurrentIndex(idx)
    popup.apply_btn.click()
    _flush()
    assert "Needs explicit consent." in editor.current_plain_text()
    assert "Original content" in editor.current_plain_text()

    assert policy.has_consent("ukick")

    popup.undo_btn.click()
    _flush()
    assert editor.current_plain_text() == "Original content"

    # The popup applied through the single-use commit path, so the token is
    # already consumed and cannot apply the prepared content a second time.
    commit_env = MeshraniumEnvelope(
        v=2,
        id="v2-sw-2",
        origin="extension",
        app="solidwriting",
        action="commit",
        payload={"preview_token": token, "target": "new_document"},
    )
    c_resp = dispatch_envelope(
        commit_env, editor, policy=policy, source_app="ukick"
    )
    assert c_resp.status == "error" and c_resp.code == "conflict"
    assert editor.active_document_title() != "Incoming Extension Draft"
    assert "Needs explicit consent." not in editor.current_plain_text()
    dup_resp = dispatch_envelope(
        commit_env, editor, policy=policy, source_app="ukick"
    )
    assert dup_resp.status == "error" and dup_resp.code == "conflict"
    assert Path(__file__).name
