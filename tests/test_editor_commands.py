# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for editor commands."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from unified_libs.unicode_text.utf16 import u16_len

from solidwriting.editor.commands import (
    DEFAULT_BULLET_LIST_ID,
    DEFAULT_NUMBER_LIST_ID,
    PLACEHOLDER_TEXT,
    add_bookmark_cmd,
    anchor_image_at,
    apply_named_style,
    delete_backward,
    delete_forward,
    insert_column_break,
    insert_content_control,
    insert_endnote_cmd,
    insert_field_cmd,
    insert_footnote_cmd,
    insert_image,
    insert_page_break,
    insert_section_break,
    insert_table_row_cmd,
    insert_text,
    insert_toc_cmd,
    pin_page_break_before_cmd,
    replace_field_result_cmd,
    restart_list_numbering,
    set_cell_v_align_cmd,
    set_cells_shading_cmd,
    set_char_style,
    split_paragraph,
    toggle_list,
    upsert_table_style,
)
from solidwriting.editor.state import CellCoord, CellSelection, Command, EditorState, Transaction
from solidwriting.model.document import (
    Block,
    BookmarkRange,
    CharStyle,
    Document,
    FieldDef,
    FieldSpecPage,
    ImageBlock,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
    SectionBreak,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import SplitParagraphOp, apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.table_styles import TableStyle
from solidwriting.model.text import block_by_id, text_of_runs

# ---------------------------------------------------------------------------
# Fixtures (same shape as 's CHAR / PARA builders).


def para(id: str, text: str, **extra: Any) -> Paragraph:
    """A paragraph with one run when non-empty (``runs: text ? [{…}] : []``)."""
    runs = (Run(text=text, style=CHAR),) if text else ()
    return Paragraph(id=id, revision=0, runs=runs, style=replace(PARA, **extra))


CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def doc_of(*blocks: Block) -> Document:
    """A body document with the standard 816x1056 section."""
    section = SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )
    return Document(section=section, blocks=tuple(blocks))


def table2(table_id: str, rows: Sequence[Sequence[str]]) -> TableBlock:
    """A table of cell texts: cell id ``{id}-r{r}c{c}``, paragraph ``…-p``."""
    out: list[TableRow] = []
    for r, texts in enumerate(rows):
        cells = tuple(
            TableCell(
                id=f"{table_id}-r{r}c{c}",
                blocks=(para(f"{table_id}-r{r}c{c}-p", t),),
            )
            for c, t in enumerate(texts)
        )
        out.append(TableRow(cells=cells))
    return TableBlock(id=table_id, revision=0, rows=tuple(out))


def caret(block_id: str, offset: int = 0) -> DocSelection:
    """A collapsed selection (anchor = focus)."""
    pos = DocPosition(block_id=block_id, offset=offset)
    return DocSelection(anchor=pos, focus=pos)


def sel_range(block_id: str, start: int, end: int) -> DocSelection:
    """An ordered same-paragraph range selection."""
    return DocSelection(
        anchor=DocPosition(block_id=block_id, offset=start),
        focus=DocPosition(block_id=block_id, offset=end),
    )


def dispatch(state: EditorState, command: Command) -> tuple[Transaction, Document]:
    """Run ``command`` and round-trip its transaction through ``apply_op``.

    Asserts the command produced a non-empty op list, applies every op in order,
    then checks ``selection_after`` against the RESULTING document: each
    endpoint must resolve to a paragraph whose UTF-16 length contains the
    offset (``block_by_id`` covers body, cells, bands and note bodies).
    """
    txn = command(state)
    assert txn is not None, "expected a transaction"
    assert len(txn.ops) > 0, "expected at least one op"
    doc = state.doc
    for op in txn.ops:
        doc = apply_op(doc, op).doc
    sel = txn.selection_after
    assert sel is not None, "expected selectionAfter"
    for pos in (sel.anchor, sel.focus):
        block = block_by_id(doc, pos.block_id)
        assert block is not None, f"selectionAfter points at missing block {pos.block_id!r}"
        # UTF-16: the offset is a code-unit index into the paragraph's run text.
        assert 0 <= pos.offset <= u16_len(text_of_runs(block.runs))
    return txn, doc


