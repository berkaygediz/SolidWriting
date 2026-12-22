# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Session-wide Qt bootstrap for the Qt paint and rendering tests.

Two environment facts make an explicit conftest necessary (both found with PySide6 6.11.2
probes on this machine):
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

#: Offscreen by default - the paint tests never need a display.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
_FONT_DIR = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts"
if _FONT_DIR.is_dir():
    os.environ.setdefault("QT_QPA_FONTDIR", str(_FONT_DIR))

_app: Any = None


@pytest.fixture(scope="session", autouse=True)
def qapp() -> Any:
    """The process-wide ``QApplication`` (created once, lazily imported).

    Importing PySide6 is deferred to first use so the suite still collects in an
    environment without the ``gui`` extra - tests that need Qt fail at the
    fixture, not at import time.
    """
    global _app
    if _app is None:
        from PySide6.QtWidgets import QApplication

        _app = QApplication.instance()
        if _app is None:
            _app = QApplication([])
        from solidwriting.ui.main_window import _load_bundled_faces

        _load_bundled_faces()
    yield _app
    from PySide6.QtCore import QCoreApplication, QEvent

    if os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        try:
            clipboard = _app.clipboard()
            if clipboard is not None:
                clipboard.clear()
        except Exception:
            pass
    for widget in list(_app.topLevelWidgets()):
        widget.close()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    QCoreApplication.processEvents()


@pytest.fixture(autouse=True)
def _drain_qt_deletions() -> Any:
    """Drain deferred Qt widget deletions after every test once PySide6 is loaded."""
    yield
    if _app is None:
        return
    from PySide6.QtCore import QCoreApplication, QEvent

    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


@pytest.fixture(autouse=True)
def _isolated_preference_store() -> Any:
    """Give every test a fresh process-wide in-memory preference store."""
    from solidwriting.ui.preference_store import reset_preference_store

    reset_preference_store()
    yield
    reset_preference_store()


@pytest.fixture(autouse=True)
def _isolated_page_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep every test in its own in-memory page/engine cache namespace.

    The process-local LRUs are keyed by cache paths under the temp directory,
    so an entry stored by one test could make a later mount of the same
    document HIT and install a full tree, silently turning a progressive-prefix
    assertion into a completed mount. Each test gets a unique cache-key
    namespace (no files are written): the cold path stays cold, and a test that
    wants a hit still gets one by storing within its own run.
    """
    from solidwriting.layout import page_cache

    monkeypatch.setattr(page_cache, "cache_directory", lambda: tmp_path)
