# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session, part 8 - the Word-standard application chords.

What these tests pin, one per chord:

Harness: session ``qapp`` (tests/conftest.py), no event loop - the dialogs
are answered by ``test_e2e_file_tab_storage.file_dialogs`` (reused: it
records ``(entry point, default name)`` and hands back a REAL path), and each
chord fires through ``QShortcut.activated.emit()``, the same seam
``test_e2e_find_replace`` uses for Ctrl+F. Save-in-place tests only ever
write ``tmp_path`` copies - the corpus fixture itself is never a target."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export; ruff-safe)
)
from e2e_helpers import document_texts, type_text, wait_for_open
from PySide6.QtCore import Qt
from test_e2e_file_tab_storage import REAL_DOCX, file_dialogs

from solidwriting.formats.builder import DocumentBuilder

#: The window chords, in canonical order (the key the app stores).
#: the status-bar zoom chords and the Ctrl+/ shortcuts sheet.
CHORDS = (
    "Alt+F2",
    "Alt+Shift+F2",
    "Ctrl++",
    "Ctrl+-",
    "Ctrl+/",
    "Ctrl+Alt+F2",
    "Ctrl+Alt+I",
    "Ctrl+H",
    "Ctrl+N",
    "Ctrl+O",
    "Ctrl+P",
    "Ctrl+S",
    "Ctrl+Shift+S",
    "Ctrl+Shift+X",
    "Shift+F4",
)


def test_the_word_standard_chords_are_bound_on_the_shell_window(
    build: Any,
) -> None:
    """The window chords, exactly, all owned by the shell window."""
    editor = build()
    assert sorted(editor._app_shortcuts) == list(CHORDS)
    for sequence, shortcut in editor._app_shortcuts.items():
        assert shortcut.key().toString() == sequence
        assert shortcut.context() == Qt.ShortcutContext.WindowShortcut
        assert shortcut.parent() is editor.window, sequence

    assert editor._shortcut_f not in editor._app_shortcuts.values()
    # No editing chord was swallowed by the application layer.
    assert "Ctrl+B" not in editor._app_shortcuts
    assert "Ctrl+Z" not in editor._app_shortcuts


def test_ctrl_s_prompts_once_and_the_next_save_writes_in_place(
    build: Any, tmp_path: Path
) -> None:
    """Ctrl s prompts once and the next save writes in place."""
    editor = build()
    type_text(editor, "saved text")
    target = tmp_path / "My Doc.docx"

    with file_dialogs(save_path=str(target)) as calls:
        editor._app_shortcuts["Ctrl+S"].activated.emit()
    assert calls == [("getSaveFileName", "document.docx")]
    assert target.read_bytes()[:2] == b"PK"
    assert editor.flash_item.text().startswith("Exported My Doc.docx")
    assert editor._save_path == target

    first_bytes = target.read_bytes()
    type_text(editor, " more")
    with file_dialogs() as calls:  # a cancelled dialog would record its entry
        editor._app_shortcuts["Ctrl+S"].activated.emit()
    assert calls == [], "save-in-place must not open a dialog"
    assert target.read_bytes() != first_bytes  # the edit is in the file now
    assert editor.flash_item.text().startswith("Saved My Doc.docx")


def test_ctrl_shift_s_always_prompts_and_retargets_the_in_place_save(
    build: Any, tmp_path: Path
) -> None:
    """Save As is the SAME ``export_as("docx")`` flow, minus the target memory.

    With a target already set by an earlier Ctrl+S, Ctrl+Shift+S still opens
    the dialog (Word's Save As), the new choice becomes Ctrl+S's target, and
    the old file is left exactly as it was.
    """
    editor = build()
    first = tmp_path / "first.docx"
    with file_dialogs(save_path=str(first)) as calls:
        editor._app_shortcuts["Ctrl+S"].activated.emit()
    assert calls == [("getSaveFileName", "document.docx")]
    first_bytes = first.read_bytes()

    second = tmp_path / "second.docx"
    with file_dialogs(save_path=str(second)) as calls:
        editor._app_shortcuts["Ctrl+Shift+S"].activated.emit()
    assert calls == [("getSaveFileName", "document.docx")], "Save As must prompt"
    assert second.read_bytes()[:2] == b"PK"
    assert editor._save_path == second

    # Ctrl+S follows the RETARGET: silent write, no dialog.
    type_text(editor, " retargeted")
    with file_dialogs() as calls:
        editor._app_shortcuts["Ctrl+S"].activated.emit()
    assert calls == []
    assert first.read_bytes() == first_bytes  # the old target was not touched
    assert editor.flash_item.text().startswith("Saved second.docx")


