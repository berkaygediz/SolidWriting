# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression coverage for Options consolidation, Meshranium and CLI/MCP surfaces."""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import QPoint
from PySide6.QtNetwork import QLocalServer
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTableWidget,
    QWidget,
)

from solidwriting.integrations.live_ipc import LIVE_MCP_ENDPOINT
from solidwriting.integrations.mcp_server import mcp_tool_catalog
from solidwriting.integrations.meshranium.relay import (
    disable_relay_session,
    relay_session_active,
)
from solidwriting.ui import i18n
from solidwriting.ui.meshranium_connect import DiagnosticsPanel, EditorBridge
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    preference_store,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.settings_support import (
    DEFAULT_AUTHOR_NAME,
    DEFAULT_PAGE_SIZE_OPTIONS,
    SAVE_FORMAT_OPTIONS,
    UI_SCALE_DEFAULT,
    UI_SCALE_PRESETS,
    ensure_templates_folder,
    normalize_ui_scale,
    open_templates_folder,
    page_size_setup_name,
    resolve_author_name,
    resolve_templates_folder,
    ui_scale_options,
)
from solidwriting.ui.start_screen import (
    read_recent_documents,
    record_recent_document,
)


@pytest.fixture(autouse=True)
def _isolated_preferences() -> Iterator[None]:
    set_preference_store(MemoryPreferenceStore())
    previous_locale = i18n.get_active_locale()
    i18n.set_active_locale("en")
    try:
        yield
    finally:
        i18n.set_active_locale(previous_locale)
        reset_preference_store()


def _open_window(editor: Any) -> Any:
    editor._ribbon_ctl.open_settings()
    handle = editor._ribbon_ctl._settings_dlg
    assert handle is not None
    return handle


def _active_labels(row: Any) -> list[str]:
    out: list[str] = []
    for button in row.buttons:
        if button.objectName() == "sw-set-switch":
            out.append("On" if button.property("sw_value") == "on" else "Off")
        elif button.property("active") is True:
            out.append(button.text())
    return out


def _endpoint(tmp_path: Path) -> tuple[str, QLocalServer.SocketOption]:
    if sys.platform == "win32":
        return (
            rf"\\.\pipe\solidwriting-release-{uuid4().hex}",
            QLocalServer.SocketOption.NoOptions,
        )
    return (
        str(tmp_path / f"release-{uuid4().hex}.sock"),
        QLocalServer.SocketOption.UserAccessOption,
    )


