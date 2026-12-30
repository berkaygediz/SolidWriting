# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""End-to-end regression tests for Stage 3 and Stage 4 workflow wiring."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtWidgets import QWidget

from solidwriting.editor.commands import insert_text
from solidwriting.editor.paragraph_tools import CitationSource
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import Paragraph, TableBlock
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import text_of_runs
from solidwriting.ui.phase3_dialogs import WatermarkConfig, WatermarkDialog
from solidwriting.ui.start_screen import BackstageOptions, BackstageView


def test_read_mode_locks_editing_hides_ribbon_and_restores(build: Any) -> None:
    editor = build(doc=doc_of("Read mode baseline"))
    p0 = editor.runtime.doc.blocks[0]
    assert isinstance(p0, Paragraph)
    end_pos = DocPosition(p0.id, len(text_of_runs(p0.runs)))
    editor.runtime.selection = DocSelection(anchor=end_pos, focus=end_pos)
    editor.window.show()
    before_text = editor.current_plain_text()

    assert editor.toggle_read_mode(True) is True
    assert editor.runtime.mode == "view"
    assert editor.ribbon.isHidden() is True
    assert editor._reading_mode_bar.isVisible() is True

    # Editing commands are blocked while Read Mode is active.
    editor.runtime.dispatch(insert_text("SHOULD NOT INSERT"))
    assert editor.current_plain_text() == before_text

    assert editor.toggle_read_mode(False) is False
    assert editor.runtime.mode == "edit"
    assert editor.ribbon.isVisible() is True
    assert editor._reading_mode_bar.isHidden() is True

    editor.runtime.dispatch(insert_text(" + edit"))
    assert " + edit" in editor.current_plain_text()


def test_watermark_persists_in_doc_undo_and_docx_roundtrip(build: Any) -> None:
    editor = build(doc=doc_of("Confidential brief"))
    assert editor.runtime.doc.watermark is None

    editor.set_watermark(
        WatermarkConfig(text="DRAFT", diagonal=True, opacity=0.25, color="#C0C0C0")
    )
    wm = editor.runtime.doc.watermark
    assert wm is not None
    assert wm.text == "DRAFT"
    assert wm.diagonal is True
    assert wm.semitransparent is True

    exported = write_docx(editor.runtime.doc)
    reimported = run_import(exported.bytes)
    assert reimported.doc.watermark is not None
    assert reimported.doc.watermark.text == "DRAFT"

    editor.runtime.undo()
    assert editor.runtime.doc.watermark is None
    editor.runtime.redo()
    assert editor.runtime.doc.watermark is not None
    assert editor.runtime.doc.watermark.text == "DRAFT"


def test_quick_tables_and_convert_text_to_table_workflows(build: Any) -> None:
    editor = build(doc=doc_of("Name\tRole\nAlice\tEngineer"))
    p0 = editor.runtime.doc.blocks[0]
    assert isinstance(p0, Paragraph)
    full = text_of_runs(p0.runs)
    editor.runtime.selection = DocSelection(
        anchor=DocPosition(p0.id, 0), focus=DocPosition(p0.id, len(full))
    )
    assert editor.convert_selection_to_table("\t") is True
    tables = [b for b in editor.runtime.doc.blocks if isinstance(b, TableBlock)]
    assert len(tables) == 1
    assert len(tables[0].rows) == 2
    assert len(tables[0].rows[0].cells) == 2
    cell_txt = "".join(
        r.text for r in tables[0].rows[0].cells[0].blocks[0].runs  # type: ignore[union-attr]
    )
    assert cell_txt == "Name"

    # Also verify named Quick Table preset insertion works from Ribbon method.
    assert editor.insert_quick_table("matrix") is True
    tables_after = [b for b in editor.runtime.doc.blocks if isinstance(b, TableBlock)]
    assert len(tables_after) == 2
    assert len(tables_after[1].rows) == 3
    assert len(tables_after[1].rows[0].cells) == 5


def test_citations_and_bibliography_insert_into_document(build: Any) -> None:
    editor = build(doc=doc_of("Research draft "))
    src = CitationSource(
        tag="lovelace1843",
        author="Ada Lovelace",
        title="Notes on the Analytical Engine",
        year="1843",
        publisher="Taylor",
    )
    inline = editor.insert_citation(src, "APA")
    assert inline == "(Lovelace, 1843)"
    assert "(Lovelace, 1843)" in editor.current_plain_text()

    count = editor.insert_bibliography("IEEE")
    assert count == 1
    plain = editor.current_plain_text()
    assert "Bibliography" in plain
    assert "[1] Ada Lovelace" in plain
    assert "Notes on the Analytical Engine" in plain


def test_responsive_side_panes_start_columns_and_dialog_clamp(build: Any, qapp: Any) -> None:
    editor = build(doc=doc_of("Layout checks"))
    editor.window.show()

    # Open Accessibility pane and exercise bottom_sheet, drawer, and docked layouts.
    pane = editor.open_accessibility_checker()
    assert pane.isVisible()

    editor.window.resize(360, 640)
    editor.apply_responsive_layout(360, 640)
    qapp.processEvents()
    assert pane.x() == 0 and pane.width() == editor.window.width() and pane.y() > 0

    editor.window.resize(768, 1024)
    editor.apply_responsive_layout(768, 1024)
    qapp.processEvents()
    assert pane.y() == 0 and pane.height() == 1024

    editor.window.resize(1280, 800)
    editor.apply_responsive_layout(1280, 800)
    qapp.processEvents()
    assert not editor.a11y_dock.isHidden()
    assert pane.parentWidget() is editor.a11y_dock.widget()

    # BackstageView adapts the horizontal template rows to the available width.
    screen = BackstageView(
        BackstageOptions(
            on_back=lambda: None,
            on_new_template=lambda _t: None,
            on_open_file=lambda: None,
            on_open_recent=lambda _p: None,
        )
    )
    try:
        screen.show()
        screen.resize(360, 640)
        qapp.processEvents()
        assert screen.template_rows == 2

        screen.resize(768, 1024)
        qapp.processEvents()
        assert screen.template_rows == 2

        screen.resize(1366, 900)
        qapp.processEvents()
        assert screen.template_rows == 3
    finally:
        screen.close()
        screen.deleteLater()

    # WatermarkDialog clamps neatly inside a narrow 360x640 phone parent.
    phone_parent = QWidget()
    phone_parent.resize(360, 640)
    try:
        dlg = WatermarkDialog(phone_parent)
        try:
            assert dlg.width() <= 344
            assert dlg.height() <= 624
        finally:
            dlg.close()
            dlg.deleteLater()
    finally:
        phone_parent.deleteLater()
