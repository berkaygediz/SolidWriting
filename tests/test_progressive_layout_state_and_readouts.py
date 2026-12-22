# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Progressive layout state snapshot and readout safety regressions."""

from __future__ import annotations

import re
import threading
import time
from dataclasses import replace
from typing import Any

import pytest
from e2e_helpers import build as build
from e2e_helpers import doc_of
from PySide6.QtWidgets import QFileDialog, QLabel, QListView, QPushButton

from solidwriting.ui import main_window
from solidwriting.ui.backstage_print import PrintPreview
from solidwriting.ui.live_mcp_bridge import LiveMcpQtBridge

_PROGRESSIVE_BLOCKS = 600


def _progress_doc() -> Any:
    return doc_of(*[f"line {i}" for i in range(_PROGRESSIVE_BLOCKS)])


def _drive_until(qapp: Any, predicate: Any, timeout: float = 60.0) -> bool:
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        if predicate():
            return True
        qapp.processEvents()
        time.sleep(0.005)
    return bool(predicate())


def _join_cache_writers(timeout: float = 60.0) -> None:
    names = {"page-store-write", "engine-cache-write"}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        alive = [t for t in threading.enumerate() if t.name in names and t.is_alive()]
        if not alive:
            return
        for worker in alive:
            worker.join(timeout=1.0)
    raise AssertionError("cache writer threads did not finish")


def _pages_panel_entries(nav: Any) -> tuple[int, list[str]]:
    panel = nav._panels["pages"]
    view = panel.findChild(QListView)
    if view is not None:
        model = view.model()
        rows = int(model.rowCount())
        labels = [model.data(model.index(i, 0)) or "" for i in range(rows)]
        return rows, labels
    buttons = [
        b.text()
        for b in panel.findChildren(QPushButton)
        if b.text().startswith("Page ")
    ]
    return len(buttons), buttons


