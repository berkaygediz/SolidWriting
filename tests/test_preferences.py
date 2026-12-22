# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Exercise preference migration, validation and live Backstage controls."""

import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel, QPushButton

from solidwriting.formats.document_input import load_document_bytes
from solidwriting.model.document import DocProperties
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.preference_store import JsonPreferenceStore
from solidwriting.ui.settings_window import SettingsWindow


def test_json_preferences_load_legacy_and_keep_unknown_keys(tmp_path: Path) -> None:
    file = tmp_path / "preferences.json"
    file.write_text('{"sw-theme": "dark", "future": {"key": 2}}', encoding="utf-8")
    store = JsonPreferenceStore(file)
    assert store.get_item("sw-theme") == "dark"
    assert store.get_item("future") is None
    store.set_item("sw-theme", "light")
    assert json.loads(file.read_text(encoding="utf-8")) == {
        "schema_version": 1, "preferences": {"sw-theme": "light", "future": {"key": 2}},
    }
    assert JsonPreferenceStore(file).get_item("sw-theme") == "light"


def test_backstage_options_search_and_reset_applies_defaults(
    build: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from solidwriting.ui import preference_store

    preferences = JsonPreferenceStore(tmp_path / "preferences.json")
    monkeypatch.setattr(preference_store, "_storage", preferences)
    editor = build()
    editor.window.show()
    editor.open_start_screen()
    backstage = editor._backstage
    backstage._settings_btn.click()
    page = backstage._options_page
    assert isinstance(page, SettingsWindow)
    assert backstage._stack.currentWidget() is page
    assert not page.isWindow()

    page.search_input.setText("smart punctuation")
    categories = [
        button.text() for button in page.findChildren(QPushButton, "sw-set-nav")
        if not button.isHidden()
    ]
    assert categories == ["Proofing"]
    row = next(row for row in page.rows if row.row_id == "sw-autocorrect")
    row.buttons[0].click()
    assert editor._auto_correct_enabled is False
    assert JsonPreferenceStore(preferences.path).get_item("sw-autocorrect") == "off"
    category = page._content.currentWidget()
    category.findChild(QPushButton, "sw-set-reset").click()
    assert editor._auto_correct_enabled is True
    assert JsonPreferenceStore(preferences.path).get_item("sw-autocorrect") == "on"

    page.search_input.setText("no such setting")
    empty = page._content.currentWidget()
    assert isinstance(empty, QLabel) and empty.text() == "No matching settings"
    page.done_button.click()
    assert editor.root_stack.currentWidget() is editor.editor_shell


def test_standalone_preferences_window_is_modal_and_searchable(build: Any) -> None:
    editor = build()
    editor._ribbon_ctl.open_settings()
    dialog = editor._ribbon_ctl._settings_dlg.window
    try:
        assert dialog.windowModality() == Qt.WindowModality.WindowModal
        dialog.search_input.setText("language of ribbon")
        assert dialog._content.currentIndex() >= 0
        assert dialog._content.currentWidget().findChild(QLabel, "sw-set-group-ttl").text() == (
            "General"
        )
    finally:
        dialog.close_window()


def test_phase5_live_settings_persist_rulers_and_proofing(
    build: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from solidwriting.ui import preference_store

    (tmp_path / "en_US.dic").write_text("2\nhello\nworld\n", encoding="utf-8")
    store = JsonPreferenceStore(tmp_path / "preferences.json")
    monkeypatch.setattr(preference_store, "_storage", store)
    editor = build(doc=doc_of("hello hello zzz"))
    editor._ribbon_ctl.open_settings()
    handle = editor._ribbon_ctl._settings_dlg
    try:
        handle.row("view.horizontal-ruler").buttons[0].click()
        assert editor.show_h_ruler is False
        editor.set_editor_setting("sw-dictionaries-folder", str(tmp_path))
        handle.row("sw-proof-spell").buttons[0].click()
        handle.row("sw-proof-grammar").buttons[0].click()
        caret = DocPosition(block_id="p0", offset=0)
        editor.set_selection(DocSelection(anchor=caret, focus=caret))
        editor._refresh_proofing()
        assert [mark.color for mark in editor._proofing_specs] == ["#3977cb", "#d64545"]
    finally:
        handle.close()

    monkeypatch.setattr(preference_store, "_storage", JsonPreferenceStore(store.path))
    reopened = build()
    reopened.apply_saved_view_preferences()
    assert reopened.show_h_ruler is False
    assert reopened._proofing_spelling and reopened._proofing_grammar


def test_phase5_dark_paper_is_display_only(build: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    from solidwriting.ui import preference_store

    monkeypatch.setattr(preference_store, "_storage", preference_store.MemoryPreferenceStore())
    editor = build()
    original = editor.runtime.doc
    editor.set_editor_setting("sw-dark-paper", "on")
    assert editor.view.layer.theme.screen_paper == "#25262a"
    assert editor.view.layer.theme.screen_paper_ink == "#f5f5f5"
    assert editor.runtime.doc is original
    editor.set_editor_setting("sw-dark-paper", "off")
    assert editor.view.layer.theme.screen_paper_ink is None


def test_phase5_save_privacy_preserves_previous_copy(
    build: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from solidwriting.ui import preference_store

    monkeypatch.setattr(preference_store, "_storage", preference_store.MemoryPreferenceStore())
    original = replace(doc_of("Example"), properties=DocProperties(
        title="Draft", creator="Example Author", created="2026-10-01T10:00:00Z",
    ))
    editor = build(doc=original)
    target = tmp_path / "example.docx"
    assert editor._save_bytes_to(target, "docx")
    before = target.read_bytes()
    for key in ("sw-save-backup", "sw-remove-personal-info", "sw-remove-save-timestamps"):
        editor.set_editor_setting(key, "on")
    assert editor._save_bytes_to(target, "docx")
    assert target.with_suffix(".docx.bak").read_bytes() == before
    saved = load_document_bytes(target.read_bytes(), target.name).doc.properties
    assert saved is not None and saved.title == "Draft"
    assert saved.creator is None and saved.created is None
    assert editor.runtime.doc.properties == original.properties