def test_ui_release_general_author_language_and_recent_row(
    build: Any, qapp: Any, tmp_path: Path
) -> None:
    editor = build(doc=doc_of("general options"))
    handle = _open_window(editor)
    try:
        qapp.processEvents()
        window = handle.window
        titles = [button.text() for button in window._nav_buttons]
        assert titles == ["General", "Display", "Proofing", "Save", "Meshranium", "CLI & MCP"]

        options = editor._ribbon_ctl._settings_options()
        groups = {group.title: group for group in options.groups}
        assert tuple(titles) == tuple(groups)
        general_ids = [row.id for row in groups["General"].rows]
        assert general_ids[:7] == [
            "sw-interface-language",
            "appearance.theme",
            "sw-dark-paper",
            "general.startup",
            "general.page-size",
            "sw-ui-scale",
            "sw-screen-paper",
        ]
        assert "sw-author-name" not in {row.id for group in options.groups for row in group.rows}
        assert "sw-high-contrast" not in {row.id for group in options.groups for row in group.rows}
        assert "sw-keytips-on-alt" not in general_ids
        assert "sw-smart-guides" not in general_ids
        assert "sw-smooth-zoom" not in general_ids

        page = window._content_pages[0].widget()
        assert page is not None
        author_row = page.findChild(QWidget, "sw-set-author-row")
        details = page.findChild(QWidget, "sw-set-author-details")
        card = page.findChild(QFrame, "sw-set-card")
        assert author_row is not None and details is not None and card is not None
        card_widgets: list[QWidget] = []
        card_layout = card.layout()
        assert card_layout is not None
        for index in range(card_layout.count()):
            item = card_layout.itemAt(index)
            widget = item.widget() if item is not None else None
            if widget is not None:
                card_widgets.append(widget)
        assert card_widgets[0] is author_row
        assert card_widgets[1] is details
        row_labels: list[str] = []
        for widget in card_widgets:
            if widget.objectName() != "sw-set-row":
                continue
            label = widget.findChild(QLabel, "sw-set-row-lab")
            if label is not None:
                row_labels.append(label.text())
        assert row_labels[:7] == [
            "Interface language",
            "Theme",
            "Dark page",
            "On startup",
            "Default page size",
            "Interface scale",
            "Screen paper color",
        ]

        author_input = window.findChild(QLineEdit, "sw-set-author-input")
        assert author_input is not None
        assert author_input.text() == DEFAULT_AUTHOR_NAME
        assert preference_store().get_item("sw-author-name") is None
        author_input.setText("Ada Lovelace")
        assert editor.get_author_name() == "Ada Lovelace"
        assert preference_store().get_item("sw-author-name") == "Ada Lovelace"
        review_author = editor.runtime._review_author()
        assert review_author.first_name == "Ada" and review_author.last_name == "Lovelace"

        reset = page.findChild(QPushButton, "sw-set-reset")
        assert reset is not None
        reset.click()
        qapp.processEvents()
        author_input = window.findChild(QLineEdit, "sw-set-author-input")
        assert author_input is not None and author_input.text() == DEFAULT_AUTHOR_NAME
        assert editor.get_author_name() == DEFAULT_AUTHOR_NAME

        clear_btn = page.findChild(QPushButton, "sw-clear-recent-docs")
        assert clear_btn is not None and clear_btn.text() == "Clear"
        recent_label = next(
            label for label in page.findChildren(QLabel) if label.text() == "Recent documents"
        )
        panel = clear_btn.parentWidget()
        assert panel is not None and recent_label.parentWidget() is panel
        label_pos = recent_label.mapTo(panel, QPoint(0, 0))
        button_pos = clear_btn.mapTo(panel, QPoint(0, 0))
        assert label_pos.x() < button_pos.x()
        assert button_pos.x() + clear_btn.width() <= panel.width() + 1
        record_recent_document(tmp_path / "recent.docx")
        assert read_recent_documents() != ()
        clear_btn.click()
        qapp.processEvents()
        assert read_recent_documents() == ()
    finally:
        handle.close()