# --- Bookmarks --------------------------------------------------------------


def test_add_bookmark_cmd_records_the_selection_range() -> None:
    state = EditorState(doc=doc_of(para("p1", "hello world")), selection=sel_range("p1", 0, 5))
    txn, after = dispatch(state, add_bookmark_cmd("sec1"))
    assert [type(o).__name__ for o in txn.ops] == ["SetBookmarkOp"]
    assert txn.origin == "command"
    assert txn.selection_after == state.selection
    assert after.bookmarks == {
        "sec1": BookmarkRange(
            start=DocPosition(block_id="p1", offset=0),
            end=DocPosition(block_id="p1", offset=5),
        )
    }


# --- Text editing -----------------------------------------------------------


def test_insert_text_appends_at_the_caret_and_returns_a_typing_transaction() -> None:
    state = EditorState(doc=doc_of(para("p1", "hello ")), selection=caret("p1", 6))
    txn, after = dispatch(state, insert_text("world"))
    assert [type(o).__name__ for o in txn.ops] == ["InsertTextOp"]
    assert txn.origin == "typing"
    assert text_of_runs(after.blocks[0].runs) == "hello world"
    assert txn.selection_after == caret("p1", 11)


def test_insert_text_caret_advances_by_utf16_code_units() -> None:
    state = EditorState(doc=doc_of(para("p1", "hi")), selection=caret("p1", 2))
    txn, after = dispatch(state, insert_text("\U0001f600"))
    # UTF-16: an astral emoji is 2 code units, so the caret lands at 2 + 2.
    assert txn.selection_after == caret("p1", 4)
    assert text_of_runs(after.blocks[0].runs) == "hi\U0001f600"


# --- Lists ------------------------------------------------------------------


def test_toggle_list_materializes_the_definition_and_tags_the_paragraph() -> None:
    state = EditorState(doc=doc_of(para("p1", "item one")), selection=caret("p1"))
    txn, after = dispatch(state, toggle_list("bullet"))
    assert [type(o).__name__ for o in txn.ops] == ["SetListDefinitionOp", "SetParaStyleOp"]
    assert txn.selection_after == state.selection
    assert after.blocks[0].style.list == ParaListRef(list_id=DEFAULT_BULLET_LIST_ID, level=0)
    assert after.blocks[0].style.indent_first_line_px == 0
    assert after.lists is not None and DEFAULT_BULLET_LIST_ID in after.lists


def test_restart_list_numbering_clones_the_definition_and_repoints_the_caret() -> None:
    # After a first run (3 -> 4), restarting must clone the list definition
    # under a fresh list_id and repoint the caret's paragraph at it, so the
    # engine's per-list_id counter stack restarts at each level's own start
    #.
    state = EditorState(doc=doc_of(para("p1", "item one")), selection=caret("p1"))
    _, after_toggle = dispatch(state, toggle_list("number"))
    state = EditorState(doc=after_toggle, selection=caret("p1"))
    txn, after = dispatch(state, restart_list_numbering())
    assert [type(o).__name__ for o in txn.ops] == ["SetListDefinitionOp", "SetParaStyleOp"]
    clone_op, repoint_op = txn.ops
    old_id = DEFAULT_NUMBER_LIST_ID
    assert clone_op.list_id != old_id
    assert after.lists is not None and clone_op.list_id in after.lists
    # The clone keeps the original's own level definitions (level formats,
    # text, starts) verbatim - restart keeps its level_overrides.
    assert after.lists[clone_op.list_id].levels == after.lists[old_id].levels
    assert repoint_op.block_id == "p1"
    assert after.blocks[0].style.list == ParaListRef(list_id=clone_op.list_id, level=0)


