# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for content URI recent documents and async-open recents."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import build as build
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel, QListWidget, QPushButton

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    reset_preference_store,
    set_preference_store,
)
from solidwriting.ui.start_screen import (
    BackstageOptions,
    BackstageView,
    StartScreenOptions,
    read_recent_documents,
    record_recent_document,
    show_start_screen,
)

REAL_DOCX = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "fixtures"
    / "docx"
    / "00_real_word_basic.docx"
)
CONTENT_URI = "content://com.example.provider/docs/My%20Report.docx"
DOWNLOADS_SAF_URI = (
    "content://com.android.providers.downloads.documents/document/"
    "raw%3A%2Fstorage%2Femulated%2F0%2FDownload%2Fsw-pdf-native-test.docx"
)


@pytest.fixture(autouse=True)
def _preference_store() -> Any:
    set_preference_store(MemoryPreferenceStore())
    try:
        yield
    finally:
        reset_preference_store()


def _drive_until(predicate: Any, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.instance().processEvents()
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("timed out waiting for async open")


def test_record_recent_document_preserves_content_uri() -> None:
    record_recent_document(CONTENT_URI)
    record_recent_document(CONTENT_URI)
    assert read_recent_documents() == (CONTENT_URI,)


def test_start_screen_displays_and_opens_content_uri_without_exists_check() -> None:
    opened: list[str] = []
    handle = show_start_screen(
        StartScreenOptions(
            on_new_template=lambda _template: None,
            on_open_file=lambda: None,
            on_open_recent=opened.append,
            recent_paths=(CONTENT_URI,),
            verify_recent_exists=True,
            theme="light",
        )
    )
    try:
        recent = handle.dialog.findChild(QListWidget, "sw-start-recent")
        assert recent is not None and recent.count() == 1
        item = recent.item(0)
        assert "My Report.docx" in item.text()
        assert "content:/" not in item.text()
        recent.setCurrentRow(0)
        open_button = handle.dialog.findChild(QPushButton, "sw-start-open-selected")
        assert open_button is not None
        open_button.click()
        notice = handle.dialog.findChild(QLabel, "sw-start-notice")
        assert notice is None or not notice.isVisible()
        assert opened == [CONTENT_URI]
    finally:
        handle.close()


def test_start_screen_decodes_nested_saf_downloads_path_name() -> None:
    record_recent_document(DOWNLOADS_SAF_URI)
    handle = show_start_screen(
        StartScreenOptions(
            on_new_template=lambda _template: None,
            on_open_file=lambda: None,
            on_open_recent=lambda _path: None,
            recent_paths=(DOWNLOADS_SAF_URI,),
            theme="light",
        )
    )
    try:
        recent = handle.dialog.findChild(QListWidget, "sw-start-recent")
        assert recent is not None and recent.count() == 1
        text = recent.item(0).text()
        assert "sw-pdf-native-test.docx" in text
        assert "raw%3A" not in text
        assert "raw:/" not in text
    finally:
        handle.close()


def test_backstage_recents_decode_saf_uri_without_duplicate_paint_and_open() -> None:
    record_recent_document(DOWNLOADS_SAF_URI)
    opened: list[str] = []
    view = BackstageView(
        BackstageOptions(
            on_back=lambda: None,
            on_new_template=lambda _template: None,
            on_open_file=lambda: None,
            on_open_recent=opened.append,
        )
    )
    try:
        view.resize(360, 640)
        view.show()
        QApplication.instance().processEvents()
        recent = view.findChild(QListWidget, "sw-start-recent")
        assert recent is not None and recent.count() == 1
        item = recent.item(0)
        assert item.text() == ""
        assert item.data(Qt.ItemDataRole.UserRole) == DOWNLOADS_SAF_URI
        assert item.toolTip() == DOWNLOADS_SAF_URI
        row = recent.itemWidget(item)
        assert row is not None
        labels = [label.text() for label in row.findChildren(QLabel)]
        assert "sw-pdf-native-test.docx" in labels
        assert "DOCX" in labels
        assert all("raw%3A" not in label and "raw:/" not in label for label in labels)

        recent.setCurrentRow(0)
        open_button = view.findChild(QPushButton, "sw-start-open-selected")
        assert open_button is not None
        open_button.click()
        assert opened == [DOWNLOADS_SAF_URI]
        notice = view.findChild(QLabel, "sw-start-notice")
        assert notice is None or not notice.isVisible()

        view.select_page("open")
        open_list = view.findChild(QListWidget, "sw-backstage-open-list")
        assert open_list is not None and open_list.count() == 1
        open_text = open_list.item(0).text()
        assert "sw-pdf-native-test.docx" in open_text
        assert "raw%3A" not in open_text
    finally:
        view.close()
        view.deleteLater()


def test_install_import_result_records_content_uri_target_once(build: Any) -> None:
    editor = build()
    result = run_import(
        REAL_DOCX.read_bytes(), None, RunImportOpts(collect_media_bytes=True)
    )
    editor._install_import_result(  # noqa: SLF001 - recent recording seam under test
        result, REAL_DOCX, save_target=CONTENT_URI
    )
    assert read_recent_documents() == (CONTENT_URI,)


def test_async_open_records_recent_original_path_once(build: Any) -> None:
    editor = build()
    assert read_recent_documents() == ()
    assert editor.open_docx_path_async(REAL_DOCX) is True
    _drive_until(lambda: editor._open_worker is None)
    assert read_recent_documents() == (str(REAL_DOCX),)


def test_sync_open_records_recent_original_path_once(build: Any) -> None:
    editor = build()
    assert editor.open_docx_path(REAL_DOCX) is True
    assert read_recent_documents() == (str(REAL_DOCX),)


def test_android_content_uri_display_name_uses_remembered_provider_name(
    tmp_path: Path, monkeypatch: Any
) -> None:
    """Opaque msf: picker URIs resolve their provider name and .docm suffix."""
    import json

    from solidwriting.ui.android_entry import content_uri_display_name

    uri = "content://com.android.providers.downloads.documents/document/msf%3A1000000001"
    names = tmp_path / "content_uri_names.json"
    names.write_text(json.dumps({uri: "sw_android_test_2026.docm"}), encoding="utf-8")
    monkeypatch.setenv("SOLIDWRITING_CONTENT_URI_NAMES", str(names))
    name = content_uri_display_name(uri)
    assert name == "sw_android_test_2026.docm"
    assert Path(name).suffix == ".docm"
    monkeypatch.delenv("SOLIDWRITING_CONTENT_URI_NAMES", raising=False)
    assert content_uri_display_name("content://provider/document/report.docx") == "report.docx"
