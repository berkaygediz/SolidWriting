# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Background .docx open - the window keeps running while the importer maps.

The real 13k-64k-page files take minutes inside ``run_import``. Before this
test file, ``open_docx_path`` called it synchronously on the Qt thread, so the
whole shell froze before pagination even started. The async seam starts the
pure importer on a daemon worker and applies its queued result on the UI thread."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from e2e_helpers import build as build
from PySide6.QtWidgets import QApplication

#: The same real OOXML-produced file the drop/open e2e test uses.
REAL_DOCX = (
    Path(__file__).resolve().parents[1]
    / "tools"
    / "fixtures"
    / "docx"
    / "00_real_word_basic.docx"
)


def _drive_until(predicate: Callable[[], bool], timeout: float = 15.0) -> bool:
    qapp = QApplication.instance()
    assert qapp is not None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_open_import_runs_off_the_ui_thread(build: Any, monkeypatch: Any) -> None:
    """While the worker is inside ``run_import``, the Qt loop still runs."""
    editor = build()
    import solidwriting.formats.docx.pipeline as pipeline

    original = pipeline.run_import
    started = threading.Event()

    def slow_import(data: bytes, on_progress: Any = None, opts: Any = None) -> Any:
        started.set()
        time.sleep(0.5)
        return original(data, on_progress, opts)

    monkeypatch.setattr(pipeline, "run_import", slow_import)
    before_title = editor.window.windowTitle()
    assert editor.open_docx_path_async(REAL_DOCX) is True
    assert editor._open_worker is not None
    assert _drive_until(started.is_set, timeout=5.0)
    # The worker is still sleeping: the UI thread reached this assertion and
    # the old document is still on screen, so the call did not block.
    assert editor.window.windowTitle() == before_title
    assert _drive_until(lambda: editor._open_worker is None)
    assert editor.window.windowTitle() == "00_real_word_basic - SolidWriting"
    assert editor._save_path == REAL_DOCX


def test_open_failure_reports_and_clears_worker(build: Any, monkeypatch: Any) -> None:
    """A failed import is reported on the UI thread and leaves no stuck worker."""
    editor = build()
    import solidwriting.formats.docx.pipeline as pipeline

    def broken_import(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setattr(pipeline, "run_import", broken_import)
    assert editor.open_docx_path_async(REAL_DOCX) is True
    assert _drive_until(lambda: editor._open_worker is None)
    assert "Could not open" in editor.flash_item.text()
    assert "boom" in editor.flash_item.text()