def test_restart_list_numbering_is_a_noop_outside_a_list() -> None:
    state = EditorState(doc=doc_of(para("p1", "plain")), selection=caret("p1"))
    assert restart_list_numbering()(state) is None


# --- Sections ---------------------------------------------------------------


def test_insert_section_break_splits_and_stamps_the_first_half() -> None:
    state = EditorState(
        doc=doc_of(para("p1", "hello world"), para("p2", "second")),
        selection=caret("p1", 5),
    )
    txn, after = dispatch(state, insert_section_break())
    assert [type(o).__name__ for o in txn.ops] == ["SplitParagraphOp", "SetParaStyleOp"]
    head, tail, last = after.blocks
    assert head.id == "p1"
    assert isinstance(head.style.section_break, SectionBreak)
    assert head.style.section_break.type == "nextPage"
    # The break snapshots the current section geometry (page setup below).
    assert head.style.section_break.props.page_width_px == 816
    assert tail.style.section_break is None  # the tail must not clone the break
    assert last.id == "p2"
    assert txn.selection_after == caret(tail.id, 0)


# --- Table of contents ------------------------------------------------------


def test_insert_toc_cmd_builds_title_and_entry_from_a_heading() -> None:
    state = EditorState(
        doc=doc_of(
            para("h1", "Chapter One", named_style="Heading1"),
            para("p2", "body text"),
        ),
        selection=caret("p2"),
    )
    txn, after = dispatch(state, insert_toc_cmd())
    assert [type(o).__name__ for o in txn.ops] == ["InsertBlockOp", "InsertBlockOp"]
    title, entry = txn.ops[0].block, txn.ops[1].block
    assert title.style.named_style == "tocTitle"
    assert entry.style.toc_entry is not None
    # Insert lands at the caret's paragraph index: heading, title, entry, body.
    assert [b.id for b in after.blocks] == ["h1", title.id, entry.id, "p2"]
    assert txn.selection_after == caret(title.id, 0)


# --- Generic custom fields --------------------------------------------------


def test_replace_field_result_cmd_swaps_the_result_region_only() -> None:
    field_def = FieldDef(kind="custom", id="fld1", instruction=' MYCHART "sales" ', name="MYCHART")
    state = EditorState(
        doc=Document(
            section=doc_of().section,
            blocks=(replace(para("b1", "old result"), field_id="fld1"), para("b2", "plain")),
            fields={"fld1": field_def},
        ),
        selection=caret("b2"),
    )
    txn, after = dispatch(state, replace_field_result_cmd("fld1", (para("x", "new result"),)))
    assert [type(o).__name__ for o in txn.ops] == ["RemoveBlockOp", "InsertBlockOp"]
    fresh, kept = after.blocks
    assert fresh.id != "b1"  # fresh ids so the region never collides
    assert fresh.field_id == "fld1"
    assert text_of_runs(fresh.runs) == "new result"
    assert kept.id == "b2" and text_of_runs(kept.runs) == "plain"
    # The Document.fields entry is untouched, so the instruction round-trips.
    assert after.fields is not None and after.fields["fld1"] == field_def
    assert txn.selection_after == caret(fresh.id, 0)


# --- Content controls -------------------------------------------------------


def test_insert_content_control_inserts_the_gray_placeholder() -> None:
    state = EditorState(doc=doc_of(para("p1", "abc")), selection=caret("p1"))
    txn, after = dispatch(state, insert_content_control("richText"))
    assert [type(o).__name__ for o in txn.ops] == ["SetSdtPropsOp", "InsertTextOp"]
    sdt_id = txn.ops[0].id
    assert after.sdts is not None
    assert after.sdts[sdt_id].type == "richText"
    assert after.sdts[sdt_id].placeholder is True
    placeholder = PLACEHOLDER_TEXT["richText"]
    assert text_of_runs(after.blocks[0].runs) == placeholder + "abc"
    # The inserted placeholder span is selected, ready to be replaced by typing.
    assert txn.selection_after == sel_range("p1", 0, u16_len(placeholder))


