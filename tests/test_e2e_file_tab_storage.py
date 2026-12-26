# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session, part 7 - the File tab's storage half, run for real."""

from __future__ import annotations

import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export; ruff-safe)
)
from e2e_helpers import (
    document_texts,
    focus_at,
    type_chars,
    type_text,
    wait_for_open,
)
from PySide6.QtWidgets import QFileDialog

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.export_pipeline import run_export
from solidwriting.ui.image_registry import registered_images, resolve_image

#: ``tools/fixtures/docx`` - the real .docx corpus.
INPUTS = Path(__file__).resolve().parents[1] / "tools" / "fixtures" / "docx"
#: A real OOXML-produced file (the shell's own sample corpus).
REAL_DOCX = INPUTS / "00_real_word_basic.docx"
#: The corpus file that carries an embedded image (``sw-media:0``).
IMAGE_DOCX = INPUTS / "05_sdt_image_rtl_sections.docx"

_OPEN = "getOpenFileName"
_SAVE = "getSaveFileName"


@contextlib.contextmanager
def file_dialogs(
    *, open_path: str = "", save_path: str = "", selected: str = ""
) -> Iterator[list[tuple[str, str]]]:
    """Answer ``QFileDialog``'s two statics instead of running them.

    The suite has no event loop, so the real statics would hang the run
    (``e2e_helpers.dialog_watch`` patches them to record-and-return ``("", "")``); these tests
    need a REAL path back, so the replacement records ``(entry point, directory argument)`` -
    the directory argument is the default file name the handler offered - and answers the path
    it was given, or ``""`` for both, which is what a dismissed dialog returns.
    """
    calls: list[tuple[str, str]] = []
    names = (_OPEN, _SAVE)
    saved: dict[str, tuple[type, Any]] = {}
    for name in names:
        owner = next(k for k in QFileDialog.__mro__ if name in k.__dict__)
        saved[name] = (owner, owner.__dict__[name])

    def _record(name: str, args: tuple[Any, ...], path: str) -> tuple[str, str]:
        directory = str(args[2]) if len(args) > 2 else ""
        calls.append((name, directory))
        return (path, selected)

    def fake_open(*args: Any, **_kwargs: Any) -> tuple[str, str]:
        return _record(_OPEN, args, open_path)

    def fake_save(*args: Any, **_kwargs: Any) -> tuple[str, str]:
        return _record(_SAVE, args, save_path)

    QFileDialog.getOpenFileName = staticmethod(fake_open)  # type: ignore[method-assign]
    QFileDialog.getSaveFileName = staticmethod(fake_save)  # type: ignore[method-assign]
    try:
        yield calls
    finally:
        for name, (owner, value) in saved.items():
            if owner is QFileDialog:
                setattr(QFileDialog, name, value)
            else:
                delattr(QFileDialog, name)  # drop the shadow, reveal the inherited one


def file_button(editor: Any, item_id: str) -> Any:
    """The File-tab button node for ``item_id`` (the tab shown first, as a user sees it)."""
    editor.ribbon.button("file").click()
    return editor._ribbon_ctl.items_by_id[item_id]


def test_file_tab_open_replaces_the_document_and_resets_undo(
    build: Any, qapp: Any
) -> None:
    """File ▸ ``Open .docx`` imports a real OOXML file into the LIVE shell.

assertions pin: the incoming document is the import pipeline's own output,
    the outgoing session is gone (no undo can reach back into it - the fresh
editor's change head is 0, ``resetSaveBaseline`` ), the selection and
    the window title follow, the layout tree was re-laid-out over the new doc,
    and the shell still accepts edits afterwards (the runtime object survives;
    its seams, ribbon and view all point at the new tree)."""
    editor = build()
    type_text(editor, "typed before the swap")
    assert editor.runtime.can_undo, "the pre-swap edit must have a history"
    old_doc = editor.runtime.doc

    with file_dialogs(open_path=str(REAL_DOCX)) as calls:
        node = file_button(editor, "file.open.open-a-word-document")
        node.widget.click()

    assert calls == [(_OPEN, "")], calls  # the picker offered no default name
    assert wait_for_open(editor, qapp)
    expected = run_import(REAL_DOCX.read_bytes()).doc
    assert editor.runtime.doc is not old_doc
    assert document_texts(editor.runtime.doc) == document_texts(expected)
    # The fresh editor's undo history: nothing left to pop, head back at 0.
    assert editor.runtime.can_undo is False
    assert editor.runtime.can_redo is False
    assert editor.runtime.change_head() == 0
    # Selection, title and paint state all followed ( / ).
    assert editor.runtime.selection is None
    assert editor.window.windowTitle() == "00_real_word_basic - SolidWriting"
    assert editor.flash_item.text().startswith("Opened 00_real_word_basic.docx")
    assert editor.tree.pages, "the relayout did not run over the new document"
    # The shell keeps working: a fresh edit lands in the NEW document and is
    # the first entry of the NEW history.
    focus_at(editor, editor.runtime.doc.blocks[0].id, 0)
    type_chars(editor, "!")
    assert document_texts(editor.runtime.doc)[0].startswith("!")
    assert editor.runtime.can_undo
    assert editor.runtime.change_head() == 1


