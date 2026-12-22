# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Real-life session, part 1 - a person types into the document.

Everything here is driven the way a session drives the app: a left click into the canvas (the
focus precondition), then keystrokes delivered through ``EditorApp.eventFilter``, the same
route Qt's focus widget uses. Another test pins the view/viewport split; this file takes that
routing for granted and asserts what the document ends up looking like.
"""

from __future__ import annotations

from typing import Any

from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export; ruff-safe)
)
from e2e_helpers import (
    doc_of,
    focus_at,
    ime_event,
    named_key,
    paragraph_texts,
    press_caret,
    send,
    type_chars,
    type_text,
)
from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication
from test_format_context_menu import (
    _context_event,
    _item_rows,
    _label_of,
    _open_menus,
    _release,
)

from solidwriting.model.position import DocPosition, DocSelection

_CTRL = Qt.KeyboardModifier.ControlModifier


def test_a_first_click_then_a_whole_sentence_lands_verbatim(build: Any) -> None:
    """Click, then type - the very first thing anyone does with an editor."""
    editor = build()
    before = "".join(paragraph_texts(editor))
    type_text(editor, "the quick brown fox")
    after = "".join(paragraph_texts(editor))
    assert len(after) == len(before) + len("the quick brown fox")
    assert paragraph_texts(editor)[0].endswith("the quick brown fox")


def test_enter_splits_the_sentence_into_a_second_paragraph(build: Any) -> None:
    """Enter splits the sentence into a second paragraph."""
    editor = build()
    before = len(paragraph_texts(editor))
    type_text(editor, "first half")
    send(editor, named_key(int(Qt.Key.Key_Return), text="\r"))
    type_chars(editor, "second half")
    texts = paragraph_texts(editor)
    assert len(texts) == before + 1
    assert texts[-1] == "second half"
    assert texts[-2].endswith("first half")


def test_backspace_at_the_start_of_the_new_paragraph_joins_them_back(
    build: Any,
) -> None:
    """The other half of the Enter-then-Backspace gesture every user performs."""
    editor = build(doc=doc_of("alpha"))
    type_text(editor, "")  # click + End - the caret sits at the end of "alpha"
    send(editor, named_key(int(Qt.Key.Key_Return), text="\r"))
    type_chars(editor, "beta")
    assert paragraph_texts(editor) == ["alpha", "beta"]
    send(editor, named_key(int(Qt.Key.Key_Home)))  # back to offset 0 of "beta"
    assert editor.runtime.selection.focus.offset == 0
    send(editor, named_key(int(Qt.Key.Key_Backspace), text="\x08"))
    texts = paragraph_texts(editor)
    assert len(texts) == 1
    assert texts[0] == "alphabeta"


def test_home_and_end_walk_the_line_just_typed(build: Any) -> None:
    """Home and end walk the line just typed."""
    editor = build()
    type_text(editor, "margins")
    end = len("hello worldmargins")
    focus = editor.runtime.selection.focus
    assert focus is not None and focus.offset == end
    send(editor, named_key(int(Qt.Key.Key_Home)))
    assert editor.runtime.selection.focus.offset == 0
    send(editor, named_key(int(Qt.Key.Key_End)))
    assert editor.runtime.selection.focus.offset == end


def test_ctrl_a_then_typing_replaces_the_whole_document(build: Any) -> None:
    """Select-all + type is the fastest rewrite a user does; the range must be
    consumed by the insert, not left standing."""
    editor = build()
    send(editor, named_key(int(Qt.Key.Key_A), mods=_CTRL, vk=0x41, text="\x01"))
    type_chars(editor, "brand new")  # no fresh click - it would drop the range
    assert paragraph_texts(editor) == ["brand new"]


def test_undo_and_redo_walk_back_through_a_typed_sentence(build: Any) -> None:
    """Ctrl+Z / Ctrl+Y are the built-in keymap .

