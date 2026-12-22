# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for UX polish, caching, layout, and Android manifest rules."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QBoxLayout, QComboBox, QPushButton, QScrollArea, QToolButton

from solidwriting.ui import i18n
from solidwriting.ui.backstage_about import AboutPage
from solidwriting.ui.main_window import mount_editor
from solidwriting.ui.mobile_sheet import configure_mobile_combo_popup
from solidwriting.ui.platform_profile import ANDROID_PROFILE
from solidwriting.ui.preference_store import MemoryPreferenceStore, set_preference_store
from solidwriting.ui.start_screen import (
    _TEMPLATE_THUMB_CACHE,
    _disk_thumb_path,
    _render_template_thumbnail,
    build_starter_document,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


def _flush(ticks: int = 4) -> None:
    for _ in range(ticks):
        QCoreApplication.processEvents()


def test_live_language_switch_translates_multiline_ribbon_captions(qapp: Any) -> None:
    del qapp
    store = MemoryPreferenceStore()
    set_preference_store(store)
    i18n.set_active_locale("en")
    editor = mount_editor(
        build_starter_document("report"), ribbon=True, theme_name="light"
    )
    try:
        editor.apply_interface_language("tr")
        _flush()
        draw_panel = editor.toolbar.panel("draw")
        design_panel = editor.toolbar.panel("design")
        assert draw_panel is not None and design_panel is not None
        draw_texts = {btn.text() for btn in draw_panel.findChildren(QToolButton)}
        design_texts = {btn.text() for btn in design_panel.findChildren(QToolButton)}
        assert "Şekil\nEkle" in draw_texts
        assert "Sayfa\nRengi" in design_texts
        assert "Sayfa\nKenarlıkları" in design_texts
    finally:
        editor.destroy()
        i18n.set_active_locale("en")


def test_settings_binary_switch_rows_stay_horizontal_on_mobile(qapp: Any) -> None:
    del qapp
    store = MemoryPreferenceStore()
    set_preference_store(store)
    i18n.set_active_locale("en")
    editor = mount_editor(
        build_starter_document("blank"),
        ribbon=True,
        theme_name="light",
        platform_profile=ANDROID_PROFILE,
    )
    try:
        editor.window.resize(390, 844)
        editor.window.show()
        editor.open_start_screen(page="options")
        _flush(6)
        assert editor._backstage is not None
        opts = editor._backstage._options_page
        assert opts is not None
        opts.resize(390, 844)
        _flush(4)
        keep_h_rows = [
            rl for rl in opts._row_layouts if bool(rl.property("sw-keep-horizontal"))
        ]
        assert keep_h_rows, "expected binary MaterialSwitch rows to stay horizontal"
        for rl in keep_h_rows:
            assert rl.direction() == QBoxLayout.Direction.LeftToRight
    finally:
        editor.destroy()


def test_android_manifest_supports_default_document_view_and_send() -> None:
    manifest = REPO_ROOT / "packaging" / "android" / "AndroidManifest.xml"
    root = ET.fromstring(manifest.read_text(encoding="utf-8"))
    activity = root.find("./application/activity")
    assert activity is not None
    view_mimes: set[str] = set()
    send_mimes: set[str] = set()
    for flt in activity.findall("intent-filter"):
        actions = {el.attrib[f"{ANDROID_NS}name"] for el in flt.findall("action")}
        data_els = flt.findall("data")
        schemes = {
            el.attrib[f"{ANDROID_NS}scheme"]
            for el in data_els
            if f"{ANDROID_NS}scheme" in el.attrib
        }
        mimes = {
            el.attrib[f"{ANDROID_NS}mimeType"]
            for el in data_els
            if f"{ANDROID_NS}mimeType" in el.attrib
        }
        if "android.intent.action.VIEW" in actions and "meshranium" not in schemes:
            assert "file" not in schemes
            assert schemes == {"content"}
            view_mimes.update(mimes)
        if "android.intent.action.SEND" in actions:
            send_mimes.update(mimes)
    required = {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.template",
        "application/vnd.oasis.opendocument.text",
        "application/rtf",
        "text/rtf",
        "text/markdown",
        "text/x-markdown",
        "text/plain",
    }
    assert required.issubset(view_mimes)
    assert required.issubset(send_mimes)


def test_home_templates_cap_at_ten_with_disk_cache(qapp: Any, tmp_path: Path) -> None:
    del qapp
    store = MemoryPreferenceStore()
    set_preference_store(store)
    _TEMPLATE_THUMB_CACHE.clear()
    thumb = _render_template_thumbnail("blank")
    assert not thumb.isNull()
    from solidwriting.ui.start_screen import StarterTemplate

    disk = _disk_thumb_path(StarterTemplate("blank", "", ""), "letter")
    assert disk is not None and disk.is_file()

    editor = mount_editor(
        build_starter_document("blank"), ribbon=True, theme_name="light"
    )
    try:
        editor.open_start_screen(page="home")
        _flush(6)
        assert editor._backstage is not None
        slider = editor._backstage.findChild(QScrollArea, "sw-start-tpl-slider")
        assert slider is not None
        assert len(slider.cards) == 10
    finally:
        editor.destroy()

    about = AboutPage("light")
    try:
        apache_btn = about.findChild(QPushButton, "sw-backstage-about-license")
        assert apache_btn is not None and apache_btn.icon().isNull()
        github_btn = about.findChild(QPushButton, "sw-backstage-about-github")
        assert github_btn is not None and not github_btn.icon().isNull()
    finally:
        about.deleteLater()

    combo = QComboBox()
    combo.addItems(["One", "Two", "Three"])
    configure_mobile_combo_popup(combo, mobile=True)
    view = combo.view()
    assert view is not None and bool(view.property("_swComboTouchScroll")) is True
    combo.deleteLater()
    del tmp_path