def test_file_tab_open_imports_odt_from_the_default_supported_filter(
    build: Any, qapp: Any, tmp_path: Path, monkeypatch: Any
) -> None:
    editor = build()
    type_text(editor, "OpenDocument source")
    odt_path = tmp_path / "OpenDocument.odt"
    odt_bytes = run_export(editor.runtime.doc, "odt").bytes
    odt_path.write_bytes(odt_bytes)
    expected = run_import(odt_bytes).doc
    type_text(editor, " changed after export")

    filters: list[str] = []

    def choose_odt(*args: Any, **_kwargs: Any) -> tuple[str, str]:
        filters.append(str(args[3]) if len(args) > 3 else "")
        return str(odt_path), filters[-1]

    monkeypatch.setattr(
        QFileDialog,
        "getOpenFileName",
        staticmethod(choose_odt),
    )

    node = file_button(editor, "file.open.open-a-word-document")
    node.widget.click()

    assert filters == [
        "Documents (*.docx *.docm *.doc *.odt);;"
        "OOXML documents (*.docx *.docm *.doc);;"
        "OpenDocument Text (*.odt);;All files (*)"
    ]
    assert wait_for_open(editor, qapp)
    assert document_texts(editor.runtime.doc) == document_texts(expected)
    assert editor.window.windowTitle() == "OpenDocument - SolidWriting"
    assert editor._save_path == odt_path


def test_file_tab_save_as_writes_real_pdf_and_docx_bytes(
    build: Any, tmp_path: Path
) -> None:
    """File ▸ ``Save As`` runs the real pipeline to disk - ONE dialog, the type
    filter picks the format (the inactive Export pair folded into Save As)."""
    editor = build()
    editor.set_doc_title("My Report.docx")  
    type_text(editor, "exported content")

    pdf_path = tmp_path / "My Report.pdf"
    with file_dialogs(
        save_path=str(pdf_path), selected="PDF document (*.pdf)"
    ) as calls:
        node = file_button(editor, "file.save.save-as-a-docx-or-pdf")
        node.widget.click()
    assert calls == [(_SAVE, "My Report.docx")]  # docx default; the filter picks PDF
    assert pdf_path.is_file()
    assert pdf_path.read_bytes().startswith(b"%PDF")
    assert editor.flash_item.text().startswith("Exported My Report.pdf")

    docx_path = tmp_path / "My Report.docx"
    with file_dialogs(save_path=str(docx_path)) as calls:
        node = file_button(editor, "file.save.save-as-a-docx-or-pdf")
        node.widget.click()
    assert calls == [(_SAVE, "My Report.docx")]
    assert docx_path.read_bytes()[:2] == b"PK"
    assert editor.flash_item.text().startswith("Exported My Report.docx")

    reopened = run_import(docx_path.read_bytes()).doc
    assert any("exported content" in text for text in document_texts(reopened))


def test_save_as_writes_a_roundtrippable_odt(
    build: Any, tmp_path: Path
) -> None:
    """Save As creates an ODT and the following Save keeps that format."""
    editor = build()
    type_text(editor, "OpenDocument content")
    odt_path = tmp_path / "OpenDocument.odt"

    with file_dialogs(
        save_path=str(odt_path),
        selected="OpenDocument Text (*.odt)",
    ) as calls:
        node = file_button(editor, "file.save.save-as-a-docx-or-pdf")
        node.widget.click()

    assert calls == [(_SAVE, "document.docx")]
    assert odt_path.is_file()
    assert run_import(odt_path.read_bytes()).doc.blocks
    assert editor._save_path == odt_path

    editor._ribbon_ctl.items_by_id["file.save.save-the-document"].widget.click()

    reopened = run_import(odt_path.read_bytes()).doc
    assert any("OpenDocument content" in text for text in document_texts(reopened))
    assert odt_path.read_bytes().startswith(b"PK")