# --- Inline fields ----------------------------------------------------------


def test_insert_field_cmd_registers_the_def_and_inserts_result_runs() -> None:
    state = EditorState(doc=doc_of(para("p1", "x")), selection=caret("p1"))
    txn, after = dispatch(state, insert_field_cmd(FieldSpecPage()))
    assert [type(o).__name__ for o in txn.ops] == ["SetFieldOp", "InsertRunsOp"]
    field_id = txn.ops[0].id
    assert after.fields is not None
    definition = after.fields[field_id]
    assert definition.kind == "builtin"
    assert "PAGE" in definition.instruction
    assert definition.spec == FieldSpecPage()
    # UTF-16: the caret lands after the inserted runs' UTF-16 length.
    runs_len = u16_len(text_of_runs(txn.ops[1].runs))
    assert txn.selection_after == caret("p1", runs_len)


# --- Footnotes --------------------------------------------------------------


def test_insert_footnote_cmd_inserts_the_ref_and_drops_caret_in_the_note() -> None:
    state = EditorState(doc=doc_of(para("p1", "hello world")), selection=caret("p1", 5))
    txn, after = dispatch(state, insert_footnote_cmd())
    assert [type(o).__name__ for o in txn.ops] == ["InsertTextOp", "SetFootnoteOp"]
    assert txn.ops[0].text == "1"
    assert text_of_runs(after.blocks[0].runs) == "hello1 world"
    note_id = txn.ops[1].note_id
    assert after.footnotes is not None and note_id in after.footnotes
    note_para = after.footnotes[note_id][0]
    # OOXML drops the caret into the new note for immediate typing.
    assert txn.selection_after == caret(note_para.id, 0)


def test_backspace_merges_the_second_note_paragraph_into_the_first() -> None:
    """A line added inside a note must be backspaced away (user report)."""
    note_doc = replace(
        doc_of(para("p1", "hello world")),
        footnotes={"fn_1": (para("n0", "AB"), para("n1", ""))},
    )
    state = EditorState(doc=note_doc, selection=caret("n1", 0))
    txn, after = dispatch(state, delete_backward())
    assert [type(o).__name__ for o in txn.ops] == ["MergeParagraphsOp"]
    assert txn.ops[0].first_block_id == "n0"
    merged = (after.footnotes or {})["fn_1"]
    assert len(merged) == 1
    assert text_of_runs(merged[0].runs) == "AB"
    assert txn.selection_after == caret("n0", 2)


def test_backspace_stops_at_the_first_paragraph_of_the_note() -> None:
    """The note boundary behaves like the cell/shape boundary: no merge."""
    note_doc = replace(
        doc_of(para("p1", "hello world")),
        footnotes={"fn_1": (para("n0", ""),)},
    )
    state = EditorState(doc=note_doc, selection=caret("n0", 0))
    assert delete_backward()(state) is None


def test_backspace_over_a_marker_deletes_the_note_and_renumbers() -> None:
    """OOXML: deleting the MARK deletes the note - registry and numbering too.

    Before this routing the plain DeleteRangeOp left the note body orphaned
    (measured: registry kept the id), so the footnote never really went away.
    """
    host = Paragraph(
        id="p1",
        revision=0,
        runs=(
            Run(text="hello ", style=CHAR),
            Run(text="1", style=replace(CHAR, vertical_align="super", footnote_ref="fn_a")),
            Run(text=" world", style=CHAR),
            Run(text="2", style=replace(CHAR, vertical_align="super", footnote_ref="fn_b")),
        ),
        style=PARA,
    )
    note_doc = replace(
        doc_of(host),
        footnotes={"fn_a": (para("na", "A"),), "fn_b": (para("nb", "B"),)},
    )
    state = EditorState(doc=note_doc, selection=caret("p1", 7))
    txn, after = dispatch(state, delete_backward())
    names = [type(o).__name__ for o in txn.ops]
    assert names == ["SetRunsOp", "SetFootnoteOp"], names
    # fn_a is gone; fn_b's marker renumbered 2 -> 1.
    assert (after.footnotes or {}).keys() == {"fn_b"}
    marker_b = block_by_id(after, "p1")
    assert marker_b is not None and marker_b.kind == "paragraph"
    assert [r.text for r in marker_b.runs][-1] == "1"
    assert text_of_runs(marker_b.runs) == "hello  world1"
    assert txn.selection_after == caret("p1", 6)


