# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Localization catalogs, locale resolution/persistence, and Meshranium UI polish."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any
from uuid import uuid4

from e2e_helpers import build as build
from PySide6.QtNetwork import QLocalServer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.integrations.meshranium import MeshraniumPolicy
from solidwriting.integrations.meshranium.relay import (
    disable_relay_session,
    relay_session_active,
)
from solidwriting.ui import i18n
from solidwriting.ui.meshranium_connect import DiagnosticsPanel, EditorBridge
from solidwriting.ui.meshranium_consent_popup import (
    MeshraniumConsentPopup,
    MeshraniumConsentProposal,
)
from solidwriting.ui.native_theme import THEME_NAMES
from solidwriting.ui.preference_store import (
    JsonPreferenceStore,
    MemoryPreferenceStore,
    preference_store,
    set_preference_store,
)
from solidwriting.ui.ui_tokens import tokens_for

_PLACEHOLDER = re.compile(r"\{[a-zA-Z_][a-zA-Z0-9_]*\}")


def _endpoint(tmp_path: Path) -> tuple[str, QLocalServer.SocketOption]:
    if sys.platform == "win32":
        return (
            rf"\\.\pipe\solidwriting-ui-{uuid4().hex}",
            QLocalServer.SocketOption.NoOptions,
        )
    return (
        str(tmp_path / f"ui-{uuid4().hex}.sock"),
        QLocalServer.SocketOption.UserAccessOption,
    )


def _wait_for(predicate: Any, panel: DiagnosticsPanel, *, timeout_ms: int = 4000) -> None:
    waited = 0
    while waited <= timeout_ms:
        if predicate():
            return
        QTest.qWait(20)
        waited += 20
    assert predicate(), panel._reply_summary.text()


def test_catalogs_cover_every_supported_locale_with_exact_en_key_parity_and_placeholders() -> None:
    assert i18n.SUPPORTED_LOCALES[0] == "en"
    assert len(i18n.SUPPORTED_LOCALES) == 13
    assert set(i18n.SUPPORTED_LOCALES) == set(i18n.CATALOGS)
    assert {"tr", "de", "es", "fr", "ja", "ko", "pt_BR", "ru", "zh_CN"} <= set(
        i18n.SUPPORTED_LOCALES
    )
    assert {"az", "el", "rw"} <= set(i18n.SUPPORTED_LOCALES)
    # RTL locales stay advertised as detected but are not shipped as fake UI translations.
    assert "ar" not in i18n.SUPPORTED_LOCALES
    assert "he" not in i18n.SUPPORTED_LOCALES
    assert i18n.is_rtl_locale("ar") is True
    assert i18n.is_rtl_locale("he") is True

    en_keys = set(i18n.CATALOGS["en"])
    assert en_keys and all(en_keys)
    for tag in i18n.SUPPORTED_LOCALES:
        table = i18n.CATALOGS[tag]
        assert set(table) == en_keys, tag
        for key, value in table.items():
            assert value.strip(), (tag, key)
            assert set(_PLACEHOLDER.findall(value)) == set(_PLACEHOLDER.findall(key)), (
                tag,
                key,
            )
    for tag in i18n.SUPPORTED_LOCALES:
        if tag == "en":
            continue
        for key in ("Close", "Save", "Cancel", "Help"):
            assert i18n.tl(key, lang=tag) != key, (tag, key)
    assert i18n.tl("File", lang="de") == "Datei"
    assert i18n.tl("File", lang="tr") == "Dosya"
    assert i18n.tl("Recent documents", lang="tr") == "Son Kullan\u0131lanlar"
    assert i18n.tl("Apply", lang="ja") == "\u9069\u7528"
    assert i18n.tl("Save", lang="zh_CN") == "\u4fdd\u5b58"
    assert i18n.tl("Unknown new string", lang="fr") == "Unknown new string"
    assert i18n.catalog_for("pt-BR")["Apply"] == "Aplicar"


