# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Exercise Backstage print, recovery and headless document conversion."""

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import pymupdf
import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtWidgets import QFileDialog, QMessageBox

from solidwriting.editor.commands import insert_text
from solidwriting.formats.docx import write_docx
from solidwriting.model.document import Paragraph
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.recovery import RecoveryStore
from solidwriting.ui.backstage_print import PrintPreview
from solidwriting.ui.backstage_recover import RecoverPage


def test_backstage_print_preview_shows_ranges_and_exports_multiple_pages(
    build: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    doc = doc_of("First page", "Second page", "Third page")
    first, *rest = doc.blocks
    later = tuple(
        replace(block, style=replace(block.style, page_break_before=True))
        for block in rest if isinstance(block, Paragraph)
    )
    editor = build(doc=replace(doc, blocks=(first, *later)))
    editor.window.show()
    editor.open_print_preview()
    page = editor._backstage._stack.currentWidget()
    assert isinstance(page, PrintPreview)
    assert page._model.rowCount() == 3
    page.range.setText("4")
    assert not page.submit.isEnabled()
    page.range.setText("1, 3")
    assert page._model.rowCount() == 2
    page.n_up.setCurrentIndex(page.n_up.findData(2))
    assert page._model.rowCount() == 1
    page.copies.setValue(2)
    output = tmp_path / "printed.pdf"
    monkeypatch.setattr(
        QFileDialog, "getSaveFileName", staticmethod(lambda *_a: (str(output), "PDF"))
    )
    page.save_pdf_button.click()
    with pymupdf.open(output) as pdf:
        assert pdf.page_count == 2
    assert editor._save_path is None
    editor.close_start_screen()


def test_recovery_roundtrip_restores_draft_and_discard_removes_it(
    build: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("SOLIDWRITING_CONFIG_HOME", str(tmp_path))
    editor = build()
    store: RecoveryStore = editor.recovery_session().store
    synthetic_id = "a" * 32
    doc = doc_of("Recovery checkpoint")
    store.save(synthetic_id, "Draft", doc, {})
    editor.window.show()
    editor.open_start_screen(page="recover")
    view = editor._backstage._stack.currentWidget()
    assert isinstance(view, RecoverPage)
    assert "Recovery checkpoint" in view.list.item(0).text()
    view.restore_button.click()
    assert editor.current_plain_text() == "Recovery checkpoint"
    assert editor._save_path is None

    editor.open_start_screen(page="recover")
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    )
    view.discard_button.click()
    assert store.drafts() == ()
    editor.close_start_screen()

    caret = DocPosition(block_id="p0", offset=0)
    editor.set_selection(DocSelection(anchor=caret, focus=caret))
    editor.runtime.dispatch(insert_text("AutoRecovery "))
    session = editor.recovery_session()
    session.capture()
    assert session._job is not None
    session._job.result(timeout=3)
    assert store.drafts()[0].preview.startswith("AutoRecovery")


def test_backstage_template_uses_unsaved_copy(build: Any, tmp_path: Path) -> None:
    editor = build()
    path = tmp_path / "synthetic.dotx"
    path.write_bytes(write_docx(doc_of("Template text")).bytes)
    assert editor.open_template_copy(path)
    assert editor.current_plain_text() == "Template text"
    assert editor._save_path is None


def test_recover_page_phone_description_and_actions_reflow(
    qapp: Any, tmp_path: Path
) -> None:
    from PySide6.QtCore import QPoint
    from PySide6.QtWidgets import QVBoxLayout, QWidget

    store = RecoveryStore(tmp_path)
    for width, height in ((360, 640), (390, 844)):
        host = QWidget()
        layout = QVBoxLayout(host)
        layout.setContentsMargins(0, 0, 0, 0)
        page = RecoverPage(store, lambda _draft_id: None, theme="light")
        layout.addWidget(page)
        host.resize(width, height)
        host.show()
        qapp.processEvents()
        qapp.processEvents()
        try:
            assert page.layout() is page._root_layout
            assert page._actions.parent() is page._card.layout()
            page.apply_theme("dark")
            page.refresh()
            page.apply_theme("light")
            page.refresh()
            host.resize(width + 20, height)
            host.resize(width, height)
            qapp.processEvents()
            assert page.layout() is page._root_layout
            assert page._actions.parent() is page._card.layout()
            assert page.width() <= width + 1
            assert page._compact is True
            subtitle = page._subtitle
            assert subtitle.width() >= page.width() - 40
            assert subtitle.height() <= 64
            restore_pos = page.restore_button.mapTo(page, QPoint(0, 0))
            discard_pos = page.discard_button.mapTo(page, QPoint(0, 0))
            assert (
                discard_pos.y()
                > restore_pos.y() + page.restore_button.height() - 1
            )
            assert restore_pos.x() >= 0
            assert restore_pos.x() + page.restore_button.width() <= page.width() + 1
            assert discard_pos.x() >= 0
            assert discard_pos.x() + page.discard_button.width() <= page.width() + 1
            assert page.restore_button.height() >= 44
            assert page.discard_button.height() >= 44
        finally:
            host.close()
            host.deleteLater()
            qapp.processEvents()

    host = QWidget()
    layout = QVBoxLayout(host)
    layout.setContentsMargins(0, 0, 0, 0)
    page = RecoverPage(store, lambda _draft_id: None, theme="light")
    layout.addWidget(page)
    host.resize(900, 700)
    host.show()
    qapp.processEvents()
    try:
        assert page._compact is False
        restore_pos = page.restore_button.mapTo(page, QPoint(0, 0))
        discard_pos = page.discard_button.mapTo(page, QPoint(0, 0))
        assert restore_pos.y() == discard_pos.y()
        assert discard_pos.x() < restore_pos.x()
        assert page._subtitle.mapTo(page, QPoint(0, 0)).x() == 24
    finally:
        host.close()
        host.deleteLater()
        qapp.processEvents()


def test_cli_batch_converts_multiple_local_documents(tmp_path: Path) -> None:
    first = tmp_path / "first.docx"
    first.write_bytes(write_docx(doc_of("First synthetic document")).bytes)
    second = tmp_path / "second.md"
    second.write_text("# Second synthetic document", encoding="utf-8")
    output = tmp_path / "output"
    run = subprocess.run(
        [sys.executable, "-m", "solidwriting.cli", "batch", "--format", "pdf", "--out-dir",
         str(output), str(first), str(second)],
        capture_output=True, text=True, check=False, timeout=60,
    )
    assert run.returncode == 0, run.stderr
    for name in ("first.pdf", "second.pdf"):
        assert (output / name).read_bytes().startswith(b"%PDF-")
    run = subprocess.run(
        [sys.executable, "-m", "solidwriting.cli", "stats", str(first)],
        capture_output=True, text=True, check=True, timeout=30,
    )
    assert json.loads(run.stdout)["words"] == 3
