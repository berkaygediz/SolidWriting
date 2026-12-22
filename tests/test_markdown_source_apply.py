# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Markdown source applies through the editor transaction and detects stale edits."""

from dataclasses import replace
from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtWidgets import QMessageBox, QPushButton

from solidwriting.editor.commands import insert_text
from solidwriting.model.document import DocProperties, RevisionDef
from solidwriting.model.position import DocPosition, DocSelection


def test_markdown_apply_preserves_document_undo_and_detects_conflicts(
    build: Any, monkeypatch: Any
) -> None:
    doc = replace(doc_of("Original"), properties=DocProperties(title="Document title"))
    editor = build(doc=doc)
    editor.window.show()
    overlay = editor.toggle_markdown_source(True)
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    )
    overlay._editor.setPlainText("# Updated\n\nNew body")
    next(button for button in overlay.findChildren(QPushButton)
         if button.text() == "Apply to Document").click()
    assert editor.current_plain_text() == "Updated\nNew body"
    assert editor.runtime.doc.properties == doc.properties
    editor.runtime.undo()
    assert editor.current_plain_text() == "Original"
    editor.runtime.redo()
    assert editor.current_plain_text() == "Updated\nNew body"
    caret = DocPosition(block_id=editor.runtime.doc.blocks[0].id, offset=0)
    editor.set_selection(DocSelection(anchor=caret, focus=caret))
    editor.runtime.dispatch(insert_text("Other "))
    overlay._editor.setPlainText("Stale edit")
    overlay._apply()
    assert editor.current_plain_text().startswith("Other Updated")
    assert "document changed" in editor.flash_item.text()


def test_markdown_apply_rechecks_document_after_confirmation(build: Any, monkeypatch: Any) -> None:
    editor = build(doc=doc_of("Original"))
    overlay = editor.toggle_markdown_source(True)
    overlay._editor.setPlainText("Replacement")

    def confirm_after_edit(*_args: Any, **_kwargs: Any) -> QMessageBox.StandardButton:
        caret = DocPosition(block_id=editor.runtime.doc.blocks[0].id, offset=0)
        editor.set_selection(DocSelection(anchor=caret, focus=caret))
        editor.runtime.dispatch(insert_text("Concurrent "))
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", staticmethod(confirm_after_edit))
    overlay._apply()
    assert editor.current_plain_text() == "Concurrent Original"
    assert "document or editing mode changed" in editor.flash_item.text()


def test_markdown_apply_rejects_persisted_revisions(build: Any, monkeypatch: Any) -> None:
    doc = replace(doc_of("Original"), revisions={"1": RevisionDef(kind="ins")})
    editor = build(doc=doc)
    overlay = editor.toggle_markdown_source(True)
    overlay._editor.setPlainText("Replacement")
    monkeypatch.setattr(
        QMessageBox, "question", staticmethod(lambda *_a, **_k: QMessageBox.StandardButton.Yes)
    )
    overlay._apply()
    assert editor.current_plain_text() == "Original"
    assert "tracked changes" in editor.flash_item.text()