def test_ui_release_general_defaults_page_size_scale_and_templates_folder(
    build: Any, qapp: Any, monkeypatch: Any, tmp_path: Path
) -> None:
    assert DEFAULT_AUTHOR_NAME and DEFAULT_AUTHOR_NAME != "SolidWriting User"
    assert resolve_author_name(None) == DEFAULT_AUTHOR_NAME
    assert resolve_author_name(f"  {DEFAULT_AUTHOR_NAME}  ") == DEFAULT_AUTHOR_NAME
    assert normalize_ui_scale("100") == UI_SCALE_DEFAULT
    assert normalize_ui_scale("49") == "50"
    assert normalize_ui_scale("999") == "200"
    assert normalize_ui_scale("not-a-number") == "100"
    assert {value for value, _label in ui_scale_options("85")} >= {
        *UI_SCALE_PRESETS,
        "85",
    }
    assert UI_SCALE_PRESETS[0] == "50" and UI_SCALE_PRESETS[-1] == "200"
    assert tuple(value for value, _label in DEFAULT_PAGE_SIZE_OPTIONS)[:2] == ("letter", "a4")
    assert "legal" in {value for value, _label in DEFAULT_PAGE_SIZE_OPTIONS}
    assert page_size_setup_name("tabloid") == "Tabloid"
    assert page_size_setup_name("bogus") is None
    assert tuple(value for value, _label in SAVE_FORMAT_OPTIONS)[:4] == (
        "docx",
        "docm",
        "odt",
        "ott",
    )
    assert {"docx", "odt", "rtf", "markdown", "html", "pdf"} <= {
        value for value, _label in SAVE_FORMAT_OPTIONS
    }

    missing = tmp_path / "templates-root" / "personal"
    assert resolve_templates_folder(str(missing)) == missing.resolve()
    created = ensure_templates_folder(str(missing))
    assert created == missing.resolve() and missing.is_dir()
    opened: list[Path] = []
    monkeypatch.setattr(
        "solidwriting.ui.settings_support.open_directory",
        lambda path: opened.append(path) or True,
    )
    assert open_templates_folder(str(missing)) is True
    assert opened == [missing.resolve()]

    editor = build(doc=doc_of("templates settings"))
    handle = _open_window(editor)
    try:
        qapp.processEvents()
        window = handle.window
        window._select_group(0)
        qapp.processEvents()
        page = window._content_pages[0].widget()
        assert page is not None
        folder_field = window.findChild(QLineEdit, "sw-templates-folder")
        resolved = window.findChild(QLabel, "sw-templates-folder-resolved")
        create_btn = window.findChild(QPushButton, "sw-templates-folder-create")
        open_btn = window.findChild(QPushButton, "sw-templates-folder-open")
        assert folder_field is not None and resolved is not None
        assert create_btn is not None and open_btn is not None
        assert resolved.text() == "No folder selected."
        assert create_btn.isEnabled() is False and open_btn.isEnabled() is False

        target = tmp_path / "new-templates"
        folder_field.setText(str(target))
        qapp.processEvents()
        create_btn.click()
        qapp.processEvents()
        assert target.is_dir()
        assert preference_store().get_item("sw-templates-folder") == str(target)
        assert str(target.resolve()) in resolved.text()
        assert create_btn.isEnabled() is False
        assert open_btn.isEnabled() is True

        monkeypatch.setattr(
            "solidwriting.ui.settings_fields.open_directory",
            lambda path: opened.append(path) or True,
        )
        open_btn.click()
        qapp.processEvents()
        assert opened[-1] == target.resolve()

        window.search_input.setText("templates folder")
        qapp.processEvents()
        assert window._nav_buttons[0].text() == "General"
        assert window._nav_buttons[0].isVisible() is True
        assert folder_field.isVisibleTo(page) is True
        window.search_input.clear()
        qapp.processEvents()

        row = handle.row("general.page-size")
        assert row is not None
        combo = row.wrap.findChild(QComboBox, "sw-set-combo")
        assert combo is not None
        assert [combo.itemData(i) for i in range(combo.count())] == [
            value for value, _label in DEFAULT_PAGE_SIZE_OPTIONS
        ]
        combo.setCurrentIndex(combo.findData("a4"))
        qapp.processEvents()
        assert preference_store().get_item("sw-default-page-size") == "a4"
        assert combo.currentData() == "a4"

        scale_row = handle.row("sw-ui-scale")
        assert scale_row is not None
        scale_combo = scale_row.wrap.findChild(QComboBox, "sw-set-combo")
        assert scale_combo is not None
        assert scale_combo.currentData() == "100"
        scale_combo.setCurrentIndex(scale_combo.findData("150"))
        qapp.processEvents()
        assert preference_store().get_item("sw-ui-scale") == "150"
        assert scale_combo.currentData() == "150"
    finally:
        handle.close()


def test_ui_release_display_motion_defaults_and_control_types(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("display options"))
    handle = _open_window(editor)
    try:
        qapp.processEvents()
        options = editor._ribbon_ctl._settings_options()
        groups = {group.title: group for group in options.groups}
        display_ids = [row.id for row in groups["Display"].rows]
        assert display_ids[:9] == [
            "view.smooth-scroll",
            "sw-caret-blink",
            "sw-animation-effects",
            "sw-smooth-caret",
            "sw-smooth-zoom",
            "sw-mobile-density",
            "sw-touch-sim",
            "sw-keytips-on-alt",
            "sw-smart-guides",
        ]
        for row_id in (
            "sw-caret-blink",
            "sw-animation-effects",
            "sw-smooth-caret",
            "sw-smooth-zoom",
        ):
            assert options.defaults[row_id] == "on"
        assert options.defaults["sw-keytips-on-alt"] == "off"
        assert options.defaults["sw-smart-guides"] == "on"
        assert options.defaults["sw-touch-sim"] == "off"
        for row_id in (
            "sw-caret-blink",
            "sw-animation-effects",
            "sw-smooth-caret",
            "sw-smooth-zoom",
            "sw-smart-guides",
        ):
            row = handle.row(row_id)
            assert row is not None
            assert _active_labels(row) == ["On"]
        keytips = handle.row("sw-keytips-on-alt")
        assert keytips is not None and _active_labels(keytips) == ["Off"]

        ruler_units = handle.row("view.ruler-unit")
        assert ruler_units is not None
        assert ruler_units.wrap.findChild(QComboBox, "sw-set-combo") is not None
        blink = handle.row("sw-caret-blink")
        assert blink is not None and blink.wrap.findChild(QComboBox, "sw-set-combo") is None
        assert "Accessibility" not in groups and "Advanced" not in groups
        assert "sw-high-contrast" not in {
            row.id for group in options.groups for row in group.rows
        }
    finally:
        handle.close()