def test_locale_resolution_normalization_fallback_and_system_detection(
    monkeypatch: Any,
) -> None:
    assert i18n.normalize_locale_tag("pt-BR") == "pt_BR"
    assert i18n.normalize_locale_tag("pt_br") == "pt_BR"
    assert i18n.normalize_locale_tag("zh-cn") == "zh_CN"
    assert i18n.normalize_locale_tag("de-DE") == "de"
    assert i18n.normalize_locale_tag("en-US") == "en"
    assert i18n.normalize_locale_tag("tr_TR") == "tr"
    assert i18n.normalize_locale_tag("Turkish_T\u00fcrkiye") == "tr"
    assert i18n.normalize_locale_tag("Portuguese_Brazil") == "pt_BR"
    assert i18n.normalize_locale_tag("it-IT") is None
    assert i18n.normalize_locale_tag("ar") is None
    assert i18n.normalize_locale_tag("zh-TW") is None
    assert i18n.normalize_locale_tag("Chinese_Taiwan") is None
    assert i18n.normalize_locale_tag("Portuguese_Portugal") is None
    assert i18n.normalize_locale_tag("pt-PT") is None
    assert i18n.resolve_locale("xx-YY") == "en"
    assert i18n.resolve_locale(None) == "en"

    options = dict(i18n.locale_options())
    assert list(options) == list(i18n.SUPPORTED_LOCALES)
    assert options["tr"] == "T\u00fcrk\u00e7e"
    assert options["de"] == "Deutsch"
    assert options["ja"] == "\u65e5\u672c\u8a9e"
    assert options["pt_BR"] == "Portugu\u00eas (Brasil)"
    assert i18n.language_names() == options
    assert i18n.locale_name("zh-CN") == "\u4e2d\u6587"

    try:
        assert i18n.set_active_locale("de-DE") == "de"
        assert i18n.tl("File") == "Datei"
        assert i18n.get_active_locale() == "de"
        # Unsupported RTL locale falls back instead of mirroring an English shell.
        assert i18n.set_active_locale("ar") == "en"
        assert i18n.tl("File") == "File"
        assert i18n.set_active_locale("tr-TR") == "tr"
        assert i18n.tl("File") == "Dosya"
    finally:
        i18n.set_active_locale("en")

    for raw, expected in (
        (("Turkish_T\u00fcrkiye", "1254"), "tr"),
        (("de_DE", "UTF-8"), "de"),
        (("pt_BR.UTF-8", "UTF-8"), "pt_BR"),
        (("Chinese_China", "utf-8"), "zh_CN"),
        (("ar_EG", "UTF-8"), "en"),
        (("it_IT", "UTF-8"), "en"),
    ):
        monkeypatch.setattr(i18n.locale, "getlocale", lambda value=raw: value)
        assert i18n.detect_system_locale() == expected, raw
    monkeypatch.setattr(i18n.locale, "getlocale", lambda: ("C", None))
    monkeypatch.setenv("LANG", "el_GR.UTF-8")
    monkeypatch.delenv("LC_ALL", raising=False)
    monkeypatch.delenv("LC_MESSAGES", raising=False)
    assert i18n.detect_system_locale() == "el"
    monkeypatch.setenv("LANG", "C")
    assert i18n.detect_system_locale() == "en"



