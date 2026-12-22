# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Offscreen tests for the first-run notice and diagnostics preview dialog."""

from __future__ import annotations

import zipfile
from pathlib import Path

import pytest

from solidwriting.ui.diagnostics_dialog import (
    DiagnosticsPreviewDialog,
    open_diagnostics_preview_dialog,
)
from solidwriting.ui.first_run_notice import (
    FirstRunNoticeDialog,
    maybe_show_first_run_notice,
    should_show_first_run_notice,
)
from solidwriting.ui.preference_store import (
    MemoryPreferenceStore,
    reset_preference_store,
    set_preference_store,
)


@pytest.fixture(autouse=True)
def _fresh_preferences() -> object:
    set_preference_store(MemoryPreferenceStore())
    yield None
    reset_preference_store()


def test_first_run_notice_shows_once_and_persists_dismissal(qapp: object) -> None:
    assert should_show_first_run_notice() is True

    dialog = maybe_show_first_run_notice()
    assert dialog is not None
    assert dialog.isModal() is False
    assert dialog.objectName() == "sw-first-run-notice"
    dialog.show()
    dialog.accept()

    assert should_show_first_run_notice() is False
    assert maybe_show_first_run_notice() is None


def test_first_run_notice_close_persists_seen_state(qapp: object) -> None:
    dialog = FirstRunNoticeDialog()
    dialog.show()
    dialog.close()
    assert should_show_first_run_notice() is False


def test_diagnostics_dialog_redacts_preview_and_writes_zip(
    qapp: object,
    tmp_path: Path,
) -> None:
    source = tmp_path / "sw-diag.log"
    source.write_text(
        "path C:" + "\\Users\\" + "alice\\Documents\\secret.txt\n"
        "contact alice@example.com on 192.168.1.20 serial ABC12345678\n",
        encoding="utf-8",
    )
    preview = open_diagnostics_preview_dialog(paths=[source])
    assert preview.objectName() == "sw-diagnostics-preview"
    shown = preview.text_edit.toPlainText()
    assert "alice@example.com" not in shown
    assert "192.168.1.20" not in shown
    assert "<EMAIL>" in shown
    assert "<PRIVATE_IP>" in shown

    destination = tmp_path / "diagnostics.zip"
    assert preview.save_to(destination) == destination
    assert preview.exported_path == destination
    with zipfile.ZipFile(destination) as archive:
        names = archive.namelist()
        assert "manifest.json" in names
        assert "logs/sw-diag.log" in names
        payload = archive.read("logs/sw-diag.log").decode("utf-8")
        assert "alice@example.com" not in payload


def test_open_diagnostics_preview_dialog_with_missing_file(qapp: object, tmp_path: Path) -> None:
    dialog = open_diagnostics_preview_dialog(paths=[tmp_path / "missing.log"])
    assert isinstance(dialog, DiagnosticsPreviewDialog)
    assert dialog.preview.entries == ()
