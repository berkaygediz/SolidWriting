# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session, part 3 - find and replace on a document you just typed.

Unlike ``test_main_window_shell`` (a ``FakeSearch`` that records the seam calls) and
``test_search_engine`` (the engine in isolation), everything here runs on the shell's DEFAULT
backend - ``solidwriting.ui.search_engine.create_search_backend`` (main_window.py ) over a
document this test typed character by character - and asserts on the DOCUMENT and on the
counter a user reads.
"""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import named_key, paragraph_texts, press_caret, type_text
from PySide6.QtCore import Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QToolButton

from solidwriting.ui.surface_manager import has_open_surface

#: Four occurrences of the query, typed in one go.
TYPED = "alpha beta alpha beta alpha beta alpha"

QUERY = "alpha"


def _enter() -> QKeyEvent:
    """Return pressed on the find input (Qt pairs it with a ShortcutOverride;
    only the KeyPress may act - see ``FindBar.eventFilter``)."""
    return named_key(int(Qt.Key.Key_Return), text="\r")


def _escape() -> QKeyEvent:
    """Escape."""
    return named_key(int(Qt.Key.Key_Escape))


def _open_typed_find(editor: Any) -> None:
    """Ctrl+F, then type the query into the find field - a real search."""
    editor._shortcut_f.activated.emit()
    assert editor.find_bar.is_open is True
    editor.find_bar.find_input.setText(QUERY)


def _find_buttons(editor: Any) -> dict[str, QToolButton]:
    """Find buttons."""
    return {b.accessibleName(): b for b in editor.find_bar.findChildren(QToolButton)}


def test_a_search_finds_every_occurrence_the_user_can_see(build: Any) -> None:
    """Type, Ctrl+F, read the counter, press Enter to step - the whole gesture.

    The counter counts the matches in the document as it stands, so it can
    only be right if both the typing and the search ran for real.
    """
    editor = build()
    type_text(editor, TYPED)
    assert "".join(paragraph_texts(editor)).count(QUERY) == 4

    _open_typed_find(editor)
    assert editor.find_bar.counter.text() == "1/4"
    assert editor.runtime.search_query == QUERY  

    QApplication.sendEvent(editor.find_bar.find_input, _enter())
    assert editor.find_bar.counter.text() == "2/4"
    editor.close_find()


def test_a_query_with_no_hits_reports_no_matches_and_keeps_the_text(
    build: Any,
) -> None:
    """A typo in the search must not touch the document - the bar says
    ``No matches`` and the paragraphs are byte-identical afterwards."""
    editor = build()
    type_text(editor, TYPED)
    before = paragraph_texts(editor)
    editor._shortcut_f.activated.emit()
    editor.find_bar.find_input.setText("zzzz")
    assert editor.find_bar.counter.text() == "No matches"
    assert paragraph_texts(editor) == before
    editor.close_find()


def test_replace_all_rewrites_the_document_and_reports_how_many(
    build: Any,
) -> None:
    """Replace all rewrites the document and reports how many."""
    editor = build()
    type_text(editor, TYPED)
    _open_typed_find(editor)
    editor.find_bar.replace_input.setText("alpha2")

    editor.find_bar._replace_all()

    after = "".join(paragraph_texts(editor))
    assert after.count("alpha2") == 4, after
    assert after.count(QUERY) == 4  # "alpha2" still contains the query
    assert editor.find_bar.counter.text() == "1/4 (4 replaced)"
    editor.close_find()


def test_replace_all_with_no_hits_replaces_nothing_and_says_so(build: Any) -> None:
    """The empty-corpus corner: Replace All on a query nobody wrote must leave
    the document alone and report a zero count instead of pretending."""
    editor = build()
    type_text(editor, TYPED)
    before = paragraph_texts(editor)
    editor._shortcut_f.activated.emit()
    editor.find_bar.find_input.setText("zzzz")
    assert editor.find_bar.counter.text() == "No matches"
    editor.find_bar.replace_input.setText("whatever")

    editor.find_bar._replace_all()

    assert paragraph_texts(editor) == before
    counter = editor.find_bar.counter.text()
    assert counter.startswith("No matches"), counter
    assert "(0 replaced)" in counter, counter
    editor.close_find()


def test_closing_the_find_bar_drops_the_query_and_reopens_with_its_history(
    build: Any,
) -> None:
    """Closing the find bar drops the query and reopens with its history."""
    editor = build()
    type_text(editor, TYPED)
    _open_typed_find(editor)
    assert editor.find_bar.counter.text() == "1/4"

    editor.close_find()

    assert editor.find_bar.is_open is False
    assert editor.runtime.search_query is None  
    assert has_open_surface() is False

    editor._shortcut_f.activated.emit()
    assert editor.find_bar.is_open is True
    assert editor.find_bar.find_input.text() == QUERY  # the field is not wiped
    assert editor.find_bar.counter.text() == "1/4"  # the search re-ran
    editor.close_find()


def test_replace_current_rewrites_exactly_the_current_match(build: Any) -> None:
    """``test_search_engine`` pins the engine seam in isolation; this is the
    widget a user clicks, over the shell's DEFAULT backend, with the document
    they just typed."""
    editor = build()
    type_text(editor, TYPED)
    before = "".join(paragraph_texts(editor))
    _open_typed_find(editor)
    assert editor.find_bar.counter.text() == "1/4"
    editor.find_bar.replace_input.setText("alpha2")

    buttons = _find_buttons(editor)
    assert "Replace current" in buttons and "Replace all" in buttons
    buttons["Replace current"].click()

    after = "".join(paragraph_texts(editor))
    assert after != before, "Replace rewrote nothing"
    assert after.count("alpha2") == 1, after  # exactly the current match
    assert after.replace("alpha2", QUERY) == before, "another match was touched"
    assert editor.find_bar.counter.text() == "1/4"  # 4 left: "alpha2" still matches
    editor.close_find()


def test_escape_closes_the_find_bar_and_returns_focus_to_the_canvas(
    build: Any, qapp: Any
) -> None:
    """The window has to be shown for Qt to move focus at all (a hidden top level
    has nowhere to put it), which is also what a real session looks like:
    click → Ctrl+F → search → Escape → keep typing."""
    editor = build()
    editor.window.resize(900, 600)
    editor.window.show()
    for _ in range(3):
        qapp.processEvents()

    press_caret(editor)  # click first: focus lands on the canvas
    assert type(qapp.focusWidget()).__name__ == "PaintView", qapp.focusWidget()

    editor._shortcut_f.activated.emit()
    assert editor.find_bar.is_open is True
    assert qapp.focusWidget() is editor.find_bar.find_input

    QApplication.sendEvent(editor.find_bar.find_input, _escape())
    qapp.processEvents()

    assert editor.find_bar.is_open is False
    assert has_open_surface() is False
    assert editor.runtime.search_query is None
    assert type(qapp.focusWidget()).__name__ == "PaintView", (
        "Escape did not hand focus back to the canvas",
        qapp.focusWidget(),
    )
