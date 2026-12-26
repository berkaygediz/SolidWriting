# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tab and Shift+Tab descend multilevel lists.

These tests drive the real key route (``send(editor, named_key(Key_Tab))``
-> ``solidwriting.input.selection_controller`` -> ``on_tab``), so a future
stub of the dep fails here."""

from __future__ import annotations

from typing import Any

from e2e_helpers import (
    CHAR,
    PARA,
    SECTION,
    doc_of,
    named_key,
    paragraph_texts,
    place_caret,
    press_caret,
    send,
)
from e2e_helpers import (
    build as build,  # the shared mount fixture (re-export)
)
from PySide6.QtCore import Qt

from solidwriting.model.document import (
    Document,
    Paragraph,
    Run,
    TableBlock,
    TableCell,
    TableRow,
)

_TAB = int(Qt.Key.Key_Tab)
_BACKTAB = int(Qt.Key.Key_Backtab)
_SHIFT = Qt.KeyboardModifier.ShiftModifier


# --- helpers ----------------------------------------------------------------


def _list_ref(editor: Any, index: int = 0) -> tuple[str, int] | None:
    """``(list_id, level)`` of block ``index``, or None for a plain paragraph."""
    ref = editor.runtime.doc.blocks[index].style.list
    return None if ref is None else (ref.list_id, ref.level)


def _selection(editor: Any) -> tuple[tuple[str, int], tuple[str, int]]:
    """``(anchor, focus)`` of the live selection as ``(block_id, offset)``."""
    selection = editor.runtime.selection
    assert selection is not None, "no selection"
    anchor, focus = selection.anchor, selection.focus
    assert anchor is not None and focus is not None, "half-collapsed selection"
    return (anchor.block_id, anchor.offset), (focus.block_id, focus.offset)


def _tab(editor: Any, *, backward: bool = False) -> None:
    """One real Tab (or Shift+Tab) key press through the editor's event route."""
    if backward:
        send(editor, named_key(_BACKTAB, mods=_SHIFT))
    else:
        send(editor, named_key(_TAB))


def _cell_para(block_id: str, text: str) -> Paragraph:
    return Paragraph(id=block_id, revision=0, runs=(Run(text=text, style=CHAR),), style=PARA)


def _table_document() -> Document:
    """A 2×2 table under a plain intro paragraph (every cell caret-able)."""
    table = TableBlock(
        id="t0",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(id="c00", blocks=(_cell_para("cp00", "aa"),)),
                    TableCell(id="c01", blocks=(_cell_para("cp01", "bb"),)),
                )
            ),
            TableRow(
                cells=(
                    TableCell(id="c10", blocks=(_cell_para("cp10", "cc"),)),
                    TableCell(id="c11", blocks=(_cell_para("cp11", "dd"),)),
                )
            ),
        ),
    )
    return Document(
        section=SECTION,
        blocks=(_cell_para("p0", "intro"), table),
    )


# --- tests ------------------------------------------------------------------


def test_tab_at_the_start_of_a_list_paragraph_walks_the_levels_down_and_back(
    build: Any,
) -> None:
    """Tab / Shift+Tab at a list paragraph's offset 0 changes its level."""
    editor = build(doc=doc_of("alpha beta", "gamma delta"))
    press_caret(editor)
    editor.ribbon.button("home").click()
    editor._ribbon_ctl.items_by_id["home.paragraph.multilevel-list"].run()
    assert _list_ref(editor) == ("multilevel", 0), "the button applied no list"

    place_caret(editor, "p0", 0)
    _tab(editor)
    assert _list_ref(editor) == ("multilevel", 1), "Tab did not descend the level"
    _tab(editor)
    assert _list_ref(editor) == ("multilevel", 2), "the second Tab did not reach level 2"
    _tab(editor, backward=True)
    assert _list_ref(editor) == ("multilevel", 1), "Shift+Tab did not climb back"

    place_caret(editor, "p0", 3)  # same paragraph, NOT at the list start
    _tab(editor)
    assert _list_ref(editor) == ("multilevel", 1), "Tab at offset 3 changed the level"

    place_caret(editor, "p1", 0)  # a plain paragraph: nothing to demote
    _tab(editor)
    assert _list_ref(editor, 1) is None, "Tab tagged a paragraph that has no list"
    assert paragraph_texts(editor) == ["alpha beta", "gamma delta"], "Tab typed a character"
    editor.destroy()
    editor.window.hide()


def test_the_multilevel_list_button_applies_the_nested_list_definition(
    build: Any,
) -> None:
    """The multilevel list button applies the nested list definition."""
    editor = build()
    press_caret(editor)
    place_caret(editor, "p0", 0)
    editor.ribbon.button("home").click()
    editor._ribbon_ctl.items_by_id["home.paragraph.multilevel-list"].run()

    ref = _list_ref(editor)
    assert ref is not None and ref[0] == "multilevel", ref
    definition = (editor.runtime.doc.lists or {}).get("multilevel")
    assert definition is not None, "no list definition was materialized"
    assert len(definition.levels) == 9, f"{len(definition.levels)} levels"
    assert [lvl.text for lvl in definition.levels[:3]] == ["%1.", "%1.%2.", "%1.%2.%3."]
    assert [lvl.format for lvl in definition.levels[:3]] == ["decimal"] * 3
    editor.destroy()
    editor.window.hide()


def test_tab_walks_forward_through_the_table_cells_selecting_each_target(
    build: Any,
) -> None:
    """Tab walks forward through the table cells selecting each target."""
    editor = build(doc=_table_document())
    press_caret(editor)

    place_caret(editor, "cp00", 1)
    _tab(editor)
    assert _selection(editor) == (("cp01", 0), ("cp01", 2)), "Tab did not select cell 0,1"

    _tab(editor)
    assert _selection(editor) == (("cp10", 0), ("cp10", 2)), "Tab did not walk to row 2"

    _tab(editor, backward=True)
    assert _selection(editor) == (("cp01", 0), ("cp01", 2)), "Shift+Tab did not walk back"
    editor.destroy()
    editor.window.hide()


def test_shift_tab_in_the_first_cell_stays_put_and_tab_in_the_last_adds_a_row(
    build: Any,
) -> None:
    """The two edges of the same walk: Shift+Tab in the very first cell stays
    put (OOXML), and Tab in the very last cell appends a row below and lands in
    the cell it just created.
    """
    editor = build(doc=_table_document())
    press_caret(editor)
    table = editor.runtime.doc.blocks[1]
    assert isinstance(table, TableBlock)

    place_caret(editor, "cp00", 1)
    before = _selection(editor)
    _tab(editor, backward=True)
    assert _selection(editor) == before, "Shift+Tab left the first cell"

    place_caret(editor, "cp11", 1)
    rows_before = len(table.rows)
    _tab(editor)
    table_after = editor.runtime.doc.blocks[1]
    assert isinstance(table_after, TableBlock)
    assert len(table_after.rows) == rows_before + 1, "Tab in the last cell added no row"
    # OOXML keeps the caret in the COLUMN it came from, in the row it just made.
    new_row = table_after.rows[-1]
    caret_block = new_row.cells[1].blocks[0].id
    assert _selection(editor) == ((caret_block, 0), (caret_block, 0)), (
        "the caret did not move into the appended row's own column"
    )
    editor.destroy()
    editor.window.hide()
