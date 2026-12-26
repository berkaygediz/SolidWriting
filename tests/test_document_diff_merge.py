# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for Phase 3A structural DOCX diff, Track Changes export, and 3-way merge."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.model.diff import (
    build_tracked_changes_document,
    diff_documents,
    merge_three_way,
)
from solidwriting.model.document import Document, Paragraph, Run
from solidwriting.model.text import iter_paragraphs, text_of_runs


def _doc_from_paragraphs(
    texts: list[str], *, bold_indices: set[int] | None = None
) -> Document:
    b = DocumentBuilder.create()
    for idx, text in enumerate(texts):
        if bold_indices and idx in bold_indices:
            b.paragraph(text, style={"bold": True})
        else:
            b.paragraph(text)
    return b.build()


def _para_texts(doc: Document) -> list[str]:
    return [text_of_runs(p.runs) for p in iter_paragraphs(doc)]


def test_structural_diff_detects_word_format_and_table_changes() -> None:
    b1 = DocumentBuilder.create()
    b1.paragraph("Merhaba eski dünya")
    b1.paragraph("Sabit paragraf")
    b1.table([["Ad", "Değer"], ["Elma", "10"]])
    b1.paragraph("Silinecek satır")
    base = b1.build()

    b2 = DocumentBuilder.create()
    b2.paragraph("Merhaba yeni dünya", style={"bold": True})
    b2.paragraph("Sabit paragraf")
    b2.table([["Ad", "Değer"], ["Elma", "25"]])
    b2.paragraph("Eklenen satır")
    revised = b2.build()

    diff = diff_documents(base, revised)
    assert diff.identical is False
    assert diff.summary.equal_blocks == 1
    assert diff.summary.modified_blocks >= 2
    assert diff.summary.word_insertions >= 2
    assert diff.summary.word_deletions >= 2
    assert diff.summary.format_changes >= 1
    assert diff.summary.table_cell_changes == 1

    md = diff.to_markdown()
    assert "Document Diff Summary" in md
    assert "R2C2" in md
    payload = diff.to_dict()
    assert payload["identical"] is False
    assert payload["summary"]["table_cell_changes"] == 1


def test_build_tracked_changes_document_exports_real_ooxml_w_ins_and_w_del() -> None:
    base = _doc_from_paragraphs(["Birinci eski paragraf", "Silinecek blok"])
    revised = _doc_from_paragraphs(["Birinci yeni paragraf", "Yeni eklenen blok"])

    tracked_doc, review = build_tracked_changes_document(
        base, revised, author="TestReviewer", date="2026-12-26T00:00:00Z"
    )
    assert tracked_doc.revisions is not None
    kinds = {rev.kind for rev in tracked_doc.revisions.values()}
    assert "ins" in kinds and "del" in kinds
    assert len(review.suggestions) >= 2

    exported = run_export(tracked_doc, "docx").bytes
    reimported = run_import(exported).doc
    assert reimported.revisions is not None
    reimported_kinds = {rev.kind for rev in reimported.revisions.values()}
    assert "ins" in reimported_kinds and "del" in reimported_kinds
    assert any(rev.author == "TestReviewer" for rev in reimported.revisions.values())


def test_three_way_merge_auto_merges_non_overlapping_and_marks_conflicts() -> None:
    base = _doc_from_paragraphs(["Başlık", "Paragraf A", "Paragraf B", "Sonuç"])
    ours = _doc_from_paragraphs(["Başlık (Biz)", "Paragraf A", "Paragraf B (Biz)", "Sonuç"])
    theirs = _doc_from_paragraphs(
        ["Başlık", "Paragraf A (Onlar)", "Paragraf B (Onlar)", "Sonuç"]
    )

    marked = merge_three_way(base, ours, theirs, conflict_strategy="mark")
    assert marked.ours_changes == 1
    assert marked.theirs_changes == 1
    assert marked.has_conflicts is True
    assert len(marked.conflicts) == 1
    assert marked.conflicts[0].block_index == 2
    texts = _para_texts(marked.doc)
    assert texts[0] == "Başlık (Biz)"
    assert texts[1] == "Paragraf A (Onlar)"
    assert "<<<<<<< Ours" in texts[2] and ">>>>>>> Theirs" in texts[2]
    assert texts[3] == "Sonuç"

    prefer_ours = merge_three_way(base, ours, theirs, conflict_strategy="ours")
    assert _para_texts(prefer_ours.doc)[2] == "Paragraf B (Biz)"

    prefer_theirs = merge_three_way(base, ours, theirs, conflict_strategy="theirs")
    assert _para_texts(prefer_theirs.doc)[2] == "Paragraf B (Onlar)"


def test_compare_dialog_renders_diff_and_triggers_track_changes_callback(qapp: Any) -> None:
    from PySide6.QtWidgets import QPushButton

    from solidwriting.ui.compare_dialog import CompareDialogOptions, show_compare_dialog

    base = _doc_from_paragraphs(["Eski metin"])
    revised = _doc_from_paragraphs(["Yeni metin"])
    diff = diff_documents(base, revised)
    opened: list[bool] = []
    handle = show_compare_dialog(
        CompareDialogOptions(
            base_label="v1.docx",
            revised_label="v2.docx",
            diff=diff,
            on_open_tracked=lambda: opened.append(True),
        )
    )
    try:
        assert "v1.docx" in handle.summary_label.text()
        assert "Document Diff Summary" in handle.preview_box.toPlainText()
        for btn in handle.shell.dialog.findChildren(QPushButton):
            if btn.text() == "Open with Track Changes":
                btn.click()
                break
    finally:
        handle.shell.close()

    assert opened == [True]
    # Keep imported types exercised cleanly.
    p = base.blocks[0]
    assert isinstance(p, Paragraph)
    assert isinstance(replace(p, runs=(Run(text="x", style=p.runs[0].style),)), Paragraph)