def test_ui_release_proofing_save_and_high_contrast_consolidation(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("proofing save options"))
    handle = _open_window(editor)
    try:
        qapp.processEvents()
        window = handle.window
        options = editor._ribbon_ctl._settings_options()
        groups = {group.title: group for group in options.groups}
        assert list(groups) == [
            "General",
            "Display",
            "Proofing",
            "Save",
            "Meshranium",
            "CLI & MCP",
        ]
        assert "Language" not in groups
        assert "Accessibility" not in groups
        assert "Advanced" not in groups

        proofing_ids = [row.id for row in groups["Proofing"].rows]
        assert proofing_ids[0] == "sw-proof-language"
        assert {"sw-proof-language", "sw-proof-spell", "sw-proof-grammar"} <= set(proofing_ids)
        proofing_language_spec = next(
            row for row in groups["Proofing"].rows if row.id == "sw-proof-language"
        )
        assert [value for value, _label in proofing_language_spec.options] == [
            "en_US",
            "az_AZ",
            "de_DE",
            "el_GR",
            "es_ES",
            "fr_FR",
            "ja_JP",
            "ko_KR",
            "pt_BR",
            "ru_RU",
            "rw_RW",
            "tr_TR",
            "zh_CN",
        ]
        proofing_language = handle.row("sw-proof-language")
        assert proofing_language is not None
        assert proofing_language.wrap.findChild(QComboBox, "sw-set-combo") is not None

        window._select_group(2)
        qapp.processEvents()
        proofing_page = window._content_pages[2].widget()
        assert proofing_page is not None
        dictionaries = window.findChild(QLineEdit, "sw-dictionaries-folder")
        custom_words = window.findChild(QPlainTextEdit, "sw-dictionary-words")
        assert dictionaries is not None and custom_words is not None
        assert dictionaries.isVisibleTo(proofing_page) is True
        assert custom_words.isVisibleTo(proofing_page) is True

        save_ids = [row.id for row in groups["Save"].rows]
        assert save_ids[0] == "sw-default-save-format"
        assert save_ids[-2:] == [
            "sw-remove-personal-info",
            "sw-remove-save-timestamps",
        ]
        save_format_spec = next(
            row for row in groups["Save"].rows if row.id == "sw-default-save-format"
        )
        expected_formats = tuple(value for value, _label in SAVE_FORMAT_OPTIONS)
        assert tuple(value for value, _label in save_format_spec.options) == expected_formats
        save_format = handle.row("sw-default-save-format")
        assert save_format is not None
        save_combo = save_format.wrap.findChild(QComboBox, "sw-set-combo")
        assert save_combo is not None
        save_combo.setCurrentIndex(save_combo.findData("odt"))
        qapp.processEvents()
        assert preference_store().get_item("sw-default-save-format") == "odt"
        assert save_combo.currentData() == "odt"

        theme_spec = next(
            row for row in groups["General"].rows if row.id == "appearance.theme"
        )
        assert [value for value, _label in theme_spec.options] == [
            "light",
            "dark",
            "high_contrast",
            "frutiger_aero",
            "win98",
            "luna",
            "aqua",
            "system",
        ]
        assert handle.row("sw-high-contrast") is None
    finally:
        handle.close()


