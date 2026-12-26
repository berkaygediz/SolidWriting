# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session, part 9 - dragging a ``.docx`` onto the window.

The drop path accepts the enter so Qt keeps the drag session alive and ignores
everything else, so the payload never reaches the paste fallback.
``open_docx_path`` runs the same import as ``File ▸ Open``: media registered
before the swap, ``_save_path`` seeded, report through the status bar.

Harness: session ``qapp`` (tests/conftest.py), offscreen, no event loop. The
events are delivered with ``QApplication.sendEvent`` - the route Qt itself
takes - and each ``QMimeData`` is held by a local until the send returns
(``QDropEvent`` does NOT take ownership of it, so a dangling payload crashes
the send)."""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from e2e_helpers import build as build
from PySide6.QtCore import QEvent, QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent
from PySide6.QtWidgets import QApplication

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.ui.main_window import EditorApp

#: ``tools/fixtures/docx`` - the real .docx corpus.
INPUTS = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "docx"
#: A real OOXML-produced file (the same one ``test_e2e_file_tab_storage`` opens).
REAL_DOCX = INPUTS / "00_real_word_basic.docx"


def _mime(*, urls: tuple[str, ...] = (), text: str = "", html: str = "") -> QMimeData:
    """A payload carrying every flavour a real Windows drag offers at once.

    The file arrives as URLs, its path as ``text/plain`` and, out of another
    application or an Explorer HTML view, an ``<a href>`` wrapper as
    ``text/html``.
    """
    mime = QMimeData()
    if urls:
        mime.setUrls([QUrl.fromLocalFile(url) for url in urls])
    if text:
        mime.setText(text)
    if html:
        mime.setHtml(html)
    return mime


def _enter(mime: QMimeData) -> QDragEnterEvent:
    """The drag's first event - Qt delivers nothing else until it is accepted."""
    return QDragEnterEvent(
        QPointF(5, 5),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def _move(mime: QMimeData) -> QDragMoveEvent:
    """The hover event between enter and drop (same payload, same acceptance)."""
    return QDragMoveEvent(
        QPointF(5, 5),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
    )


def _drop(mime: QMimeData) -> QDropEvent:
    """The drop itself.

    ``QApplication.sendEvent`` will not even dispatch a ``Drop`` to a widget
    that has not seen an accepted ``DragEnter`` first (probed: the filter is
    never called, so a drop-only send silently does nothing) - which is also
    what a real drag does, so the tests always send enter → move → drop.
    """
    return QDropEvent(
        QPointF(5, 5),
        Qt.DropAction.CopyAction,
        mime,
        Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier,
        QEvent.Type.Drop,
    )


def _drive_until(predicate: Callable[[], bool], timeout: float = 15.0) -> bool:
    """Pump the Qt loop until an async open applies its result."""
    qapp = QApplication.instance()
    assert qapp is not None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        qapp.processEvents()
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def test_the_drop_reader_takes_a_local_docx_and_ignores_every_other_flavor(
    tmp_path: Path,
) -> None:
    """``EditorApp.drop_docx_path`` - ``urls()`` only, first local ``.docx`` wins.

    The three flavors a real drag carries are present together and the two
    text flavors are LOADED WITH the very path they claim (a string and an
    ``<a href>`` pointing at the file): reading either one is the reported bug,
    so the assertion proves they were offered and ignored. Beyond that: a URL
    that is not a local file, an existing file with the wrong extension, and a
    ``.docx`` that is not on disk all come back ``None``.
    """
    mixed = _mime(
        urls=(str(REAL_DOCX.with_suffix(".py")), str(REAL_DOCX)),  # first is NOT a docx
        text=str(REAL_DOCX),  # text/plain carries the same path as a string
        html=f'<a href="file://{REAL_DOCX.as_posix()}">open it</a>',  # text/html too
    )
    assert EditorApp.drop_docx_path(mixed) == REAL_DOCX

    assert EditorApp.drop_docx_path(_mime(text=str(REAL_DOCX))) is None  # no urls at all
    assert EditorApp.drop_docx_path(_mime(html=f'<a href="file://{REAL_DOCX}">x</a>')) is None

    http = QMimeData()
    http.setUrls([QUrl("https://example.invalid/deck.docx")])  # not a local file
    assert EditorApp.drop_docx_path(http) is None

    assert EditorApp.drop_docx_path(_mime(urls=(str(REAL_DOCX.with_suffix(".txt")),))) is None

    missing = tmp_path / "gone.docx"  # right extension, no file behind it
    assert not missing.exists()
    assert EditorApp.drop_docx_path(_mime(urls=(str(missing),))) is None

    upper = tmp_path / "UPPER.DOCX"  # Windows is case-insensitive, so is the suffix test
    shutil.copyfile(REAL_DOCX, upper)
    assert EditorApp.drop_docx_path(_mime(urls=(str(upper),))) == upper


def test_the_drop_reader_accepts_a_local_odt_package(tmp_path: Path) -> None:
    """A local .odt file uses the same native import route as OOXML documents."""
    path = tmp_path / "sample.odt"
    path.write_bytes(b"package bytes")

    assert EditorApp.drop_docx_path(_mime(urls=(str(path),))) == path


def test_the_drop_reader_accepts_a_local_docm_macro_enabled_package(
    tmp_path: Path,
) -> None:
    """A local .docm file uses the same macro-stripping import route as Open."""
    path = tmp_path / "sample.docm"
    path.write_bytes(b"package bytes")

    assert EditorApp.drop_docx_path(_mime(urls=(str(path),))) == path


def test_a_docx_dragged_onto_the_shell_is_accepted_and_imported(build: Any) -> None:
    """The happy path, event by event: enter accepted, move accepted, drop
    imported - the window ends up titled after the file with ``_save_path``
    seeded, which is exactly what ``File ▸ Open`` leaves behind.

Accepting the DragEnter matters (``_route_drop`` ): an ignored
    enter ends the drag in Qt and no Drop ever arrives. ``acceptDrops()`` on
    the shell is what makes any of this reachable in the first place."""
    editor = build()
    assert editor.window.acceptDrops() is True
    before_title = editor.window.windowTitle()
    before_blocks = len(editor.runtime.doc.blocks)

    mime = _mime(
        urls=(str(REAL_DOCX),),
        text=str(REAL_DOCX),
        html=f'<a href="file://{REAL_DOCX.as_posix()}">open it</a>',
    )
    enter = _enter(mime)
    move = _move(mime)
    drop = _drop(mime)

    assert QApplication.sendEvent(editor.window, enter) is True
    assert enter.isAccepted() is True
    assert QApplication.sendEvent(editor.window, move) is True
    assert move.isAccepted() is True
    assert QApplication.sendEvent(editor.window, drop) is True
    assert drop.isAccepted() is True  # acceptProposedAction() - CopyAction kept alive

    # The importer now runs on a daemon worker; the drop returns immediately and
    # the document swaps when the queued result is applied.
    assert _drive_until(
        lambda: editor._open_worker is None
        and editor.window.windowTitle() == "00_real_word_basic - SolidWriting"
    )
    assert editor.window.windowTitle() == "00_real_word_basic - SolidWriting"  # setDocTitleFromFile
    assert editor._save_path == REAL_DOCX  # Ctrl+S now writes back here
    assert editor.flash_item.text().startswith("Opened 00_real_word_basic.docx")
    assert editor.window.windowTitle() != before_title
    assert len(editor.runtime.doc.blocks) == len(run_import(REAL_DOCX.read_bytes()).doc.blocks)
    assert len(editor.runtime.doc.blocks) != before_blocks  # the placeholder is gone


def test_a_drag_that_carries_no_local_docx_is_refused_and_never_imports(build: Any) -> None:
    """Every other payload leaves the event UNCONSUMED, so Qt keeps walking up
    the widget chain, finds no acceptor and simply refuses the drag - the
payload never reaches the paste/HTML fallback (``_route_drop`` ).

A ``.py`` file (right shape, wrong extension), a path that exists only as
    ``text/plain``, an HTML wrapper and a missing ``.docx`` are all refused at
    the DragEnter - the import seam is never called, so the title, the save
    path and the document all stay where they were."""
    editor = build()
    before_title = editor.window.windowTitle()
    before_doc = editor.runtime.doc

    payloads = (
        _mime(urls=(str(Path(__file__)),)),  # an existing file, not a docx
        _mime(text=str(REAL_DOCX)),  # text/plain only - the bug's payload
        _mime(html=f'<a href="file://{REAL_DOCX}">open it</a>'),  # text/html only
        _mime(urls=(str(REAL_DOCX.with_suffix(".missing")),)),  # docx, no file
        _mime(urls=(str(REAL_DOCX.with_suffix(".txt")),)),  # a real file, wrong suffix
    )
    for mime in payloads:
        enter = _enter(mime)
        assert editor.eventFilter(editor.window, enter) is False, enter
        drop = _drop(mime)
        assert editor.eventFilter(editor.window, drop) is False, drop

    assert editor.window.windowTitle() == before_title
    assert editor._save_path is None
    assert editor.runtime.doc is before_doc