def test_ctrl_o_opens_a_docx_and_points_ctrl_s_at_that_file(
    build: Any, qapp: Any, tmp_path: Path
) -> None:
    """Ctrl+O runs ``openDocxFile`` and adopts the file as target.

The open half is the import pipeline (import → media registration →
    ``replaceDocument`` → ``setDocTitleFromFile``); the shortcut adds the target: the
    next Ctrl+S writes back to the opened file silently (Word's Open → Save).
    The corpus fixture is copied into ``tmp_path`` first - the save-in-place
    test must never rewrite the fixture itself."""
    editor = build()
    opened = tmp_path / "00_real_word_basic.docx"
    opened.write_bytes(REAL_DOCX.read_bytes())
    type_text(editor, "replaced by the import")

    with file_dialogs(open_path=str(opened)) as calls:
        editor._app_shortcuts["Ctrl+O"].activated.emit()
    assert calls == [("getOpenFileName", "")]  # Open offers no default name
    assert wait_for_open(editor, qapp)
    assert editor.window.windowTitle() == "00_real_word_basic - SolidWriting"
    assert editor.flash_item.text().startswith("Opened 00_real_word_basic.docx")
    assert editor._save_path == opened

    with file_dialogs() as calls:  # in place: no dialog
        editor._app_shortcuts["Ctrl+S"].activated.emit()
    assert calls == []
    assert editor.flash_item.text().startswith("Saved 00_real_word_basic.docx")
    assert opened.read_bytes()[:2] == b"PK"


def test_ctrl_p_prints_to_a_real_pdf_and_never_becomes_the_save_target(
    build: Any, tmp_path: Path
) -> None:
    """Ctrl+P routes to the export pipeline - the app's only print surface."""
    editor = build()
    type_text(editor, "print me")
    pdf = tmp_path / "out.pdf"

    with file_dialogs(save_path=str(pdf)) as calls:
        editor._app_shortcuts["Ctrl+P"].activated.emit()
    assert calls == [("getSaveFileName", "document.pdf")]
    assert pdf.read_bytes().startswith(b"%PDF")
    assert editor.flash_item.text().startswith("Exported out.pdf")
    assert editor._save_path is None