def test_delete_forward_over_a_marker_deletes_the_note_too() -> None:
    host = Paragraph(
        id="p1",
        revision=0,
        runs=(
            Run(text="go ", style=CHAR),
            Run(text="1", style=replace(CHAR, vertical_align="super", footnote_ref="fn_a")),
            Run(text=" on", style=CHAR),
        ),
        style=PARA,
    )
    note_doc = replace(doc_of(host), footnotes={"fn_a": (para("na", "A"),)})
    state = EditorState(doc=note_doc, selection=caret("p1", 3))
    txn, after = dispatch(state, delete_forward())
    assert [type(o).__name__ for o in txn.ops] == ["SetRunsOp", "SetFootnoteOp"]
    assert after.footnotes == {}
    block = block_by_id(after, "p1")
    assert block is not None and block.kind == "paragraph"
    assert text_of_runs(block.runs) == "go  on"
    assert txn.selection_after == caret("p1", 3)


def test_selection_delete_over_a_marker_removes_the_note_and_renumbers() -> None:
    """OOXML: a drag that swallows the MARK deletes the note too; a collapsed
    range passed to ``with_selection_deleted`` must not orphan either end."""
    host = Paragraph(
        id="p1",
        revision=0,
        runs=(
            Run(text="hello ", style=CHAR),
            Run(text="1", style=replace(CHAR, vertical_align="super", footnote_ref="fn_a")),
            Run(text=" world", style=CHAR),
            Run(text="2", style=replace(CHAR, vertical_align="super", footnote_ref="fn_b")),
        ),
        style=PARA,
    )
    note_doc = replace(
        doc_of(host),
        footnotes={"fn_a": (para("na", "A"),), "fn_b": (para("nb", "B"),)},
    )
    state = EditorState(doc=note_doc, selection=sel_range("p1", 0, 7))
    txn, after = dispatch(state, delete_backward())
    names = [type(o).__name__ for o in txn.ops]
    assert "SetFootnoteOp" in names, names
    # fn_a's registry entry is gone; fn_b's marker renumbered 2 -> 1.
    assert (after.footnotes or {}).keys() == {"fn_b"}
    block = block_by_id(after, "p1")
    assert block is not None and block.kind == "paragraph"
    assert text_of_runs(block.runs) == " world1"
    assert txn.selection_after == caret("p1", 0)


def test_selection_delete_over_every_marker_clears_the_registry() -> None:
    """A range swallowing BOTH markers drops both notes and renumbers nothing
    left over - the registry is empty, no orphan survives."""
    host = Paragraph(
        id="p1",
        revision=0,
        runs=(
            Run(text="hello ", style=CHAR),
            Run(text="1", style=replace(CHAR, vertical_align="super", footnote_ref="fn_a")),
            Run(text=" world", style=CHAR),
            Run(text="2", style=replace(CHAR, vertical_align="super", footnote_ref="fn_b")),
        ),
        style=PARA,
    )
    note_doc = replace(
        doc_of(host),
        footnotes={"fn_a": (para("na", "A"),), "fn_b": (para("nb", "B"),)},
    )
    state = EditorState(doc=note_doc, selection=sel_range("p1", 0, 14))
    txn, after = dispatch(state, delete_backward())
    assert "SetFootnoteOp" in [type(o).__name__ for o in txn.ops]
    assert after.footnotes == {}
    block = block_by_id(after, "p1")
    assert block is not None and block.kind == "paragraph"
    assert text_of_runs(block.runs) == ""
    assert txn.selection_after == caret("p1", 0)