def test_a_cancelled_file_dialog_leaves_the_document_untouched(
    build: Any, tmp_path: Path
) -> None:
    """All three storage buttons are answered with ``("", "")`` (what
    ``e2e_helpers.dialog_watch`` returns): the document, the selection, the
    undo history, the window title and the flash slot are exactly as they were,
    no file is created, and nothing is recorded as unavailable (these are live
    commands now)."""
    editor = build()
    type_text(editor, "keep me")
    doc = editor.runtime.doc
    head = editor.runtime.change_head()
    title = editor.window.windowTitle()
    flash = editor.flash_item.text()

    with file_dialogs() as calls:  # no path ⇒ both dialogs "cancelled"
        opened = file_button(editor, "file.open.open-a-word-document")
        opened.widget.click()
        editor._ribbon_ctl.items_by_id["file.save.save-the-document"].widget.click()
        editor._ribbon_ctl.items_by_id[
            "file.save.save-as-a-docx-or-pdf"
        ].widget.click()

    assert calls == [
        (_OPEN, ""),  # Open offers no default name
        (_SAVE, "document.docx"),  # Save with no target ⇒ the docx save dialog
        (_SAVE, "document.docx"),  # Save As (untitled ⇒ ``currentDocBaseName()``)
    ]
    assert editor.runtime.doc is doc
    assert editor.runtime.change_head() == head
    assert editor.window.windowTitle() == title
    assert editor.flash_item.text() == flash  # no report for a dismissed dialog
    assert list(tmp_path.iterdir()) == []  # no bytes were written anywhere
    assert editor._ribbon_ctl.unavailable == []


def test_opening_a_docx_registers_its_media_for_the_paint_layer(
    build: Any, qapp: Any
) -> None:
    """The imported file's image bytes land in the registry BEFORE the swap.

``replaceDocument`` repaints immediately, so the paint layer resolves
    ``sw-media:0`` on the first frame - registering afterwards would show
    placeholders until something forced a repaint. The registry is the app's
    media store (``run_solidwriting.py`` wires the same call for the CLI loader)."""
    editor = build()
    with file_dialogs(open_path=str(IMAGE_DOCX)):
        node = file_button(editor, "file.open.open-a-word-document")
        node.widget.click()

    assert wait_for_open(editor, qapp)
    collected = run_import(
        IMAGE_DOCX.read_bytes(), None, RunImportOpts(collect_media_bytes=True)
    ).media
    assert collected, "the fixture must carry an image for this test to mean anything"
    registry = registered_images()
    for medium in collected:
        assert registry.get(medium.src) == medium.bytes, medium.src
        assert resolve_image(medium.src) is not None, medium.src  # the layer can paint it
    assert editor.flash_item.text().startswith("Opened 05_sdt_image_rtl_sections.docx")


def test_opening_an_unreadable_file_reports_the_error_and_keeps_the_document(
    build: Any, qapp: Any, tmp_path: Path
) -> None:
    """``showNotice('Could not open "…": …')`` has no toast in this app, so the same wording lands
    in the status bar's
    transient slot. The live document, its undo history and the window title
    are untouched - the swap never happened."""
    editor = build()
    type_text(editor, "still here")
    doc = editor.runtime.doc
    head = editor.runtime.change_head()
    title = editor.window.windowTitle()

    bad = tmp_path / "broken.docx"
    bad.write_bytes(b"certainly not a zip container")
    with file_dialogs(open_path=str(bad)) as calls:
        node = file_button(editor, "file.open.open-a-word-document")
        node.widget.click()

    assert wait_for_open(editor, qapp)
    assert calls == [(_OPEN, "")]
    assert editor.runtime.doc is doc
    assert editor.runtime.change_head() == head
    assert editor.runtime.can_undo, "the pre-existing history must have survived"
    assert editor.window.windowTitle() == title  # setDocTitleFromFile never ran
    assert editor.flash_item.text().startswith('Could not open "broken.docx":')
    assert editor._ribbon_ctl.unavailable == []