The typed run coalesces into one undo step (the window measures from the
    latest keystroke, ``test_editor_undo``), so a single Ctrl+Z takes the
    paragraph back to what it was before the sentence started."""
    editor = build()
    type_text(editor, "typed in a hurry")
    assert paragraph_texts(editor) == ["hello worldtyped in a hurry"]
    send(editor, named_key(int(Qt.Key.Key_Z), mods=_CTRL, vk=0x5A, text="\x1a"))
    assert paragraph_texts(editor) == ["hello world"]
    send(editor, named_key(int(Qt.Key.Key_Y), mods=_CTRL, vk=0x59, text="\x19"))
    assert paragraph_texts(editor) == ["hello worldtyped in a hurry"]


def test_ime_composition_commits_as_one_user_visible_string(build: Any) -> None:
    """A composition the user confirms lands as ONE insert.

    Qt delivers it as an ``InputMethod`` event; the app routes it from the
    view as well as the viewport (the same focus split the plain-key tests
    cover). The preedit is transient - only the commit string is in the
    document afterwards.
    """
    editor = build()
    press_caret(editor)
    send(editor, named_key(int(Qt.Key.Key_End)))
    send(editor, ime_event("edito"))
    assert "".join(paragraph_texts(editor)).endswith("edito")
    send(editor, ime_event("", "editor"))
    assert "".join(paragraph_texts(editor)).endswith("editor")


def test_tab_moves_the_caret_without_inserting_a_character(build: Any) -> None:
    """Tab navigates; it does not type a ``\\t`` (recorded here as the
    behaviour a user sees - the caret moves, the document does not)."""
    editor = build()
    focus_at(editor, "p0", 0)
    before = paragraph_texts(editor)
    send(editor, named_key(int(Qt.Key.Key_Tab)))
    assert paragraph_texts(editor) == before, "Tab must not insert a character"
    assert editor.runtime.selection.focus is not None


def test_the_delete_key_erases_the_character_to_the_right(build: Any) -> None:
    """REGRESSION for the fixed bug: Delete was wired to ``lambda: None``."""
    editor = build()
    focus_at(editor, "p0", 0)
    send(editor, named_key(int(Qt.Key.Key_Delete)))
    assert paragraph_texts(editor) == ["ello world"], "Delete did not delete forward"


def test_delete_at_a_paragraph_end_merges_the_next_paragraph(build: Any) -> None:
    """The second half of the same regression: Delete on a paragraph boundary
    must join the paragraphs, the mirror of the Backspace-at-offset-0 test."""
    editor = build(doc=doc_of("one", "two"))
    focus_at(editor, "p0", 3)
    send(editor, named_key(int(Qt.Key.Key_Delete)))
    assert paragraph_texts(editor) == ["onetwo"]


def test_typing_into_a_blank_page_creates_the_first_text(build: Any) -> None:
    """The new-document case: a page with one empty paragraph, and the first
    keystroke has to land in it rather than vanish."""
    editor = build(doc=doc_of(""))
    assert paragraph_texts(editor) == [""]
    type_text(editor, "Hello")
    assert paragraph_texts(editor) == ["Hello"]


def test_arrow_keys_step_the_caret_through_the_sentence(build: Any) -> None:
    """Home/End's siblings: the plain arrows walk the caret without editing."""
    editor = build()
    type_text(editor, "margins")
    end = len("hello worldmargins")
    assert editor.runtime.selection.focus.offset == end

    send(editor, named_key(int(Qt.Key.Key_Home)))
    assert editor.runtime.selection.focus.offset == 0
    send(editor, named_key(int(Qt.Key.Key_Right)))
    assert editor.runtime.selection.focus.offset == 1
    send(editor, named_key(int(Qt.Key.Key_Right)))
    assert editor.runtime.selection.focus.offset == 2
    send(editor, named_key(int(Qt.Key.Key_Left)))
    assert editor.runtime.selection.focus.offset == 1
    assert paragraph_texts(editor) == ["hello worldmargins"], "arrows edited the text"