# --- Endnotes ---------------------------------------------------------------


def test_insert_endnote_cmd_mirrors_the_footnote_machinery() -> None:
    state = EditorState(doc=doc_of(para("p1", "hello world")), selection=caret("p1", 5))
    txn, after = dispatch(state, insert_endnote_cmd())
    assert [type(o).__name__ for o in txn.ops] == ["InsertTextOp", "SetEndnoteOp"]
    assert text_of_runs(after.blocks[0].runs) == "hello1 world"
    note_id = txn.ops[1].note_id
    assert after.endnotes is not None and note_id in after.endnotes
    note_para = after.endnotes[note_id][0]
    assert txn.selection_after == caret(note_para.id, 0)





def test_insert_page_break_splits_and_flags_the_new_paragraph() -> None:
    state = EditorState(doc=doc_of(para("p1", "hello world")), selection=caret("p1", 5))
    txn, after = dispatch(state, insert_page_break())
    assert [type(o).__name__ for o in txn.ops] == ["SplitParagraphOp", "SetParaStyleOp"]
    assert txn.ops[0].new_block_id == txn.selection_after.focus.block_id
    head, tail = after.blocks
    assert head.style.page_break_before is None
    assert tail.style.page_break_before is True
    assert txn.selection_after == caret(tail.id, 0)


def test_insert_column_break_splits_and_flags_the_new_paragraph() -> None:
    state = EditorState(doc=doc_of(para("p1", "hello world")), selection=caret("p1", 5))
    txn, after = dispatch(state, insert_column_break())
    assert [type(o).__name__ for o in txn.ops] == ["SplitParagraphOp", "SetParaStyleOp"]
    assert txn.ops[0].new_block_id == txn.selection_after.focus.block_id
    head, tail = after.blocks
    assert head.style.column_break_before is None
    assert tail.style.column_break_before is True
    assert txn.selection_after == caret(tail.id, 0)


# --- Table structure --------------------------------------------------------


def test_insert_table_row_cmd_inserts_below_the_caret_cell_and_moves_there() -> None:
    state = EditorState(
        doc=doc_of(para("lead", "lead"), table2("t1", [["a", "b"], ["c", "d"]])),
        selection=caret("t1-r0c0-p"),
    )
    txn, after = dispatch(state, insert_table_row_cmd("below"))
    assert [type(o).__name__ for o in txn.ops] == ["InsertTableRowOp"]
    table = after.blocks[1]
    assert len(table.rows) == 3  # the new row landed BELOW the caret row
    new_cell = table.rows[1].cells[0]
    assert text_of_runs(new_cell.blocks[0].runs) == ""
    assert txn.selection_after == caret(new_cell.blocks[0].id, 0)


# --- Borders & shading ------------------------------------------------------


def test_set_cells_shading_cmd_fills_every_selected_cell() -> None:
    state = EditorState(
        doc=doc_of(table2("t1", [["a", "b"], ["c", "d"]])),
        selection=caret("t1-r0c0-p"),
        cell_selection=CellSelection(
            table_id="t1", anchor=CellCoord(row=0, col=0), focus=CellCoord(row=0, col=1)
        ),
    )
    txn, after = dispatch(state, set_cells_shading_cmd("#ffcccc"))
    assert [type(o).__name__ for o in txn.ops] == ["SetTableStructureOp"]
    assert txn.selection_after == state.selection
    shading = [[c.shading for c in r.cells] for r in after.blocks[0].rows]
    assert shading == [["#ffcccc", "#ffcccc"], [None, None]]


# --- Table styles -----------------------------------------------------------


def test_upsert_table_style_stores_the_round_trippable_entity() -> None:
    state = EditorState(doc=doc_of(table2("t1", [["a", "b"]])), selection=caret("t1-r0c0-p"))
    style = TableStyle(id="GrayGrid", name="Gray Grid", conds={})
    txn, after = dispatch(state, upsert_table_style(style))
    # No table references the style, so only the stylesheet op rides along.
    assert [type(o).__name__ for o in txn.ops] == ["SetTableStyleSheetOp"]
    assert after.table_styles is not None
    assert after.table_styles["GrayGrid"].name == "Gray Grid"