def test_export_swaps_the_target_only_after_the_whole_write_succeeded(
    build: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed export leaves the file that was already there untouched.

    A plain ``Path.write_bytes`` opens the TARGET itself, so a
    failure part-way through a write truncated the file it was replacing.
    The bytes go to a ``.part`` sibling first and ``os.replace`` - atomic on
    both platforms - swaps it in only once the whole write landed. Swapping
    a refused one therefore keeps the old bytes, cleans the temp away and
    reports through the status bar like any other export failure.
    """
    editor = build()
    target = tmp_path / "out.pdf"

    # The happy path: the swap lands and no temp is left beside it.
    with file_dialogs(save_path=str(target)):
        editor._app_shortcuts["Ctrl+P"].activated.emit()
    assert target.read_bytes().startswith(b"%PDF")
    assert not list(tmp_path.glob("*part")), "the temp was swapped in, not left"

    # A target that already holds something worth keeping.
    original = b"%PDF-1.4 the bytes already on disk"
    target.write_bytes(original)

    def refuse_swap(_src: object, _dst: object) -> None:
        raise OSError("swap refused")

    monkeypatch.setattr("solidwriting.ui.main_window.os.replace", refuse_swap)
    with file_dialogs(save_path=str(target)) as calls:
        editor._app_shortcuts["Ctrl+P"].activated.emit()

    assert calls == [("getSaveFileName", "document.pdf")]
    assert target.read_bytes() == original, "a failed swap must keep the old file"
    assert not list(tmp_path.glob("*part")), "the half-written temp is cleaned up"
    assert editor.flash_item.text().startswith('Could not export "out.pdf"')


def test_ctrl_n_starts_a_blank_document_and_forgets_the_save_target(
    build: Any, tmp_path: Path
) -> None:
    """Ctrl+N swaps in the blank document ``run_solidwriting.py`` mounts with."""
    editor = build()
    type_text(editor, "about to vanish")
    assert editor.runtime.can_undo
    target = tmp_path / "target.docx"
    with file_dialogs(save_path=str(target)):
        editor._app_shortcuts["Ctrl+S"].activated.emit()
    assert target.is_file()

    editor._app_shortcuts["Ctrl+N"].activated.emit()

    blank = DocumentBuilder.create().build()
    assert document_texts(editor.runtime.doc) == document_texts(blank)
    assert editor.runtime.can_undo is False
    assert editor.runtime.can_redo is False
    assert editor.window.windowTitle() == "Untitled document - SolidWriting"
    assert editor._save_path is None
    assert editor.flash_item.text() == "New blank document."

    with file_dialogs() as calls:  # the target died ⇒ Ctrl+S prompts again
        editor._app_shortcuts["Ctrl+S"].activated.emit()
    assert calls == [("getSaveFileName", "Untitled document.docx")]


def test_the_file_tab_save_button_is_live_and_runs_the_ctrl_s_flow(
    build: Any, tmp_path: Path
) -> None:
    """The File tab's Save is live: enabled, nothing unavailable, real bytes."""
    editor = build()
    type_text(editor, "file save")
    save_btn = editor._ribbon_ctl.items_by_id["file.save.save-the-document"].widget
    assert save_btn.isEnabled()
    assert "NOT AVAILABLE" not in save_btn.toolTip()

    target = tmp_path / "file-save.docx"
    with file_dialogs(save_path=str(target)) as calls:
        save_btn.click()
    assert calls == [("getSaveFileName", "document.docx")]
    assert target.read_bytes()[:2] == b"PK"
    assert editor.flash_item.text().startswith("Exported file-save.docx")
    assert editor._ribbon_ctl.unavailable == []


def test_the_chords_belong_to_the_app_so_they_work_without_a_ribbon(
    build: Any, tmp_path: Path
) -> None:
    """``ribbon=False`` still saves: the flows live on the shell, not the chrome."""
    editor = build(ribbon=False)
    assert editor._ribbon_ctl is None
    assert sorted(editor._app_shortcuts) == list(CHORDS)

    target = tmp_path / "no-ribbon.docx"
    with file_dialogs(save_path=str(target)) as calls:
        editor._app_shortcuts["Ctrl+S"].activated.emit()
    assert calls == [("getSaveFileName", "document.docx")]
    assert target.read_bytes()[:2] == b"PK"
    assert editor.flash_item.text().startswith("Exported no-ribbon.docx")


def test_ctrl_shift_x_toggles_strikethrough_over_a_range(build: Any) -> None:
    """Word's Strikethrough chord.

``Ctrl+Shift+X`` fires ``toggle_style("strikethrough")`` on the window
    shortcut, so the strike lands on the actual runs of the selected range
(the same runtime seam the context-menu row uses, runtime.py )."""
    from solidwriting.model.position import DocPosition, DocSelection  # noqa: PLC0415

    editor = build()
    editor.set_selection(
        DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 5))
    )
    editor._app_shortcuts["Ctrl+Shift+X"].activated.emit()
    assert editor.runtime.doc.blocks[0].runs[0].style.strikethrough is True
    # Second press flips it back off (toggle).
    editor._app_shortcuts["Ctrl+Shift+X"].activated.emit()
    assert editor.runtime.doc.blocks[0].runs[0].style.strikethrough is False


def test_ctrl_slash_opens_the_shortcuts_cheatsheet_once(build: Any) -> None:
    """Ctrl+/ opens the implemented shortcut sheet (``ui/shortcuts_cheatsheet``).

Modeless and single-instance: the second press raises the same sheet
    instead of stacking a twin, and closing it releases the managed surface
    synchronously (the e2e teardown asserts the stack ends empty)."""
    from solidwriting.ui.surface_manager import has_open_surface  # noqa: PLC0415

    editor = build()
    editor._app_shortcuts["Ctrl+/"].activated.emit()
    sheet = editor._shortcuts_sheet
    assert sheet is not None
    assert sheet.dialog.accessibleName() == "Keyboard shortcuts"
    assert sheet.dialog.isVisible()
    assert has_open_surface()

    # Second press: the same instance, no twin sheet.
    editor._app_shortcuts["Ctrl+/"].activated.emit()
    assert editor._shortcuts_sheet is sheet

    # Closing pops the surface synchronously and the host callback clears
    # the handle (the same seam an OS window close uses).
    sheet.close()
    assert editor._shortcuts_sheet is None
    assert not has_open_surface()