def test_layout_snapshot_transitions_laying_out_to_final_without_early_final_count(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    initial = editor.layout_snapshot()
    assert initial.state == "laying_out"
    assert initial.final_page_count is None
    assert initial.pages_are_provisional is True
    assert initial.source == "cold"
    assert initial.pages_materialized == len(editor.tree.pages)
    assert initial.progress is None
    assert initial.layout_generation == 0
    assert initial.doc_revision == 0

    editor._finish_progressive_layout()
    deadline = time.perf_counter() + 10.0
    while editor._layout_pass is None and time.perf_counter() < deadline:
        qapp.processEvents()
        time.sleep(0.002)
    live = editor.layout_snapshot()
    assert live.state == "laying_out"
    assert live.final_page_count is None
    assert live.layout_generation >= 1
    generation = live.layout_generation

    # A callback inactive by cancellation uses its old generation token.
    calls: list[int] = []
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(editor, "_progressive_step_impl", lambda: calls.append(1))
        editor._progressive_step(generation - 1)
    assert calls == []

    editor._cancel_progressive_pass()
    cancelled = editor.layout_snapshot()
    assert cancelled.state == "laying_out"
    assert cancelled.final_page_count is None
    assert cancelled.layout_generation > generation

    editor._finish_progressive_layout()
    assert _drive_until(qapp, lambda: editor._layout_complete), "pass must finish"
    final = editor.layout_snapshot()
    assert final.state == "final"
    assert final.pages_are_provisional is False
    assert final.final_page_count == len(editor.tree.pages)
    assert final.pages_materialized == final.final_page_count
    assert final.progress is None
    assert final.reason is None


def test_layout_snapshot_abandoned_has_no_final_count_and_retry_reason(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    editor._cancel_progressive_pass()
    editor._progressive_failures = main_window.PROGRESSIVE_MAX_RECOVERY_ATTEMPTS
    editor._handle_progressive_failure(MemoryError("synthetic memory exhaustion"))
    abandoned = editor.layout_snapshot()
    assert abandoned.state == "abandoned"
    assert abandoned.final_page_count is None
    assert abandoned.pages_are_provisional is True
    assert abandoned.reason == "memory"
    assert abandoned.pages_materialized == len(editor.tree.pages)
    assert "not final" in editor.page_item.text().lower()
    assert "paused" in editor.page_item.text().lower()

    bridge = LiveMcpQtBridge(editor)
    try:
        status = bridge.handle_action("live_status", {})
        assert status["layout_state"] == "abandoned"
        assert status["page_count"] is None
        assert status["layout_complete"] is False
    finally:
        bridge.shutdown()

    # A fresh pass clears the abandonment reason and returns to laying_out.
    monkeypatch.setattr(editor, "_progressive_step", lambda: None)
    editor._start_progressive_pass()
    retry = editor.layout_snapshot()
    assert retry.state == "laying_out"
    assert retry.final_page_count is None
    assert retry.reason is None
    editor._cancel_progressive_pass()


def test_footer_in_install_gap_stays_provisional_until_final_state(build: Any) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    prefix_pages = len(editor.tree.pages)
    editor._cancel_progressive_pass()
    final_tree = editor.engine.layout(editor.runtime.doc)
    assert len(final_tree.pages) != prefix_pages
    editor._pending_final_tree = final_tree
    editor._install_progressive_tree()
    assert editor._install_chain_pending is True
    assert editor.layout_snapshot().state == "laying_out"
    footer = editor._footer_text()
    assert footer.startswith("Laying out…")
    assert "provisional" in footer.lower()
    assert not footer.startswith("Page ")
    editor._layout_complete = True
    editor._install_chain_pending = False
    assert editor._footer_text() == f"Page 1 of {len(final_tree.pages)}"


def test_progressive_partials_are_monotonic_bounded_and_match_sync_pdf_measure() -> None:
    from solidwriting.formats.pdf.measure_context import PdfMeasureContext
    from solidwriting.layout.engine import create_layout_engine
    from solidwriting.layout.metrics import swap_measure_context

    doc = doc_of(
        *[
            f"paragraph {i} with enough words to wrap onto a second line {i}"
            for i in range(500)
        ]
    )
    previous = swap_measure_context(PdfMeasureContext())
    try:
        sync_tree = create_layout_engine().layout(doc)
        engine = create_layout_engine()
        partial_counts: list[int] = []
        partial_pages: tuple[Any, ...] | None = None
        progress_pairs: list[tuple[tuple[int, int, int], int]] = []
        final = None
        for item in engine.layout_progressive(doc, slice_s=1e-9):
            if item is not None:
                final = item
                break
            tree = engine.pending_tree
            if tree is not None:
                partial_counts.append(len(tree.pages))
                partial_pages = tree.pages
            progress = engine.load_progress
            if progress is not None and tree is not None:
                progress_pairs.append((progress, len(tree.pages)))
        assert final is not None
        assert final.pages == sync_tree.pages
        assert len(final.pages) == len(sync_tree.pages)
        assert partial_counts, "expected provisional partial trees"
        assert partial_counts == sorted(partial_counts), "partial pages must not shrink"
        assert all(0 < count <= len(final.pages) for count in partial_counts)
        assert partial_pages is not None
        count = len(partial_pages)
        assert partial_pages == final.pages[:count]
        for progress, shown in progress_pairs:
            assert progress[2] >= shown
            assert progress[2] <= len(final.pages)
        assert engine.pending_tree is None
        assert engine.load_progress is None
    finally:
        swap_measure_context(previous)


def test_footer_status_never_presents_provisional_count_as_final(
    build: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    editor = build(ribbon=False)
    editor._layout_complete = False
    editor._tree_partial = True
    editor._pass_structural = True
    editor._progressive_failed = False
    monkeypatch.setattr(
        editor,
        "engine",
        SimpleNamespace(load_progress=(12654, 18531, 506), pending_tree=None),
    )
    snapshot = editor.layout_snapshot()
    assert snapshot.state == "laying_out"
    assert snapshot.progress == (12654, 18531, 506)
    assert snapshot.final_page_count is None
    assert snapshot.pages_materialized == len(editor.tree.pages)
    footer = editor._footer_text()
    assert "505" not in footer
    assert "506" not in footer
    assert "provisional" in footer.lower()
    assert not re.match(r"^… \d+ pages?$", footer)
    assert not footer.startswith("Page ")

    editor.refresh_status()
    assert editor.page_item.text() == footer


def test_warm_cache_footer_shows_final_cached_count_not_one_page(
    build: Any, qapp: Any
) -> None:
    doc = _progress_doc()
    first = build(doc=doc, ribbon=False)
    assert _drive_until(qapp, lambda: first._layout_complete), "cold pass must finish"
    _join_cache_writers()
    expected_pages = len(first.tree.pages)
    assert expected_pages > 1
    first.destroy()

    second = build(doc=doc, ribbon=False)
    assert second._cache_tree_installed is True
    snapshot = second.layout_snapshot()
    assert snapshot.state == "laying_out"
    assert snapshot.source == "cache"
    assert snapshot.final_page_count is None
    assert snapshot.pages_materialized == expected_pages
    text = second.page_item.text()
    assert "… 1 page" not in text
    assert f"Page 1 of {expected_pages}" in text
    assert "refreshing" in text.lower()

    assert _drive_until(qapp, lambda: second._layout_complete), "warm pass must finish"
    final = second.layout_snapshot()
    assert final.state == "final"
    assert final.final_page_count == expected_pages
    assert second.page_item.text() == f"Page 1 of {expected_pages}"


def test_readout_matrix_shows_preparing_until_layout_final_and_then_updates(
    build: Any, qapp: Any, tmp_path: Any
) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    initial = editor.layout_snapshot()
    assert initial.state == "laying_out"
    prefix_pages = len(editor.tree.pages)
    assert initial.pages_materialized == prefix_pages
    footer = editor.page_item.text()
    assert footer.startswith("Laying out…")
    assert "provisional" in footer.lower()
    assert " of " not in footer.lower()

    go = editor.open_go_to_dialog()
    try:
        assert go.page_spin.isEnabled() is False
        assert "1 to" not in go.page_label.text()
        assert "prepar" in go.page_label.text().lower()
    finally:
        go.shell.close()

    wc = editor.open_word_count_dialog()
    try:
        assert wc.document_labels["pages"].text() == "Preparing…"
    finally:
        wc.shell.close()

    editor.open_start_screen(page="info")
    assert editor._backstage is not None
    info_pages = editor._backstage.findChild(QLabel, "sw-backstage-info-pages")
    assert info_pages is not None
    assert info_pages.text() == "Preparing…"
    editor.close_start_screen()

    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    assert nav is not None
    nav.set_nav("pages")
    preparing = nav._panels["pages"].findChild(QLabel, "sw-pages-preparing")
    assert preparing is not None
    assert "preparing" in preparing.text().lower()

    editor.open_print_preview()
    assert editor._backstage is not None
    preview = editor._backstage._stack.currentWidget()
    assert isinstance(preview, PrintPreview)
    assert preview.submit.isEnabled() is False
    assert "preparing" in preview.status.text().lower()
    assert preview._model.rowCount() == 0
    editor.close_start_screen()

    bridge = LiveMcpQtBridge(editor)
    try:
        status = bridge.handle_action("live_status", {})
        assert status["page_count"] is None
        assert status["layout_state"] == "laying_out"
        assert status["layout_complete"] is False
        assert status["pages_materialized"] == prefix_pages
        assert status["layout_progress"] is None or isinstance(status["layout_progress"], list)
    finally:
        bridge.shutdown()

    assert _drive_until(qapp, lambda: editor._layout_complete), "pass must finish"
    final_pages = len(editor.tree.pages)
    assert final_pages > prefix_pages
    final = editor.layout_snapshot()
    assert final.state == "final"
    assert final.final_page_count == final_pages
    assert editor.page_item.text() == f"Page 1 of {final_pages}"

    go = editor.open_go_to_dialog()
    try:
        assert go.page_spin.isEnabled() is True
        assert go.page_spin.maximum() == final_pages
        assert f"1 to {final_pages}" in go.page_label.text()
    finally:
        go.shell.close()

    wc = editor.open_word_count_dialog()
    try:
        assert wc.document_labels["pages"].text() == f"{final_pages:,}"
    finally:
        wc.shell.close()

    editor.open_start_screen(page="info")
    assert editor._backstage is not None
    info_pages = editor._backstage.findChild(QLabel, "sw-backstage-info-pages")
    assert info_pages is not None
    assert info_pages.text() == str(final_pages)
    editor.close_start_screen()

    count, _labels = _pages_panel_entries(nav)
    assert count == final_pages
    assert nav._panels["pages"].findChild(QLabel, "sw-pages-preparing") is None

    bridge = LiveMcpQtBridge(editor)
    try:
        status = bridge.handle_action("live_status", {})
        assert status["page_count"] == final_pages
        assert status["layout_state"] == "final"
        assert status["layout_complete"] is True
        assert status["pages_materialized"] == final_pages
        assert status["layout_progress"] is None
    finally:
        bridge.shutdown()

    editor.open_print_preview()
    assert editor._backstage is not None
    preview = editor._backstage._stack.currentWidget()
    assert isinstance(preview, PrintPreview)
    assert preview.submit.isEnabled() is True
    assert preview._model.rowCount() == final_pages
    assert f"{final_pages} pages" in preview.status.text()
    editor.close_start_screen()


def test_print_preview_waits_for_full_layout_and_never_prints_partial_pdf(
    build: Any, qapp: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    import pymupdf

    editor = build(doc=_progress_doc(), ribbon=False)
    assert editor.layout_snapshot().state == "laying_out"
    prefix_pages = len(editor.tree.pages)
    editor.window.show()
    editor.open_print_preview()
    assert editor._backstage is not None
    preview = editor._backstage._stack.currentWidget()
    assert isinstance(preview, PrintPreview)
    output = tmp_path / "should_not_exist.pdf"
    dialogs: list[Any] = []

    def _dialog(*args: Any, **kwargs: Any) -> tuple[str, str]:
        dialogs.append(args)
        return str(output), "PDF"

    monkeypatch.setattr(QFileDialog, "getSaveFileName", staticmethod(_dialog))
    preview.print_document()
    assert dialogs == []
    assert not output.exists()
    assert preview._model.rowCount() == 0
    assert preview.submit.isEnabled() is False
    assert "preparing" in preview.status.text().lower()

    assert _drive_until(qapp, lambda: editor._layout_complete), "pass must finish"
    final_pages = len(editor.tree.pages)
    assert final_pages > prefix_pages
    assert preview.submit.isEnabled() is True
    assert preview._model.rowCount() == final_pages

    preview.save_as_pdf()
    assert len(dialogs) == 1
    assert output.is_file()
    with pymupdf.open(output) as pdf:
        assert pdf.page_count == final_pages
    editor.close_start_screen()


def test_print_preview_refreshes_to_full_pages_when_layout_finishes(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    editor.window.show()
    editor.open_print_preview()
    assert editor._backstage is not None
    preview = editor._backstage._stack.currentWidget()
    assert isinstance(preview, PrintPreview)
    assert preview._model.rowCount() == 0
    assert _drive_until(qapp, lambda: editor._layout_complete), "pass must finish"
    qapp.processEvents()
    assert preview._model.rowCount() == len(editor.tree.pages)
    assert preview.submit.isEnabled() is True
    editor.close_start_screen()


def test_go_to_dialog_disables_pages_until_final_then_updates_range(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    handle = editor.open_go_to_dialog()
    try:
        assert handle.page_spin.isEnabled() is False
        assert "preparing" in handle.page_label.text().lower()
        assert "1 to" not in handle.page_label.text()
        assert _drive_until(qapp, lambda: editor._layout_complete), "pass must finish"
        total = len(editor.tree.pages)
        assert handle.page_spin.isEnabled() is True
        assert handle.page_spin.maximum() == total
        assert handle.page_label.text() == f"Enter page number (1 to {total}):"
    finally:
        handle.shell.close()


def test_word_count_dialog_marks_pages_provisional_and_refreshes_on_final(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    handle = editor.open_word_count_dialog()
    try:
        assert handle.document_labels["pages"].text() == "Preparing…"
        assert handle.document_labels["lines"].text() == "Preparing…"
        assert _drive_until(qapp, lambda: editor._layout_complete), "pass must finish"
        total = len(editor.tree.pages)
        assert handle.document_labels["pages"].text() == f"{total:,}"
        assert handle.document_labels["lines"].text() != "Preparing…"
    finally:
        handle.shell.close()


def test_backstage_info_and_pages_panel_show_preparing_then_final_count(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    editor.open_start_screen(page="info")
    assert editor._backstage is not None
    info_pages = editor._backstage.findChild(QLabel, "sw-backstage-info-pages")
    assert info_pages is not None
    assert info_pages.text() == "Preparing…"
    editor.close_start_screen()

    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    assert nav is not None
    nav.set_nav("pages")
    assert nav._panels["pages"].findChild(QLabel, "sw-pages-preparing") is not None
    assert _pages_panel_entries(nav)[0] == 0

    editor.open_start_screen(page="info")
    assert _drive_until(qapp, lambda: editor._layout_complete), "pass must finish"
    final_pages = len(editor.tree.pages)
    assert editor._backstage is not None
    info_pages = editor._backstage.findChild(QLabel, "sw-backstage-info-pages")
    assert info_pages is not None
    assert info_pages.text() == str(final_pages)
    editor.close_start_screen()

    count, _labels = _pages_panel_entries(nav)
    assert count == final_pages
    assert nav._panels["pages"].findChild(QLabel, "sw-pages-preparing") is None


def test_live_mcp_status_reports_layout_state_and_null_page_count_until_final(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    bridge = LiveMcpQtBridge(editor)
    try:
        before = bridge.handle_action("live_status", {})
        assert before["page_count"] is None
        assert before["layout_state"] == "laying_out"
        assert before["layout_complete"] is False
        assert before["pages_materialized"] == len(editor.tree.pages)
        assert _drive_until(qapp, lambda: editor._layout_complete), "pass must finish"
        after = bridge.handle_action("live_status", {})
        assert after["page_count"] == len(editor.tree.pages)
        assert after["layout_state"] == "final"
        assert after["layout_complete"] is True
        assert after["pages_materialized"] == after["page_count"]
        assert after["layout_progress"] is None
    finally:
        bridge.shutdown()


def test_cancel_restart_increments_layout_generation_and_ignores_stale_tree(
    build: Any, qapp: Any
) -> None:
    editor = build(doc=_progress_doc(), ribbon=False)
    editor._finish_progressive_layout()
    deadline = time.perf_counter() + 10.0
    while editor._layout_pass is None and time.perf_counter() < deadline:
        qapp.processEvents()
        time.sleep(0.002)
    assert editor._layout_pass is not None
    first_generation = editor.layout_snapshot().layout_generation
    old_tree = editor.tree
    editor._cancel_progressive_pass()
    assert editor._layout_pass is None
    second = editor.layout_snapshot()
    assert second.state == "laying_out"
    assert second.layout_generation > first_generation
    assert second.final_page_count is None
    assert editor.tree is old_tree
    assert editor._pending_final_tree is None

    editor._finish_progressive_layout()
    assert _drive_until(qapp, lambda: editor._layout_complete), "restart must finish"
    final = editor.layout_snapshot()
    assert final.state == "final"
    assert final.final_page_count == len(editor.tree.pages)
    assert final.layout_generation >= second.layout_generation


def test_pages_panel_handles_737_and_100_page_boundaries(
    build: Any, qapp: Any
) -> None:
    def paged_doc(count: int) -> Any:
        doc = doc_of(*[f"page {i}" for i in range(count)])
        first, *rest = doc.blocks
        later = tuple(
            replace(block, style=replace(block.style, page_break_before=True))
            for block in rest
        )
        return replace(doc, blocks=(first, *later))

    editor = build(doc=paged_doc(100), ribbon=False)
    snap = editor.layout_snapshot()
    assert snap.state == "final"
    assert snap.final_page_count == 100
    assert editor.page_item.text() == "Page 1 of 100"
    goto = editor.open_go_to_dialog()
    try:
        assert goto.page_spin.isEnabled() is True
        assert goto.page_spin.maximum() == 100
    finally:
        goto.shell.close()
    editor.set_outline_open(True)
    nav = editor.ensure_navigator()
    assert nav is not None
    nav.set_nav("pages")
    assert _pages_panel_entries(nav)[0] == 100

    big = build(doc=paged_doc(737), ribbon=False)
    assert big.layout_snapshot().state == "laying_out"
    assert big.page_item.text().startswith("Laying out…")
    big.set_outline_open(True)
    big_nav = big.ensure_navigator()
    assert big_nav is not None
    big_nav.set_nav("pages")
    assert big_nav._panels["pages"].findChild(QLabel, "sw-pages-preparing") is not None
    assert _drive_until(qapp, lambda: big._layout_complete), "737-page pass must finish"
    final = big.layout_snapshot()
    assert final.state == "final"
    assert final.final_page_count == 737
    assert big.page_item.text() == "Page 1 of 737"
    goto = big.open_go_to_dialog()
    try:
        assert goto.page_spin.maximum() == 737
    finally:
        goto.shell.close()
    count, labels = _pages_panel_entries(big_nav)
    assert count == 737
    assert labels[0] == "Page 1"
    assert labels[-1] == "Page 737"