# --- Image ------------------------------------------------------------------


def test_insert_image_slots_the_block_between_head_and_tail() -> None:
    state = EditorState(doc=doc_of(para("p1", "abc")), selection=caret("p1", 1))
    txn, after = dispatch(state, insert_image("pic.png", 120, 80))
    assert [type(o).__name__ for o in txn.ops] == ["SplitParagraphOp", "InsertBlockOp"]
    head, image, tail = after.blocks
    assert [b.kind for b in after.blocks] == ["paragraph", "image", "paragraph"]
    assert image.src == "pic.png" and image.width_px == 120 and image.height_px == 80
    assert text_of_runs(head.runs) == "a" and text_of_runs(tail.runs) == "bc"
    assert txn.selection_after == caret(txn.ops[0].new_block_id, 0)


def test_insert_image_seeds_a_draggable_anchor_at_the_caret() -> None:
    """A fresh insert lands on the in-front-of-text layer, centred in the text
    column, so the first drag can move it (an inline block never moves)."""
    state = EditorState(doc=doc_of(para("p1", "abc")), selection=caret("p1", 1))
    _txn, after = dispatch(state, insert_image("pic.png", 120, 80))
    _head, image, _tail = after.blocks
    assert image.anchor is not None
    assert image.anchor.behind is False
    assert image.anchor.rel_from_h == "margin"
    assert image.anchor.rel_from_v == "paragraph"
    assert image.anchor.offset_y_px == 0.0
    sec = state.doc.section
    column = sec.page_width_px - sec.margin_px.left - sec.margin_px.right
    assert image.anchor.offset_x_px == max(0.0, (column - image.width_px) / 2)


def test_anchor_image_at_seeds_a_page_absolute_anchor_at_that_spot() -> None:
    """An in-flow image lifted by a drag keeps the spot it sat on: the
    fresh anchor is page-absolute, in front of the text, and drops the wrap."""
    state = EditorState(
        doc=doc_of(
            para("p1", "abc"),
            ImageBlock(
                id="im1", revision=0, src="pic.png", width_px=120, height_px=80, align="left"
            ),
        ),
        selection=caret("p1", 1),
    )
    _txn, after = dispatch(state, anchor_image_at("im1", 200.0, 90.0))
    _para, image = after.blocks
    assert image.anchor is not None
    assert image.anchor.rel_from_h == "page"
    assert image.anchor.rel_from_v == "page"
    assert image.anchor.offset_x_px == 200.0
    assert image.anchor.offset_y_px == 90.0
    assert image.anchor.behind is False


# --- Table properties -------------------------------------------------------


def test_set_cell_v_align_cmd_sets_only_the_caret_cell() -> None:
    state = EditorState(
        doc=doc_of(table2("t1", [["a", "b"], ["c", "d"]])),
        selection=caret("t1-r1c1-p"),
    )
    txn, after = dispatch(state, set_cell_v_align_cmd("center"))
    assert [type(o).__name__ for o in txn.ops] == ["SetTableStructureOp"]
    v_align = [[c.v_align for c in r.cells] for r in after.blocks[0].rows]
    assert v_align == [[None, None], [None, "center"]]


# --- Direct formatting ------------------------------------------------------


def test_set_char_style_patches_only_the_selected_run_range() -> None:
    state = EditorState(doc=doc_of(para("p1", "hello world")), selection=sel_range("p1", 0, 5))
    txn, after = dispatch(state, set_char_style({"bold": True}))
    assert [type(o).__name__ for o in txn.ops] == ["SetRunsOp"]
    assert txn.selection_after == state.selection
    runs = after.blocks[0].runs
    assert text_of_runs(runs) == "hello world"  # UTF-16: text is unchanged
    assert [(r.text, r.style.bold) for r in runs] == [("hello", True), (" world", False)]


