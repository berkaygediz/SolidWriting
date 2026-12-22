# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""The Home ▸ Editing column and what it leaves behind.

Harness: session ``qapp`` + the shared ``build`` fixture; ``build``'s teardown
asserts no surface is left open, so every test closes the bar it opened."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from e2e_helpers import char_key, doc_of, paragraph_texts, send
from PySide6.QtWidgets import QFrame

from solidwriting.ui.surface_manager import has_open_surface

#: The document the round trip starts from (three 12-character paragraphs).
ORIGINAL = ["alpha beta 0", "alpha beta 1", "alpha beta 2"]

#: What "alpha" → "omega" leaves behind - the same words, the same lengths.
OMEGA = ["omega beta 0", "omega beta 1", "omega beta 2"]

#: The probe-verified status line of ``ORIGINAL`` (``refreshStatus`` ).
ORIGINAL_STATUS = "9 words · 36 characters"


def _bars(editor: Any) -> list[Any]:
    """Every find-bar frame under the shell window (there may only be one)."""
    return [
        frame
        for frame in editor.window.findChildren(QFrame)
        if frame.objectName() == "sw-find-bar"
    ]


def test_a_find_replace_roundtrip_restores_the_original_text(build: Any) -> None:
    """Alpha → omega → alpha puts every byte back, counter included.

    The status line is asserted on BOTH halves: replacing an equal-length word
    must leave ``9 words · 36 characters`` alone, which is only possible if the
    counter reads the document rather than the find field.
    """
    editor = build(doc=doc_of(*ORIGINAL))
    assert editor.word_item.text() == ORIGINAL_STATUS
    editor._ribbon_ctl.items_by_id["home.editing.find-replace"].run()
    assert editor.find_bar.is_open is True
    assert editor.find_bar.replace_input is not None  # editable mount

    editor.find_bar.find_input.setText("alpha")
    assert editor.find_bar.counter.text() == "1/3"
    editor.find_bar.replace_input.setText("omega")
    editor.find_bar._replace_all()

    assert paragraph_texts(editor) == OMEGA
    assert editor.find_bar.counter.text() == "No matches (3 replaced)"  
    assert editor.word_item.text() == ORIGINAL_STATUS

    editor.find_bar.find_input.setText("omega")
    editor.find_bar.replace_input.setText("alpha")
    editor.find_bar._replace_all()

    assert paragraph_texts(editor) == ORIGINAL, "the round trip changed the text"
    assert editor.word_item.text() == ORIGINAL_STATUS
    editor.close_find()
    assert has_open_surface() is False


def test_the_ribbon_find_and_replace_buttons_share_one_find_bar(build: Any) -> None:
    """Find and Replace call the same ``openFind``.

Two more clicks on Find, then the Replace button: still ONE bar, one open
    surface, one frame in the window. Closing it leaves the widget in place
    (hidden) rather than spawning a sibling."""
    editor = build(doc=doc_of(*ORIGINAL))
    items = editor._ribbon_ctl.items_by_id
    bar = editor.find_bar

    items["home.editing.find-replace"].run()
    items["home.editing.find-replace"].run()

    assert editor.find_bar is bar and bar.is_open is True
    assert has_open_surface() is True
    assert _bars(editor) == [bar], "a second find bar appeared"

    items["home.editing.replace"].run()

    assert editor.find_bar is bar and bar.is_open is True
    assert has_open_surface() is True
    assert _bars(editor) == [bar], "Replace opened a different surface"

    editor.close_find()

    assert editor.find_bar is bar and bar.is_open is False
    assert has_open_surface() is False
    assert _bars(editor) == [bar], "closing destroyed the bar instead of hiding it"


def test_the_ribbon_select_all_works_while_the_find_bar_is_open(build: Any) -> None:
    """Select All covers the document, bar or no bar.

The find bar keeps the keyboard focus while it is open, so this is the
    case that would silently do nothing: the selection must still span first
    block offset 0 to the end of the last block, before AND after the bar
    closes."""
    editor = build(doc=doc_of(*ORIGINAL))
    items = editor._ribbon_ctl.items_by_id

    items["home.editing.find-replace"].run()
    assert editor.find_bar.is_open is True

    items["home.editing.select-all"].run()

    selection = editor.runtime.selection
    assert selection is not None, "Select All did nothing while the bar was open"
    assert (selection.anchor.block_id, selection.anchor.offset) == ("p0", 0)
    assert (selection.focus.block_id, selection.focus.offset) == ("p2", len(ORIGINAL[-1]))

    editor.close_find()

    items["home.editing.select-all"].run()

    selection = editor.runtime.selection
    assert selection is not None, "Select All stopped working after the bar closed"
    assert (selection.anchor.block_id, selection.anchor.offset) == ("p0", 0)
    assert (selection.focus.block_id, selection.focus.offset) == ("p2", len(ORIGINAL[-1]))


def test_select_all_then_typing_rewrites_the_whole_document(build: Any, qapp: Any) -> None:
    """The selection is consumed by one keystroke, and the count follows."""
    editor = build(doc=doc_of(*ORIGINAL))
    editor.window.resize(900, 700)
    editor.window.show()
    qapp.processEvents()
    assert editor.word_item.text() == ORIGINAL_STATUS

    editor._ribbon_ctl.items_by_id["home.editing.select-all"].run()
    send(editor, char_key("Z"))

    assert paragraph_texts(editor) == ["Z"], "the whole document was not replaced"
    assert editor.word_item.text() == "1 word · 1 character"


def test_replace_all_refreshes_the_word_count(build: Any, qapp: Any) -> None:
    """Replace All re-runs ``refreshStatus``; the counter is never stale.

The find bar reports its own tally (``No matches (1 replaced)``, )
    while the STATUS bar reports the document (``4 words · 25 characters``) -
    two counters, both correct, after the same edit."""
    editor = build()
    editor.window.resize(900, 700)
    editor.window.show()
    qapp.processEvents()
    assert editor.word_item.text() == "2 words · 11 characters"
    original = paragraph_texts(editor)

    editor.open_find()
    assert editor.find_bar.replace_input is not None
    editor.find_bar.find_input.setText("hello")
    assert editor.find_bar.counter.text() == "1/1"
    editor.find_bar.replace_input.setText("greetings dear friend")
    editor.find_bar._replace_all()

    assert paragraph_texts(editor) != original, "Replace All changed nothing"
    assert editor.find_bar.counter.text() == "No matches (1 replaced)"
    assert editor.word_item.text() == "4 words · 27 characters"
    editor.close_find()