def test_ui_release_meshranium_compact_surface_and_advanced_disclosure(
    build: Any, qapp: Any, tmp_path: Path
) -> None:
    disable_relay_session()
    editor = build(doc=doc_of("meshranium release"))
    endpoint, option = _endpoint(tmp_path)
    bridge = EditorBridge(editor, editor, endpoint=endpoint, socket_options=option)
    editor._meshranium_bridge = bridge
    handle = None
    try:
        handle = _open_window(editor)
        qapp.processEvents()
        window = handle.window
        titles = [button.text() for button in window._nav_buttons]
        window._select_group(titles.index("Meshranium"))
        qapp.processEvents()
        panel = window.findChild(DiagnosticsPanel)
        assert panel is not None and panel.isVisibleTo(window)
        assert bridge.enabled is False and bridge.listening is False
        assert relay_session_active() is False

        assert panel.findChild(QWidget, "sw-meshranium-advanced-toggle") is None
        assert panel.findChild(QWidget, "sw-meshranium-advanced-panel") is None
        connect_card = panel.findChild(QWidget, "sw-meshranium-connect-card")
        mobile_card = panel.findChild(QWidget, "sw-meshranium-mobile-card")
        assert connect_card is not None and connect_card.isVisibleTo(panel) is True
        assert mobile_card is not None and mobile_card.isVisibleTo(panel) is True
        for widget in (
            panel._toggle_btn,
            panel._ping_button,
            panel._send_doc_button,
            panel._reply_summary,
            panel._usage_hint,
            panel._enable_relay_button,
            panel._disable_relay_button,
            panel._perm_checks["mobile"],
        ):
            assert widget.isVisibleTo(panel) is True
        assert "Meshranium Connect" in panel._usage_hint.text()
        assert "Meshranium Mobile" in panel._usage_hint.text()
        assert panel._perm_checks["mobile"].text() == "Meshranium Mobile"
        assert panel._perm_checks["mobile"].isChecked() is False
        assert panel._disable_relay_button.isEnabled() is False

        confirm = handle.row("sw-meshranium-confirm-files")
        lan = handle.row("sw-meshranium-lan")
        assert confirm is not None and _active_labels(confirm) == ["On"]
        assert lan is not None and _active_labels(lan) == ["Off"]
        assert editor._ribbon_ctl._settings_options().defaults["sw-meshranium-lan"] == "off"
    finally:
        disable_relay_session()
        if handle is not None:
            handle.close()
        bridge.shutdown()


def test_ui_release_cli_mcp_guidance_copy_and_off_defaults(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=doc_of("cli mcp release"))
    handle = _open_window(editor)
    try:
        qapp.processEvents()
        window = handle.window
        titles = [button.text() for button in window._nav_buttons]
        window._select_group(titles.index("CLI & MCP"))
        qapp.processEvents()
        guidance = window.findChild(QLabel, "sw-cli-reference")
        assert guidance is not None
        text = guidance.text()
        assert len(text) < 320
        assert "off by default" in text.casefold()
        assert "live_status" in text
        assert LIVE_MCP_ENDPOINT in guidance.toolTip()

        options = editor._ribbon_ctl._settings_options()
        cli_group = next(group for group in options.groups if group.title == "CLI & MCP")
        hints = {row.id: row.hint or "" for row in cli_group.rows}
        automation = handle.row("sw-automation-enabled")
        mcp = handle.row("sw-mcp-enabled")
        assert automation is not None and mcp is not None
        assert _active_labels(automation) == ["Off"]
        assert _active_labels(mcp) == ["Off"]
        assert "off by default" in hints["sw-automation-enabled"].casefold()
        assert "off by default" in hints["sw-mcp-enabled"].casefold()
        assert preference_store().get_item("sw-automation-enabled") is None
        assert preference_store().get_item("sw-mcp-enabled") is None
        live_bridge = getattr(editor, "_live_mcp_bridge", None)
        assert live_bridge is None or not live_bridge.is_running()

        snippet = window.findChild(QPlainTextEdit, "sw-mcp-config-snippet")
        assert snippet is not None
        expected = {
            "mcpServers": {
                "solidwriting": {
                    "command": "python",
                    "args": ["-m", "solidwriting.cli", "mcp"],
                }
            }
        }
        assert json.loads(snippet.toPlainText()) == expected
        copy_btn = window.findChild(QPushButton, "sw-mcp-copy-btn")
        guide_btn = window.findChild(QPushButton, "sw-mcp-guide-btn")
        assert copy_btn is not None and guide_btn is not None
        clipboard = QApplication.clipboard()
        assert clipboard is not None
        clipboard.setText("")
        copy_btn.click()
        qapp.processEvents()
        assert clipboard.text() == snippet.toPlainText()
        assert copy_btn.text() == "Copied!"
        guide_btn.click()
        qapp.processEvents()
        guide_text = clipboard.text()
        assert guide_text.startswith("SolidWriting MCP Guide:")
        assert "live_status" in guide_text and "live_insert_text" in guide_text
        assert guide_btn.text() == "Copied!"

        table = window.findChild(QTableWidget, "sw-mcp-tools-table")
        assert table is not None
        assert table.rowCount() == len(mcp_tool_catalog())
        assert table.horizontalHeaderItem(0).text() == "Tool"
        assert table.horizontalHeaderItem(1).text() == "Scope"
        assert table.horizontalHeaderItem(2).text() == "Description"
    finally:
        handle.close()