# --- Named styles -----------------------------------------------------------


def test_apply_named_style_restyles_the_selected_paragraph() -> None:
    state = EditorState(doc=doc_of(para("p1", "hello")), selection=caret("p1"))
    txn, after = dispatch(state, apply_named_style("Heading1"))
    assert [type(o).__name__ for o in txn.ops] == ["SetParaStyleOp", "SetRunsOp"]
    assert txn.selection_after == state.selection
    assert after.blocks[0].style.named_style == "Heading1"


# --- Page groups ------------------------------------------------------------


def test_pin_page_break_before_cmd_flags_the_paragraph() -> None:
    state = EditorState(doc=doc_of(para("p1", "hello")), selection=caret("p1"))
    txn, after = dispatch(state, pin_page_break_before_cmd("p1"))
    assert [type(o).__name__ for o in txn.ops] == ["SetParaStyleOp"]
    assert txn.selection_after == state.selection
    assert after.blocks[0].style.page_break_before is True


def test_pin_page_break_before_cmd_is_a_no_op_when_the_paragraph_breaks() -> None:
    state = EditorState(
        doc=doc_of(para("p1", "hello", page_break_before=True)),
        selection=caret("p1"),
    )
    assert pin_page_break_before_cmd("p1")(state) is None


def test_split_paragraph_uses_the_focus_block_and_skips_both_index_builds(
    monkeypatch: Any,
) -> None:
    """The repeated-Enter path must not rebuild the id or location indexes.

    A structural edit invalidates both model indexes. The runtime already holds
    the paragraph that edit produced, and the command can name its top-level
    block index, so neither ``block_by_id`` nor ``locate_paragraph`` needs to
    walk 905k blocks for the very id the previous Enter created.
    """
    import solidwriting.editor.commands as commands_module
    import solidwriting.model.ops as ops_module

    first = para("p1", "hello")
    second = para("p2", "world")
    doc = doc_of(first, second)
    state = EditorState(doc=doc, selection=caret("p2", 5), focus_block=second)

    def fail(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("a full model index must not be built here")

    monkeypatch.setattr(commands_module, "block_by_id", fail)
    monkeypatch.setattr(ops_module, "locate_paragraph", fail)

    txn = split_paragraph()(state)
    assert txn is not None
    assert isinstance(txn.ops[0], SplitParagraphOp)
    assert txn.ops[0].at_index == 1
    after = doc
    for op in txn.ops:
        after = apply_op(after, op).doc
    assert [block.id for block in after.blocks[:2]] == ["p1", "p2"]
    assert len(after.blocks) == 3
    assert text_of_runs(after.blocks[2].runs) == ""  # type: ignore[union-attr]
    assert after.blocks[2].id == txn.selection_after.focus.block_id  # type: ignore[union-attr]


def test_first_enter_resolves_a_top_level_paragraph_without_the_para_index(
    monkeypatch: Any,
) -> None:
    """No focus block yet: one top-level scan replaces the whole id map."""
    import solidwriting.editor.commands as commands_module
    import solidwriting.model.ops as ops_module

    first = para("p1", "hello")
    second = para("p2", "world")
    doc = doc_of(first, second)
    state = EditorState(doc=doc, selection=caret("p2", 5))

    def fail(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("a full model index must not be built here")

    monkeypatch.setattr(commands_module, "block_by_id", fail)
    monkeypatch.setattr(ops_module, "locate_paragraph", fail)

    txn = split_paragraph()(state)
    assert txn is not None
    assert isinstance(txn.ops[0], SplitParagraphOp)
    assert txn.ops[0].at_index == 1
    after = doc
    for op in txn.ops:
        after = apply_op(after, op).doc
    assert [block.id for block in after.blocks[:2]] == ["p1", "p2"]
    assert len(after.blocks) == 3
    assert text_of_runs(after.blocks[2].runs) == ""  # type: ignore[union-attr]