def test_main_seeds_first_launch_language_without_overwriting_saved_choice(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Production startup stores the OS locale once and preserves later choices."""
    from solidwriting import __main__ as entry
    from solidwriting.ui import preference_store as pref

    monkeypatch.setattr(pref, "preference_directory", lambda: tmp_path / "config")
    monkeypatch.setattr("solidwriting.diagnostics.install_crash_hooks", lambda: None)
    monkeypatch.setattr(i18n, "detect_system_locale", lambda: "de")
    seen: list[str | None] = []

    def _fake_run(_args: Any) -> int:
        seen.append(pref.preference_store().get_item(i18n.INTERFACE_LANGUAGE_KEY))
        return 0

    monkeypatch.setattr(entry, "_run_editor", _fake_run)
    assert entry.main([]) == 0
    assert seen == ["de"]
    saved_path = tmp_path / "config" / "preferences.json"
    assert JsonPreferenceStore(saved_path).get_item(i18n.INTERFACE_LANGUAGE_KEY) == "de"

    JsonPreferenceStore(saved_path).set_item(i18n.INTERFACE_LANGUAGE_KEY, "ja")
    assert entry.main([]) == 0
    assert seen == ["de", "ja"]
    assert JsonPreferenceStore(saved_path).get_item(i18n.INTERFACE_LANGUAGE_KEY) == "ja"

def test_interface_locale_persistence_and_editor_wiring(
    build: Any, monkeypatch: Any
) -> None:
    previous = preference_store()
    set_preference_store(MemoryPreferenceStore())
    try:
        monkeypatch.setattr(i18n.locale, "getlocale", lambda: ("de_DE", "UTF-8"))
        assert i18n.load_interface_locale() == "de"
        assert i18n.save_interface_locale("pt-BR") == "pt_BR"
        assert preference_store().get_item(i18n.INTERFACE_LANGUAGE_KEY) == "pt_BR"
        assert i18n.load_interface_locale() == "pt_BR"
        assert i18n.save_interface_locale("xx") == "en"
        assert preference_store().get_item(i18n.INTERFACE_LANGUAGE_KEY) == "en"
        assert i18n.stored_interface_locale() == "en"

        editor = build(doc=DocumentBuilder.create().paragraph("Locale wiring").build())
        editor.apply_interface_language("ja")
        assert editor.toolbar.button("home").text() == "\u30db\u30fc\u30e0"
        assert editor.toolbar.button("file").text() == "\u30d5\u30a1\u30a4\u30eb"
        assert (
            editor.toolbar.title_search.placeholderText()
            == "\u30b3\u30de\u30f3\u30c9\u3068\u30d8\u30eb\u30d7\u3092\u691c\u7d22..."
        )
        editor.set_editor_setting("sw-interface-language", "de")
        assert preference_store().get_item(i18n.INTERFACE_LANGUAGE_KEY) == "de"
        assert editor.toolbar.button("home").text() == "Start"
        assert (
            editor.toolbar.title_search.placeholderText()
            == "Befehle und Hilfe durchsuchen..."
        )
        # A fresh editor reads the persisted language back during ribbon build.
        second = build(doc=DocumentBuilder.create().paragraph("Second").build())
        assert second.toolbar.button("home").text() == "Start"
        assert i18n.get_active_locale() == "de"
    finally:
        i18n.set_active_locale("en")
        set_preference_store(previous)


def test_meshranium_panel_defaults_off_toggle_and_human_status(
    build: Any, tmp_path: Path, qapp: Any
) -> None:
    disable_relay_session()
    editor = build()
    endpoint, option = _endpoint(tmp_path)
    bridge = EditorBridge(editor, editor, endpoint=endpoint, socket_options=option)
    editor._meshranium_bridge = bridge
    panel = DiagnosticsPanel(bridge, theme="light")
    panel.resize(760, 1000)
    panel.show()
    qapp.processEvents()
    try:
        assert bridge.enabled is False
        assert bridge.listening is False
        assert panel._state_pill.text() == "Off"
        assert panel.pipe_status.text() == "Off. Nothing is listening on this device."
        assert panel._toggle_btn.isChecked() is False
        assert panel._toggle_btn.accessibleName() == "Turn On Meshranium Connect"
        assert panel._ping_button.isEnabled() is False
        assert panel._disable_relay_button.isEnabled() is False
        assert "Off" in panel.relay_session_status.text()
        assert panel._reply_summary.text() == "No tests run yet."
        assert panel.findChild(QWidget, "sw-meshranium-advanced-toggle") is None
        assert panel.findChild(QWidget, "sw-meshranium-connect-card") is not None
        assert panel.findChild(QWidget, "sw-meshranium-mobile-card") is not None
        assert not any(
            "demo" in button.text().lower()
            for button in panel.findChildren(type(panel._toggle_btn))
        )

        panel._toggle_btn.click()
        _wait_for(lambda: bridge.listening, panel)
        assert preference_store().get_item("sw-meshranium-enabled") == "on"
        assert panel._state_pill.text() == "Listening"
        assert panel.pipe_status.text().startswith("Listening.")
        assert panel._toggle_btn.isChecked() is True
        assert panel._toggle_btn.accessibleName() == "Turn Off Meshranium Connect"
        assert panel._ping_button.isEnabled() is True
        assert endpoint in panel.pipe_status.toolTip()

        bridge.policy.set_app_allowed("solidwriting", True)
        panel._ping_button.click()
        _wait_for(lambda: panel._reply_summary.text().startswith("Connection works."), panel)
        assert panel._reply_summary.text().startswith("Connection works.")

        panel._toggle_btn.click()
        _wait_for(lambda: not bridge.listening, panel)
        assert preference_store().get_item("sw-meshranium-enabled") == "off"
        assert panel._state_pill.text() == "Off"
        assert panel._ping_button.isEnabled() is False
        assert panel._toggle_btn.isChecked() is False
        assert panel._toggle_btn.accessibleName() == "Turn On Meshranium Connect"
    finally:
        disable_relay_session()
        panel.close()
        bridge.shutdown()
        editor.window.close()


def test_meshranium_panel_error_consent_and_localized_copy(
    build: Any, tmp_path: Path, qapp: Any
) -> None:
    disable_relay_session()
    editor = build()
    endpoint, option = _endpoint(tmp_path)
    bridge = EditorBridge(
        editor, editor, endpoint=endpoint, socket_options=option, policy=MeshraniumPolicy()
    )
    editor._meshranium_bridge = bridge
    panel = DiagnosticsPanel(bridge, theme="light")
    panel.resize(760, 1000)
    panel.show()
    qapp.processEvents()
    try:
        panel._send_doc_button.click()
        qapp.processEvents()
        assert panel._reply_summary.text() == (
            "The local relay is off. Turn on a relay session to send the document."
        )

        panel._enable_relay_button.click()
        qapp.processEvents()
        assert relay_session_active() is True
        assert "Active" in panel.relay_session_status.text()
        assert "127.0.0.1" in panel.relay_session_status.text()
        assert panel._enable_relay_button.isEnabled() is False
        assert panel._disable_relay_button.isEnabled() is True
        panel._disable_relay_button.click()
        qapp.processEvents()
        assert relay_session_active() is False
        assert "Off" in panel.relay_session_status.text()

        panel._perm_checks["mobile"].click()
        qapp.processEvents()
        assert bridge.policy.allowed_apps["mobile"] is True
        saved_permissions = json.loads(
            preference_store().get_item("sw-meshranium-permissions") or "{}"
        )
        assert saved_permissions["allowed_apps"]["mobile"] is True

        i18n.set_active_locale("de")
        panel.apply_language()
        qapp.processEvents()
        assert panel._ping_button.text() == "Verbindung testen"
        assert panel._send_doc_button.text() == "Aktives Dokument senden"
        assert panel._toggle_btn.accessibleName() == "Meshranium Connect einschalten"
        assert panel._state_pill.text() == "Aus"
        assert panel._reply_summary.text().startswith("Das lokale Relay ist aus.")
        assert panel._title_lbl.text() == "Meshranium Connect"
        assert panel._mobile_title_lbl.text() == "Meshranium Mobile"
    finally:
        i18n.set_active_locale("en")
        disable_relay_session()
        panel.close()
        bridge.shutdown()
        editor.window.close()


def test_meshranium_panel_theme_and_responsive_columns(build: Any, qapp: Any) -> None:
    editor = build()
    endpoint, option = _endpoint(Path.cwd())
    bridge = EditorBridge(editor, editor, endpoint=endpoint, socket_options=option)
    panel = DiagnosticsPanel(bridge, theme="light")
    panel.resize(760, 1000)
    panel.show()
    qapp.processEvents()
    try:
        for theme in THEME_NAMES:
            panel.apply_theme(theme)
            sheet = panel.styleSheet()
            assert tokens_for(theme).surface_card in sheet
            assert tokens_for(theme).ink_primary in sheet
            assert tokens_for(theme).accent_fill in sheet
        panel.resize(340, 1000)
        qapp.processEvents()
        assert panel._compact is True
        panel.resize(760, 1000)
        qapp.processEvents()
        assert panel._compact is False
    finally:
        panel.close()
        bridge.shutdown()
        editor.window.close()


def test_meshranium_consent_popup_copy_and_localization(qapp: Any) -> None:
    parent = QWidget()
    parent.resize(900, 700)
    parent.show()
    qapp.processEvents()
    popup = MeshraniumConsentPopup(parent, theme="light")
    applied: list[str] = []
    undone: list[bool] = []

    def on_apply(target: str) -> str:
        applied.append(target)
        return "Added to the document."

    def on_undo() -> bool:
        undone.append(True)
        return True

    try:
        prop = MeshraniumConsentProposal(
            preview_token="tok-1",
            source_app="ukick",
            action="documentize",
            title="",
            preview_text="",
            targets=(
                ("new_document", "New Document"),
                ("append_end", "Append to Current Document"),
            ),
            default_target="append_end",
            on_apply=on_apply,
            on_undo=on_undo,
        )
        popup.present(prop)
        qapp.processEvents()
        assert popup._source_badge.text() == "uKick \u00b7 Meshranium"
        assert popup._title_lbl.text() == "Incoming Meshranium content"
        assert popup._preview_lbl.text() == "No preview available."
        assert popup._target_lbl.text() == "Target:"
        assert popup.apply_btn.text() == "Apply"
        assert popup.undo_btn.text() == "Undo"
        assert popup.cancel_btn.text() == "Cancel"
        popup.apply_btn.click()
        qapp.processEvents()
        assert applied == ["append_end"]
        assert popup._status_lbl.text() == "Added to the document."
        assert popup.cancel_btn.text() == "Dismiss"
        assert popup.undo_btn.isEnabled() is True
        popup.undo_btn.click()
        qapp.processEvents()
        assert undone == [True]
        assert popup._status_lbl.text() == "Undone."
        assert popup.cancel_btn.text() == "Cancel"

        i18n.set_active_locale("tr")
        localized = MeshraniumConsentProposal(
            preview_token="tok-2",
            source_app="connect",
            action="prepare",
            title="Gelen taslak",
            preview_text="Merhaba",
            targets=(("new_document", "Yeni Belge"),),
            default_target="new_document",
            on_apply=lambda _target: "",
        )
        popup.present(localized)
        qapp.processEvents()
        assert popup.apply_btn.text() == "Uygula"
        assert popup.undo_btn.text() == "Geri Al"
        assert popup.cancel_btn.text() == "\u0130ptal"
        assert popup._preview_lbl.text() == "Merhaba"
        assert popup._target_lbl.text() == "Hedef:"
        assert popup._hint_lbl.text().startswith("Uygulamadan \u00f6nce g\u00f6zden ge\u00e7irin.")
        popup.apply_btn.click()
        qapp.processEvents()
        assert popup._status_lbl.text() == "Uyguland\u0131."
        assert popup.cancel_btn.text() == "Kapat"
    finally:
        i18n.set_active_locale("en")
        popup.close()
        parent.close()
        QApplication.processEvents()


def test_live_language_switch_retranslates_settings_modal_and_backstage_options(
    build: Any, qapp: Any
) -> None:
    from PySide6.QtWidgets import QLabel, QLineEdit, QPushButton

    from solidwriting.formats.builder import DocumentBuilder
    from solidwriting.ui.settings_window import SettingsWindow

    previous = preference_store()
    set_preference_store(MemoryPreferenceStore())
    i18n.set_active_locale("en")
    editor = build(doc=DocumentBuilder.create().build(), ribbon=True)
    try:
        assert editor._ribbon_ctl is not None
        editor.window.resize(1280, 820)
        editor.window.show()
        qapp.processEvents()

        # Open standalone Settings modal on Display (index 1) with a search query.
        editor._ribbon_ctl.open_settings()
        qapp.processEvents()
        modal = editor._ribbon_ctl._settings_dlg.window
        assert isinstance(modal, SettingsWindow)
        assert modal.windowTitle() == "Settings"
        assert modal.done_button.text() == "Done"
        assert modal._nav_buttons[0].text() == "General"
        assert modal._nav_buttons[1].text() == "Display"
        modal.search_input.setText("Display")
        modal._select_group(1)
        qapp.processEvents()

        i18n.set_active_locale("tr")
        qapp.processEvents()

        new_modal = editor._ribbon_ctl._settings_dlg.window
        assert isinstance(new_modal, SettingsWindow)
        assert new_modal is not modal
        assert new_modal.windowTitle() == "Ayarlar"
        assert new_modal.done_button.text() == "Tamam"
        assert new_modal._rail_title.text() == "AYARLAR"
        assert new_modal.search_input.placeholderText() == "Ayarları ara..."
        assert new_modal.search_input.text() == "Display"
        assert new_modal._content.currentIndex() == 1
        assert new_modal._nav_buttons[0].text() == "Genel"
        assert new_modal._nav_buttons[1].text() == "Görünüm"
        assert "General" in new_modal._leading_widgets or new_modal._author_row is not None
        assert "Meshranium" in new_modal._panel_widgets
        resets = [b.text() for b in new_modal.findChildren(QPushButton, "sw-set-reset")]
        assert resets and all(text == "Varsayılanlara sıfırla" for text in resets)

        # Embedded Backstage Options preserves search query and selected category.
        bs = editor.open_start_screen(page="options").dialog
        qapp.processEvents()
        opt_page = bs._options_page
        assert isinstance(opt_page, SettingsWindow)
        opt_page.search_input.setText("Görünüm")
        opt_page._select_group(1)
        qapp.processEvents()

        i18n.set_active_locale("en")
        qapp.processEvents()

        rebuilt_opt = bs._options_page
        assert isinstance(rebuilt_opt, SettingsWindow)
        assert rebuilt_opt.search_input.text() == "Görünüm"
        assert rebuilt_opt._content.currentIndex() == 1
        assert rebuilt_opt._nav_buttons[0].text() == "General"
        assert rebuilt_opt._nav_buttons[1].text() == "Display"

        # Home recent heading and search placeholder translate live too.
        bs.select_page("home")
        qapp.processEvents()
        recent_panel = bs.findChild(QWidget, "sw-start-recent-panel")
        assert recent_panel is not None
        recent_filter = recent_panel.findChild(QLineEdit, "sw-start-filter")
        assert recent_filter is not None
        assert recent_filter.placeholderText() == "Search recent files..."
        assert any(
            lbl.text() == "Recent documents" for lbl in recent_panel.findChildren(QLabel)
        )

        i18n.set_active_locale("tr")
        qapp.processEvents()
        recent_panel_tr = bs.findChild(QWidget, "sw-start-recent-panel")
        assert recent_panel_tr is not None
        recent_filter_tr = recent_panel_tr.findChild(QLineEdit, "sw-start-filter")
        assert recent_filter_tr is not None
        assert recent_filter_tr.placeholderText() == i18n.tl(
            "Search recent files...", lang="tr"
        )
        assert any(
            lbl.text() == i18n.tl("Recent documents", lang="tr")
            for lbl in recent_panel_tr.findChildren(QLabel)
        )
    finally:
        i18n.set_active_locale("en")
        editor.destroy()
        set_preference_store(previous)


def test_meshranium_settings_shows_only_connect_and_mobile_cards_and_retranslates(
    build: Any, tmp_path: Path, qapp: Any
) -> None:
    from PySide6.QtWidgets import QGroupBox

    disable_relay_session()
    editor = build()
    endpoint, option = _endpoint(tmp_path)
    bridge = EditorBridge(editor, editor, endpoint=endpoint, socket_options=option)
    panel = DiagnosticsPanel(bridge, theme="light")
    try:
        panel.resize(760, 600)
        panel.show()
        qapp.processEvents()
        assert panel.findChild(QGroupBox) is None
        assert panel.findChild(QWidget, "sw-meshranium-advanced-toggle") is None
        assert panel.findChild(QWidget, "sw-meshranium-advanced-panel") is None
        assert panel.findChild(QWidget, "sw-meshranium-connect-card") is not None
        assert panel.findChild(QWidget, "sw-meshranium-mobile-card") is not None

        i18n.set_active_locale("tr")
        panel.apply_language()
        qapp.processEvents()
        assert panel._ping_button.text() == i18n.tl("Test Connection", lang="tr")
        assert panel._send_doc_button.text() == i18n.tl(
            "Send Active Document", lang="tr"
        )
    finally:
        i18n.set_active_locale("en")
        disable_relay_session()
        panel.close()
        bridge.shutdown()
        editor.window.close()


def test_live_language_switch_retranslates_system_menu_and_ribbon_controls(
    build: Any, qapp: Any
) -> None:
    from solidwriting.formats.builder import DocumentBuilder

    previous = preference_store()
    set_preference_store(MemoryPreferenceStore())
    i18n.set_active_locale("en")
    editor = build(doc=DocumentBuilder.create().build(), ribbon=True)
    try:
        editor.window.resize(1280, 820)
        editor.window.show()
        qapp.processEvents()
        assert editor._ribbon_ctl is not None
        assert editor.system_menu is not None
        assert editor._ribbon_ctl.tabs_by_id["home"].button.text() == "Home"
        assert editor.system_menu.menus["view"].title().replace("&", "") == i18n.tl(
            "View", lang="en"
        )

        i18n.set_active_locale("tr")
        qapp.processEvents()
        assert editor._ribbon_ctl.tabs_by_id["home"].button.text() == i18n.tl(
            "Home", lang="tr"
        )
        assert editor.system_menu.menus["view"].title().replace("&", "") == i18n.tl(
            "View", lang="tr"
        )
        assert editor.header_export_btn.text() == i18n.tl("Export", lang="tr")

        i18n.set_active_locale("en")
        qapp.processEvents()
        assert editor._ribbon_ctl.tabs_by_id["home"].button.text() == "Home"
        assert editor.system_menu.menus["view"].title().replace("&", "") == "View"
        assert editor.header_export_btn.text() == "Export"
    finally:
        i18n.set_active_locale("en")
        editor.destroy()
        set_preference_store(previous)