def test_settings_theme_change_preserves_scroll_position_and_width(
    build: Any, qapp: Any
) -> None:
    """Changing Theme in General keeps the vertical scroll offset and window width."""
    editor = build(doc=doc_of("theme scroll check"))
    handle = _open_window(editor)
    try:
        window = handle.window
        window.resize(412, 680)
        qapp.processEvents()
        general = window._content_pages[0]
        bar = general.verticalScrollBar()
        assert bar.maximum() > 0
        target = bar.maximum()
        bar.setValue(target)
        qapp.processEvents()
        before_scroll = bar.value()
        before_width = window.width()
        assert before_scroll > 0

        editor._ribbon_ctl.set_theme_row_pref("dark")
        qapp.processEvents()
        qapp.processEvents()
        general_dark = window._content_pages[0]
        assert general_dark.verticalScrollBar().value() == before_scroll
        assert window.width() == before_width

        editor._ribbon_ctl.set_theme_row_pref("light")
        qapp.processEvents()
        qapp.processEvents()
        general_light = window._content_pages[0]
        assert general_light.verticalScrollBar().value() == before_scroll
        assert window.width() == before_width
    finally:
        handle.close()


def test_mobile_options_theme_change_keeps_updates_enabled_and_rail_position(
    build: Any, qapp: Any
) -> None:
    """Changing Theme inside mobile Backstage Options never freezes updates or hides Options."""
    editor = build(doc=doc_of("mobile options theme"))
    editor.set_platform_profile("android")
    editor.window.resize(412, 860)
    editor.window.show()
    editor.open_start_screen(page="home")
    qapp.processEvents()
    bs = editor._backstage
    assert bs is not None
    bs._settings_btn.click()
    qapp.processEvents()
    opt = bs._options_page
    assert opt is not None
    theme_row = next(r for r in opt.rows if r.row_id == "appearance.theme")
    combo = theme_row.wrap.findChild(QWidget, "sw-set-combo")
    assert isinstance(combo, QComboBox)
    rail_before = bs._rail_scroll.horizontalScrollBar().value()
    combo.setCurrentIndex(1)
    qapp.processEvents()
    qapp.processEvents()
    assert opt._theme == "dark"
    assert opt.updatesEnabled() is True
    assert bs.updatesEnabled() is True
    assert bs._rail_scroll.horizontalScrollBar().value() > 0 or rail_before == 0

    bs._nav_buttons["home"].click()
    qapp.processEvents()
    bs._settings_btn.click()
    qapp.processEvents()
    assert bs._active_page == "options"
    assert bs._stack.currentWidget() is opt
    assert opt.isVisible() is True
    assert opt.updatesEnabled() is True


def test_ctrl_and_alt_backspace_delete_remove_whole_words(
    build: Any, qapp: Any
) -> None:
    """Ctrl/Alt + Backspace/Delete remove whole words cleanly and snap the caret."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent

    from solidwriting.model.position import DocPosition, DocSelection

    editor = build(doc=doc_of("alpha beta gamma delta"), ribbon=True)
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=10),
            focus=DocPosition(block_id="p0", offset=10),
        )
    )
    qapp.processEvents()

    def _send_key(key: int, mod: Qt.KeyboardModifier) -> None:
        ev = QKeyEvent(QKeyEvent.Type.KeyPress, key, mod, "")
        editor.handle_key_press(ev)
        qapp.processEvents()

    _send_key(Qt.Key.Key_Backspace, Qt.KeyboardModifier.ControlModifier)
    assert editor.runtime.doc.blocks[0].runs[0].text == "alpha  gamma delta"

    _send_key(Qt.Key.Key_Delete, Qt.KeyboardModifier.AltModifier)
    assert editor.runtime.doc.blocks[0].runs[0].text == "alpha  delta"

    _send_key(Qt.Key.Key_Backspace, Qt.KeyboardModifier.AltModifier)
    assert editor.runtime.doc.blocks[0].runs[0].text == " delta"


def test_dark_page_remaps_near_black_text_ink_for_readability() -> None:
    """Dark Page remaps near-black hex and rgb text inks, not only pure #000000."""
    from solidwriting.ui.renderer import _remap_ink_for_paper

    assert _remap_ink_for_paper("#000000", "#f5f5f5") == "#f5f5f5"
    assert _remap_ink_for_paper("#1a1a1a", "#f5f5f5") == "#f5f5f5"
    assert _remap_ink_for_paper("#202124", "#f5f5f5") == "#f5f5f5"
    assert _remap_ink_for_paper("rgb(28, 30, 34)", "#f5f5f5") == "#f5f5f5"
    assert _remap_ink_for_paper("#c0392b", "#f5f5f5") != "#f5f5f5"


