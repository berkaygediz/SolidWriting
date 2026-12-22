# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for v2 native dialogs, virtualized Organize Pages, packages, and DOC SPRMs."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime

from PySide6.QtWidgets import QApplication

from solidwriting.formats.builder import DocumentBuilder
from solidwriting.formats.doc.importer import _para_changes
from solidwriting.formats.doc.sprm import (
    SPRM_PFKEEP,
    SPRM_PFKEEPFOLLOW,
    SPRM_PFPAGEBREAKBEFORE,
    SPRM_PFWIDOWCONTROL,
    Prl,
)
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.ui.bookmarks_dialog import BookmarksDialogOptions, show_bookmarks_dialog
from solidwriting.ui.columns_dialog import ColumnsDialogOptions, show_columns_dialog
from solidwriting.ui.date_time_dialog import DateTimeDialogOptions, show_date_time_dialog
from solidwriting.ui.go_to_dialog import GoToDialogOptions, show_go_to_dialog
from solidwriting.ui.organize_pages import OrganizePagesOptions, show_organize_pages
from solidwriting.ui.paste_special_dialog import (
    PasteSpecialDialogOptions,
    show_paste_special_dialog,
)
from solidwriting.ui.word_count_dialog import (
    WordCountDialogOptions,
    WordCountStats,
    show_word_count_dialog,
)


def test_v2_go_to_dialog_navigates_pages(qapp):
    seen: list[int] = []
    h = show_go_to_dialog(
        GoToDialogOptions(
            page_count=10,
            current_page=3,
            headings=(("h1", "Heading 1: Intro"),),
            bookmarks=(("bm1", "bm1"),),
            tables=(("t1", "Table 1 (2x2)"),),
            on_go_page=seen.append,
        )
    )
    try:
        assert h.page_spin.value() == 3
        h.page_spin.setValue(7)
        assert h.page_spin.value() == 7
    finally:
        h.shell.close()


def test_v2_word_count_dialog_renders_document_and_selection(qapp):
    doc_s = WordCountStats(
        pages=4, words=1200, chars_no_spaces=6000, chars_with_spaces=7200, paragraphs=40, lines=120
    )
    sel_s = WordCountStats(
        pages=1, words=25, chars_no_spaces=110, chars_with_spaces=135, paragraphs=1, lines=2
    )
    h = show_word_count_dialog(WordCountDialogOptions(document=doc_s, selection=sel_s))
    try:
        assert h.grid.rowCount() >= 8
    finally:
        h.shell.close()


def test_v2_paste_special_and_date_time_and_bookmarks_and_columns_dialogs(qapp):
    pasted: list[str] = []
    h1 = show_paste_special_dialog(PasteSpecialDialogOptions(on_paste=pasted.append))
    try:
        assert h1.mode_list.count() == 2
    finally:
        h1.shell.close()

    inserted: list[tuple[str, str, bool]] = []
    h2 = show_date_time_dialog(
        DateTimeDialogOptions(
            on_insert=lambda r, f, u: inserted.append((r, f, u)),
            now=datetime(2026, 5, 1, 14, 30),
        )
    )
    try:
        assert h2.format_list.count() >= 5
        assert h2.format_list.item(0).text() == "2026-05-01"
    finally:
        h2.shell.close()

    added: list[str] = []
    h3 = show_bookmarks_dialog(
        BookmarksDialogOptions(
            bookmarks=("Intro",),
            on_add=added.append,
            on_go_to=lambda _n: None,
            on_delete=lambda _n: None,
        )
    )
    try:
        h3.name_input.setText("Section_2")
        h3.add_btn.click()
        assert added == ["Section_2"]
        assert h3.bookmark_list.count() == 2
    finally:
        h3.shell.close()

    cols_out: list[tuple[int, float]] = []
    h4 = show_columns_dialog(
        ColumnsDialogOptions(
            initial_count=1,
            on_apply=lambda c, s: cols_out.append((c, s)),
        )
    )
    try:
        h4.preset_buttons[1].click()
        assert h4.count_spin.value() == 2
    finally:
        h4.shell.close()


def test_v2_organize_pages_virtualizes_large_documents(qapp):
    base = DocumentBuilder.create().paragraph("Page").build()
    tree0 = create_layout_engine().layout(base)
    pb0 = tree0.pages[0].blocks[0]
    p0 = base.blocks[0]
    n = 120
    blocks = tuple(
        replace(p0, id=f"p{i}", style=replace(p0.style, page_break_before=(i > 0)))
        for i in range(n)
    )
    doc = replace(base, blocks=blocks)
    pages = tuple(
        replace(tree0.pages[0], index=i, number=i + 1, blocks=(replace(pb0, block_id=f"p{i}"),))
        for i in range(n)
    )
    tree = LayoutTree(pages=pages, page_width_px=816.0, page_height_px=1056.0, margin_px=72.0)

    class _Ed:
        def get_document(self):
            return doc

        def get_layout_tree(self):
            return tree

        def dispatch(self, cmd):
            pass

        def get_theme(self):
            return None

        def get_font_registry(self):
            return None

    h = show_organize_pages(OrganizePagesOptions(editor=_Ed()))  # type: ignore[arg-type]
    try:
        QApplication.processEvents()
        assert h.grid._virtual_view is not None
        assert h.grid._virtual_view.model().rowCount() == n
        assert h.grid.focus_page_number(85) is True
    finally:
        h.close()


def test_v2_doc_paragraph_break_and_flow_sprms():
    prls = (
        Prl(SPRM_PFKEEP, b"\x01"),
        Prl(SPRM_PFKEEPFOLLOW, b"\x01"),
        Prl(SPRM_PFPAGEBREAKBEFORE, b"\x01"),
        Prl(SPRM_PFWIDOWCONTROL, b"\x00"),
    )
    changes = _para_changes(prls)
    assert changes["keep_lines_together"] is True
    assert changes["keep_with_next"] is True
    assert changes["page_break_before"] is True
    assert changes["widow_control"] is False


def test_v2_packages_recalc_and_pdf_are_importable():
    import solidwriting.formats.pdf as pkg_pdf
    import solidwriting.formats.recalc as io_recalc
    import solidwriting.formats.recalc as pkg_recalc

    assert io_recalc.recalc_toc is pkg_recalc.recalc_toc
    assert callable(pkg_pdf.run_pdf_export)