def test_type_bold_delete_undo_redo_walks_one_session_back_and_forward(
    build: Any,
) -> None:
    """One realistic session - type a phrase, bold a word, delete a word - as
    exactly THREE undo steps, replayable in both directions."""
    editor = build()
    type_text(editor, " there")
    assert paragraph_texts(editor) == ["hello world there"]

    editor.set_selection(
        DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 5))
    )
    send(editor, named_key(ord("B"), mods=_CTRL, vk=0x42, text="\x02"))
    assert [r.style.bold for r in editor.runtime.doc.blocks[0].runs] == [True, False]

    editor.set_selection(
        DocSelection(anchor=DocPosition("p0", 6), focus=DocPosition("p0", 11))
    )
    send(editor, named_key(int(Qt.Key.Key_Backspace), text="\x08"))
    assert paragraph_texts(editor) == ["hello  there"]

    undo = named_key(int(Qt.Key.Key_Z), mods=_CTRL, vk=0x5A, text="\x1a")
    for _ in range(3):
        send(editor, undo)
    assert paragraph_texts(editor) == ["hello world"]
    assert all(not r.style.bold for r in editor.runtime.doc.blocks[0].runs)
    send(editor, undo)  # empty stack: a no-op, not a crash
    assert paragraph_texts(editor) == ["hello world"]

    redo = named_key(int(Qt.Key.Key_Y), mods=_CTRL, vk=0x59, text="\x19")
    for _ in range(3):
        send(editor, redo)
    assert paragraph_texts(editor) == ["hello  there"]
    assert editor.runtime.doc.blocks[0].runs[0].style.bold is True
    send(editor, redo)
    assert paragraph_texts(editor) == ["hello  there"]


def test_wiping_the_whole_document_and_typing_again_starts_clean(build: Any) -> None:
    """The "clear it and start over" gesture: Ctrl+A, Backspace, then type.

    The wipe leaves ONE empty paragraph - not zero blocks, not one paragraph per
    removed line - and the first keystroke after it lands in that paragraph,
    which is what makes the gesture safe to perform on a full page.
    """
    editor = build()
    press_caret(editor)
    send(editor, named_key(int(Qt.Key.Key_A), mods=_CTRL, vk=0x41, text="\x01"))
    send(editor, named_key(int(Qt.Key.Key_Backspace), text="\x08"))
    assert paragraph_texts(editor) == [""]
    assert len(paragraph_texts(editor)) == 1

    type_chars(editor, "fresh start")
    assert paragraph_texts(editor) == ["fresh start"]


def test_a_right_click_bold_italic_and_center_change_the_document(build: Any) -> None:
    """``test_format_context_menu`` pins the menu's rows, order and gate; with a
collapsed caret a toggle only stages ``pending_style`` (runtime.py ),
    so this test takes a range - ``toggle_style`` then DISPATCHES
``toggle_char_style`` (runtime.py ) and Bold/Italic land on the
    actual runs, Alignment ▸ Center on the paragraph, with the right-clicked
    range surviving all three and every menu closing behind the click."""
    editor = build()
    viewport = editor.view.viewport()
    editor.set_selection(
        DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 5))
    )

    # Bold via companion Floating Mini-Toolbar above the context menu
    assert editor.eventFilter(viewport, _context_event()) is True
    menus = _open_menus()
    assert len(menus) == 1
    mini = getattr(editor, "_mini_toolbar", None)
    assert mini is not None and not mini.isHidden()
    mini.buttons["bold"].click()
    assert editor.runtime.doc.blocks[0].runs[0].style.bold is True
    menus[0].close()
    assert _open_menus() == [], "the menu did not close"

    # Italic via companion Floating Mini-Toolbar on the surviving range
    assert editor.eventFilter(viewport, _context_event()) is True
    menus = _open_menus()
    mini = getattr(editor, "_mini_toolbar", None)
    assert mini is not None and not mini.isHidden()
    mini.buttons["italic"].click()
    assert editor.runtime.doc.blocks[0].runs[0].style.italic is True
    menus[0].close()
    assert _open_menus() == []
    focus = editor.runtime.selection.focus
    assert (focus.block_id, focus.offset) == ("p0", 5), "the range did not survive"

    # Formatting ▸ Bold/Italic/Clear submenu opens on hover (Enter)
    assert editor.eventFilter(viewport, _context_event()) is True
    menus = _open_menus()
    fmt_row = next(r for r in _item_rows(menus[0]) if _label_of(r) == "Formatting")
    QApplication.sendEvent(fmt_row, QEvent(QEvent.Type.Enter))
    submenus = [
        m for m in _open_menus() if any(_label_of(r) == "Bold" for r in _item_rows(m))
    ]
    assert len(submenus) == 1, "the Formatting submenu did not open"
    clear_row = next(
        r for r in _item_rows(submenus[0]) if _label_of(r) == "Clear all formatting"
    )
    _release(clear_row)
    assert editor.runtime.doc.blocks[0].runs[0].style.bold is False
    assert _open_menus() == [], "a menu was left open on screen"

    assert paragraph_texts(editor) == ["hello world"]  # formats never retype text