def test_start_back_button_is_icon_only_and_print_mobile_shows_preview_first(
    build: Any, qapp: Any
) -> None:
    """Back button displays an icon only; mobile Print shows preview above controls."""
    from solidwriting.ui.backstage_print import PrintPreview

    editor = build(doc=doc_of("start back and print mobile"), ribbon=True)
    editor.open_start_screen(page="home")
    qapp.processEvents()
    bs = editor._backstage
    assert bs is not None
    assert bs._back_btn.text() == ""
    assert not bs._back_btn.icon().isNull()

    bs.select_page("print")
    editor.window.resize(390, 780)
    editor.window.show()
    qapp.processEvents()
    preview_page = bs._live_pages.get("print")
    assert isinstance(preview_page, PrintPreview)
    assert preview_page._adv_toggle.isVisibleTo(preview_page) is True
    assert preview_page._adv_box.isVisibleTo(preview_page) is False
    assert preview_page._preview.geometry().y() < preview_page._controls_host.geometry().y()
    preview_page._adv_toggle.setChecked(True)
    qapp.processEvents()
    assert preview_page._adv_box.isVisibleTo(preview_page) is True


def test_wheel_accumulates_target_and_moves_faster_per_notch(qapp: Any) -> None:
    """Consecutive wheel ticks accumulate onto the active animation target."""
    from PySide6.QtCore import QPoint, QPointF, Qt
    from PySide6.QtGui import QWheelEvent
    from PySide6.QtWidgets import QScrollArea, QWidget

    from solidwriting.ui.scroll_kinetics import KineticScrollController

    area = QScrollArea()
    inner = QWidget()
    inner.setFixedSize(400, 3000)
    area.setWidget(inner)
    area.resize(400, 400)
    area.show()
    qapp.processEvents()
    controller = KineticScrollController(area, horizontal=False, vertical=True)
    del controller
    sc = getattr(area, "_sw_kinetic_scroller", None)
    kc = sc if sc is not None else KineticScrollController(area, horizontal=False, vertical=True)

    def _wheel() -> QWheelEvent:
        return QWheelEvent(
            QPointF(100.0, 100.0),
            QPointF(100.0, 100.0),
            QPoint(0, 0),
            QPoint(0, -120),
            Qt.MouseButton.NoButton,
            Qt.KeyboardModifier.NoModifier,
            Qt.ScrollPhase.NoScrollPhase,
            False,
        )

    assert kc._handle_wheel(_wheel()) is True
    first_target = kc._anim_target
    assert first_target == 108
    assert kc._handle_wheel(_wheel()) is True
    assert kc._anim_target == 216
    area.close()


def test_settings_box_layout_restores_horizontal_after_narrow_resize(
    build: Any, qapp: Any
) -> None:
    """Widening Settings restores panel QHBoxLayouts that stacked when narrow."""
    from PySide6.QtWidgets import QBoxLayout

    editor = build(doc=doc_of("settings box layout restore"), ribbon=True)
    handle = _open_window(editor)
    try:
        win = handle.window
        panel = win._panel_widgets.get("Proofing")
        assert panel is not None
        win.resize(420, 720)
        qapp.processEvents()
        win.resize(840, 720)
        qapp.processEvents()
        horizontal_after_widen = [
            lay
            for lay in panel.findChildren(QBoxLayout)
            if lay.direction() == QBoxLayout.Direction.LeftToRight
            and not lay.property("sw-keep-horizontal")
        ]
        assert horizontal_after_widen
        assert not win._box_snapshots
    finally:
        handle.close()
