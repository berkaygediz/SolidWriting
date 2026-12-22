# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for document editor."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from dataclasses import replace
from typing import Any

import pytest

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.document_editor import DocumentEditor, EditorError, InsertParagraphOptions
from solidwriting.model.query import get_paragraphs, sdt_text, text_of
from solidwriting.model.sdt import SdtListItem, SdtProps
from solidwriting.model.stylesheet import NamedStyle, Stylesheet

# ---------------------------------------------------------------------------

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


def para(id: str, text: str, extra: Mapping[str, Any] | None = None) -> Paragraph:
    runs = (Run(text=text, style=CHAR),) if text else ()
    return Paragraph(id=id, revision=0, runs=runs, style=replace(PARA, **dict(extra or {})))


def section() -> SectionProps:
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )


def doc_of(*ps: Paragraph) -> Document:
    return Document(section=section(), blocks=tuple(ps))


def text_at(ed: DocumentEditor, id: str) -> str:
    p = ed.get_paragraph(id)
    assert p is not None
    return text_of(p)


def run_of(text: str, sdt_path: Sequence[str] | None = None) -> Run:
    style = CHAR if sdt_path is None else replace(CHAR, sdt_path=tuple(sdt_path))
    return Run(text=text, style=style)


def mk_para(id: str, runs: Sequence[Run], **extra: Any) -> Paragraph:
    kwargs: dict[str, Any] = {"id": id, "revision": 0, "runs": tuple(runs), "style": PARA}
    kwargs.update(extra)  
    return Paragraph(**kwargs)


def table2(id: str, rows: Sequence[Sequence[str]]) -> TableBlock:
    out: list[TableRow] = []
    for cells in rows:
        out.append(
            TableRow(
                cells=tuple(
                    TableCell(id=f"{id}-r-c{c}", blocks=(para(f"{id}-{t}", t),))
                    for c, t in enumerate(cells)
                )
            )
        )
    return TableBlock(id=id, revision=0, rows=tuple(out))


# --- DocumentEditor - text editing -------------------------------------------


def test_set_paragraph_text_replaces_run_text_and_does_not_mutate_the_input() -> None:
    input_doc = doc_of(para("p", "hello"))
    ed = DocumentEditor(input_doc)
    ed.set_paragraph_text("p", "world")
    assert text_at(ed, "p") == "world"
    assert input_doc.blocks[0].runs[0].text == "hello"  # input untouched
    assert ed.doc is not input_doc


def test_insert_text_delete_text_replace_text_operate_on_utf16_offsets() -> None:
    ed = DocumentEditor(doc_of(para("p", "hello world")))
    ed.insert_text("p", 5, ",")
    assert text_at(ed, "p") == "hello, world"
    ed.delete_text("p", 0, 7)
    assert text_at(ed, "p") == "world"
    ed.replace_text("p", 0, 5, "earth")
    assert text_at(ed, "p") == "earth"


def test_set_paragraph_style_patches_the_paragraph_style() -> None:
    ed = DocumentEditor(doc_of(para("p", "x")))
    ed.set_paragraph_style("p", {"align": "center"})
    assert ed.get_paragraph("p").style.align == "center"


def test_throws_on_unknown_paragraph_ids() -> None:
    ed = DocumentEditor(doc_of(para("p", "x")))
    with pytest.raises(EditorError, match="not found"):
        ed.set_paragraph_text("nope", "y")


def test_clears_an_already_empty_paragraph_without_requiring_a_style() -> None:
    ed = DocumentEditor(doc_of(para("p", "")))
    ed.set_paragraph_text("p", "")  # must not throw
    assert ed.get_paragraph("p").runs == ()


# --- DocumentEditor - structural editing -------------------------------------


def test_insert_paragraph_after_clones_reference_style_minus_section_break_and_mints_id() -> None:
    ed = DocumentEditor(
        doc_of(
            para(
                "a",
                "first",
                {
                    "align": "right",
                    "section_break": SectionBreak(type="nextPage", props=SectionPatch()),
                },
            ),
            para("b", "second"),
        )
    )
    ed.insert_paragraph("a", "inserted")
    id = ed.last_inserted_id
    assert id is not None
    assert [x.id for x in ed.doc.blocks] == ["a", id, "b"]
    inserted = ed.get_paragraph(id)
    assert inserted is not None
    assert text_of(inserted) == "inserted"
    assert inserted.style.align == "right"  # inherited
    assert inserted.style.section_break is None  # structural marker stripped


def test_insert_paragraph_before_inserts_at_the_expected_index() -> None:
    ed = DocumentEditor(doc_of(para("a", "first"), para("b", "second")))
    ed.insert_paragraph("b", "middle", InsertParagraphOptions(position="before"))
    assert [x.id for x in ed.doc.blocks] == ["a", ed.last_inserted_id, "b"]


def test_remove_block_drops_a_top_level_block() -> None:
    ed = DocumentEditor(doc_of(para("a", "first"), para("b", "second")))
    ed.remove_block("a")
    assert [x.id for x in ed.doc.blocks] == ["b"]


def test_insert_paragraph_throws_when_the_expected_is_not_a_top_level_block() -> None:
    doc = Document(
        section=section(),
        blocks=(
            para("p", "body"),
            TableBlock(
                id="t",
                revision=0,
                rows=(
                    TableRow(
                        cells=(
                            TableCell(
                                id="c0", blocks=(para("cellPara", "in cell"),)
                            ),
                        )
                    ),
                ),
            ),
        ),
    )
    ed = DocumentEditor(doc)
    with pytest.raises(EditorError, match="not a top-level block"):
        ed.insert_paragraph("cellPara", "x")


def test_insert_paragraph_throws_when_reference_is_not_a_paragraph_and_no_style_given() -> None:
    doc = Document(
        section=section(),
        blocks=(
            TableBlock(
                id="t",
                revision=0,
                rows=(
                    TableRow(
                        cells=(
                            TableCell(
                                id="c0", blocks=(para("cellPara", "in cell"),)
                            ),
                        )
                    ),
                ),
            ),
        ),
    )
    ed = DocumentEditor(doc)
    with pytest.raises(EditorError, match="not a paragraph"):
        ed.insert_paragraph("t", "x")


# --- DocumentEditor - undo / redo --------------------------------------------


def test_undo_reverts_the_last_edit_redo_re_applies_it() -> None:
    ed = DocumentEditor(doc_of(para("p", "hello")))
    ed.set_paragraph_text("p", "world")
    assert ed.can_undo
    assert ed.undo() is True
    assert text_at(ed, "p") == "hello"
    assert ed.can_redo
    assert ed.redo() is True
    assert text_at(ed, "p") == "world"


def test_a_multi_op_edit_replace_text_undoes_as_a_single_step() -> None:
    ed = DocumentEditor(doc_of(para("p", "hello world")))
    ed.replace_text("p", 0, 5, "goodbye")
    assert text_at(ed, "p") == "goodbye world"
    ed.undo()
    assert text_at(ed, "p") == "hello world"


def test_returns_false_when_there_is_nothing_to_undo_or_redo() -> None:
    ed = DocumentEditor(doc_of(para("p", "x")))
    assert ed.undo() is False
    assert ed.redo() is False


def test_a_new_edit_clears_the_redo_stack() -> None:
    ed = DocumentEditor(doc_of(para("p", "hello")))
    ed.set_paragraph_text("p", "world")
    ed.undo()
    ed.set_paragraph_text("p", "earth")
    assert not ed.can_redo
    assert text_at(ed, "p") == "earth"


def test_insert_paragraph_then_undo_removes_the_inserted_block() -> None:
    ed = DocumentEditor(doc_of(para("a", "first")))
    ed.insert_paragraph("a", "second")
    assert len(get_paragraphs(ed.doc)) == 2
    ed.undo()
    assert [p.id for p in get_paragraphs(ed.doc)] == ["a"]


# --- DocumentEditor - chaining & find ----------------------------------------


def test_edits_chain_and_find_locates_matches_on_the_live_doc() -> None:
    ed = DocumentEditor(doc_of(para("a", "alpha"), para("b", "beta")))
    ed.set_paragraph_text("a", "gamma").set_paragraph_text("b", "gamma two")
    assert [m.paragraph.id for m in ed.find("gamma")] == ["a", "b"]


# --- DocumentEditor - SDT props ----------------------------------------------


def doc_with(props: SdtProps) -> Document:
    return Document(
        section=section(),
        blocks=(
            mk_para(
                "p",
                [run_of("before "), run_of("val", ("c",)), run_of(" after")],
            ),
        ),
        sdts={"c": props},
    )


def test_set_sdt_props_merges_the_patch_and_preserves_type_undo_restores() -> None:
    ed = DocumentEditor(doc_with(SdtProps(type="plainText", tag="T")))
    ed.set_sdt_props("c", {"alias": "Full Name", "tag": "Name"})
    assert ed.doc.sdts["c"] == SdtProps(
        type="plainText", tag="Name", alias="Full Name"
    )
    ed.undo()
    assert ed.doc.sdts["c"] == SdtProps(type="plainText", tag="T")


def test_set_sdt_props_never_changes_the_control_type_even_for_an_untyped_caller() -> None:
    ed = DocumentEditor(doc_with(SdtProps(type="plainText", tag="T")))
    # `type` is excluded from the patch shape; force it through as an untyped
    # runtime caller would, and confirm it is ignored.
    ed.set_sdt_props("c", {"type": "checkbox", "tag": "N"})
    assert ed.doc.sdts["c"].type == "plainText"
    assert ed.doc.sdts["c"].tag == "N"


def test_set_checkbox_flips_a_checkbox_controls_state() -> None:
    ed = DocumentEditor(doc_with(SdtProps(type="checkbox", checked=False)))
    ed.set_checkbox("c", True)
    assert ed.doc.sdts["c"].checked is True


def test_set_checkbox_throws_for_a_non_checkbox_control() -> None:
    ed = DocumentEditor(doc_with(SdtProps(type="plainText")))
    with pytest.raises(EditorError, match="not a checkbox"):
        ed.set_checkbox("c", True)


def test_throws_on_unknown_control_ids() -> None:
    ed = DocumentEditor(doc_with(SdtProps(type="plainText")))
    with pytest.raises(EditorError, match="not found"):
        ed.set_sdt_props("nope", {})
    with pytest.raises(EditorError, match="not found"):
        ed.set_sdt_text("nope", "x")


# --- DocumentEditor - setSdtText ---------------------------------------------


def test_fills_an_inline_control_keeping_surrounding_text_and_the_control_tag() -> None:
    doc = Document(
        section=section(),
        blocks=(
            mk_para("p", [run_of("Name: "), run_of("Ada", ("c",)), run_of("!")]),
        ),
        sdts={"c": SdtProps(type="plainText", tag="Name")},
    )
    ed = DocumentEditor(doc)
    ed.set_sdt_text("c", "Bob")
    p = ed.get_paragraph("p")
    assert p is not None
    assert text_of(p) == "Name: Bob!"
    assert sdt_text(ed.doc, "c") == "Bob"
    # the replacement run is still tagged with the control id
    bob = next(r for r in p.runs if r.text == "Bob")
    assert bob.style.sdt_path == ("c",)
    ed.undo()
    assert sdt_text(ed.doc, "c") == "Ada"


def test_preserves_ancestry_when_filling_a_nested_inline_control() -> None:
    doc = Document(
        section=section(),
        blocks=(
            mk_para("p", [run_of("x"), run_of("42", ("outer", "inner")), run_of("y")]),
        ),
        sdts={"outer": SdtProps(type="richText"), "inner": SdtProps(type="plainText")},
    )
    ed = DocumentEditor(doc)
    ed.set_sdt_text("inner", "99")
    hit = next(r for r in ed.get_paragraph("p").runs if r.text == "99")
    assert hit.style.sdt_path == ("outer", "inner")  # outer control survives
    assert sdt_text(ed.doc, "inner") == "99"
    assert sdt_text(ed.doc, "outer") == "99"


def test_fills_a_block_level_control_over_a_single_paragraph_keeping_its_sdt_path() -> None:
    doc = Document(
        section=section(),
        blocks=(mk_para("b", [run_of("old value")], sdt_path=("sec",)),),
        sdts={"sec": SdtProps(type="richText", tag="Section")},
    )
    ed = DocumentEditor(doc)
    ed.set_sdt_text("sec", "new value")
    b = ed.get_paragraph("b")
    assert b is not None
    assert text_of(b) == "new value"
    assert b.sdt_path == ("sec",)  # block-level membership intact


def test_clears_the_placeholder_flag_when_filling_a_control() -> None:
    doc = Document(
        section=section(),
        blocks=(mk_para("p", [run_of("placeholder", ("c",))]),),
        sdts={"c": SdtProps(type="plainText", placeholder=True)},
    )
    ed = DocumentEditor(doc)
    ed.set_sdt_text("c", "real")
    assert ed.doc.sdts["c"].placeholder is False
    ed.undo()
    assert ed.doc.sdts["c"].placeholder is True  # both ops undo as one step


def test_throws_for_a_control_spanning_multiple_blocks() -> None:
    doc = Document(
        section=section(),
        blocks=(
            mk_para("b0", [run_of("one")], sdt_path=("sec",)),
            mk_para("b1", [run_of("two")], sdt_path=("sec",)),
        ),
        sdts={"sec": SdtProps(type="richText")},
    )
    ed = DocumentEditor(doc)
    with pytest.raises(EditorError, match="spans 2 block"):
        ed.set_sdt_text("sec", "x")


# --- DocumentEditor - setSdtValue --------------------------------------------


def list_doc(type_: str) -> Document:
    items = (
        SdtListItem(display="One", value="1"),
        SdtListItem(display="Two", value="2"),
    )
    return Document(
        section=section(),
        blocks=(mk_para("p", [run_of("One", ("c",))]),),
        sdts={"c": SdtProps(type=type_, list_items=items)},
    )


def test_selects_a_dropdown_option_by_value_text_becomes_the_display() -> None:
    ed = DocumentEditor(list_doc("dropDown"))
    ed.set_sdt_value("c", "2")
    assert sdt_text(ed.doc, "c") == "Two"


def test_selects_by_display_when_no_value_matches() -> None:
    ed = DocumentEditor(list_doc("dropDown"))
    ed.set_sdt_value("c", "Two")
    assert sdt_text(ed.doc, "c") == "Two"


def test_throws_for_a_value_that_is_not_a_dropdown_option() -> None:
    ed = DocumentEditor(list_doc("dropDown"))
    with pytest.raises(EditorError, match="not an option"):
        ed.set_sdt_value("c", "nope")


def test_allows_free_text_on_a_combo_box() -> None:
    ed = DocumentEditor(list_doc("comboBox"))
    ed.set_sdt_value("c", "Freeform")
    assert sdt_text(ed.doc, "c") == "Freeform"


def test_throws_for_a_non_list_control() -> None:
    doc = Document(
        section=section(),
        blocks=(mk_para("p", [run_of("x", ("c",))]),),
        sdts={"c": SdtProps(type="plainText")},
    )
    ed = DocumentEditor(doc)
    with pytest.raises(EditorError, match="use setSdtText"):
        ed.set_sdt_value("c", "x")


# --- DocumentEditor - removeSdt ----------------------------------------------


def test_unwraps_an_inline_control_strips_the_tag_keeps_text_deletes_props_undo_restores() -> None:
    doc = Document(
        section=section(),
        blocks=(mk_para("p", [run_of("A "), run_of("val", ("c",)), run_of(" B")]),),
        sdts={"c": SdtProps(type="plainText", tag="T")},
    )
    ed = DocumentEditor(doc)
    ed.remove_sdt("c")
    p = ed.get_paragraph("p")
    assert p is not None
    assert text_of(p) == "A val B"  # content preserved
    assert all(r.style.sdt_path is None for r in p.runs)
    assert (ed.doc.sdts or {}).get("c") is None  # props deleted (invariant kept)
    ed.undo()
    assert ed.doc.sdts["c"] == SdtProps(type="plainText", tag="T")
    assert sdt_text(ed.doc, "c") == "val"


def test_unwrapping_an_outer_control_keeps_the_nested_inner_control() -> None:
    doc = Document(
        section=section(),
        blocks=(mk_para("p", [run_of("42", ("outer", "inner"))]),),
        sdts={"outer": SdtProps(type="richText"), "inner": SdtProps(type="plainText")},
    )
    ed = DocumentEditor(doc)
    ed.remove_sdt("outer")
    assert (ed.doc.sdts or {}).get("outer") is None
    assert "inner" in ed.doc.sdts
    # inner survives with its path shortened to just [inner]
    assert ed.get_paragraph("p").runs[0].style.sdt_path == ("inner",)
    assert sdt_text(ed.doc, "inner") == "42"


def test_delete_contents_removes_the_tagged_runs_too() -> None:
    doc = Document(
        section=section(),
        blocks=(mk_para("p", [run_of("keep "), run_of("gone", ("c",))]),),
        sdts={"c": SdtProps(type="plainText")},
    )
    ed = DocumentEditor(doc)
    ed.remove_sdt("c", delete_contents=True)
    assert text_of(ed.get_paragraph("p")) == "keep "
    assert (ed.doc.sdts or {}).get("c") is None


def test_unwraps_a_block_level_control_on_a_top_level_body_paragraph() -> None:
    doc = Document(
        section=section(),
        blocks=(mk_para("b", [run_of("body value")], sdt_path=("sec",)),),
        sdts={"sec": SdtProps(type="richText")},
    )
    ed = DocumentEditor(doc)
    ed.remove_sdt("sec")
    b = ed.get_paragraph("b")
    assert b is not None
    assert b.sdt_path is None
    assert text_of(b) == "body value"
    assert (ed.doc.sdts or {}).get("sec") is None


def test_delete_contents_removes_a_block_level_member_block() -> None:
    doc = Document(
        section=section(),
        blocks=(
            mk_para("keep", [run_of("stay")]),
            mk_para("b", [run_of("go")], sdt_path=("sec",)),
        ),
        sdts={"sec": SdtProps(type="richText")},
    )
    ed = DocumentEditor(doc)
    ed.remove_sdt("sec", delete_contents=True)
    assert [x.id for x in ed.doc.blocks] == ["keep"]
    assert (ed.doc.sdts or {}).get("sec") is None


def test_throws_for_a_block_level_member_inside_a_table_cell() -> None:
    doc = Document(
        section=section(),
        blocks=(
            TableBlock(
                id="t",
                revision=0,
                rows=(
                    TableRow(
                        cells=(
                            TableCell(
                                id="c0",
                                blocks=(
                                    mk_para(
                                        "cp", [run_of("x")], sdt_path=("sec",)
                                    ),
                                ),
                            ),
                        )
                    ),
                ),
            ),
        ),
        sdts={"sec": SdtProps(type="richText")},
    )
    ed = DocumentEditor(doc)
    with pytest.raises(EditorError, match="table cell"):
        ed.remove_sdt("sec")


def test_throws_for_a_block_level_member_in_a_header_footer_band() -> None:
    doc = Document(
        section=replace(
            section(),
            header=(mk_para("hp", [run_of("x")], sdt_path=("sec",)),),
        ),
        blocks=(mk_para("p", [run_of("body")]),),
        sdts={"sec": SdtProps(type="richText")},
    )
    ed = DocumentEditor(doc)
    with pytest.raises(EditorError, match="header band"):
        ed.remove_sdt("sec")


def test_throws_for_a_block_level_member_in_a_note_body() -> None:
    doc = Document(
        section=section(),
        blocks=(mk_para("p", [run_of("body")]),),
        footnotes={"fn1": (mk_para("fp", [run_of("x")], sdt_path=("sec",)),)},
        sdts={"sec": SdtProps(type="richText")},
    )
    ed = DocumentEditor(doc)
    with pytest.raises(EditorError, match="note body"):
        ed.remove_sdt("sec")


def test_undo_restores_a_block_level_controls_path_and_props() -> None:
    doc = Document(
        section=section(),
        blocks=(mk_para("b", [run_of("value")], sdt_path=("sec",)),),
        sdts={"sec": SdtProps(type="richText", tag="S")},
    )
    ed = DocumentEditor(doc)
    ed.remove_sdt("sec")
    assert ed.get_paragraph("b").sdt_path is None
    ed.undo()
    assert ed.get_paragraph("b").sdt_path == ("sec",)
    assert ed.doc.sdts["sec"] == SdtProps(type="richText", tag="S")


def test_remove_sdt_throws_on_unknown_control_ids() -> None:
    ed = DocumentEditor(
        Document(section=section(), blocks=(mk_para("p", [run_of("x")]),))
    )
    with pytest.raises(EditorError, match="not found"):
        ed.remove_sdt("nope")


# --- DocumentEditor - replaceAllText -----------------------------------------


def test_replaces_all_string_occurrences_across_paragraphs_in_one_undoable_step() -> None:
    ed = DocumentEditor(
        doc_of(para("a", "foo and foo"), para("b", "no match"), para("c", "foo"))
    )
    ed.replace_all_text("foo", "bar")
    assert text_at(ed, "a") == "bar and bar"
    assert text_at(ed, "c") == "bar"
    assert text_at(ed, "b") == "no match"
    ed.undo()
    assert text_at(ed, "a") == "foo and foo"  # one undo reverts every paragraph


def test_supports_a_global_regexp() -> None:
    ed = DocumentEditor(doc_of(para("a", "a1 b2 c3")))
    ed.replace_all_text(re.compile(r"\d"), "#")
    assert text_at(ed, "a") == "a# b# c#"


def test_does_not_match_across_a_run_style_boundary_preserving_run_styling() -> None:
    split = Paragraph(
        id="p",
        revision=0,
        style=PARA,
        runs=(Run(text="fo", style=CHAR), Run(text="o!", style=replace(CHAR, bold=True))),
    )
    ed = DocumentEditor(doc_of(split))
    ed.replace_all_text("foo", "X")  # "foo" spans the two runs → not replaced
    assert text_at(ed, "p") == "foo!"


# --- DocumentEditor - setStyleByName -----------------------------------------


def styled_doc() -> Document:
    return Document(
        section=section(),
        blocks=(para("p", "text"),),
        stylesheet=Stylesheet(
            default_style_id="Normal",
            styles=(
                NamedStyle(
                    id="H1",
                    name="Heading 1",
                    char={"bold": True},
                    para={"align": "center"},
                ),
            ),
        ),
    )


def test_resolves_a_style_by_name_and_bakes_its_formatting_and_reference() -> None:
    ed = DocumentEditor(styled_doc())
    ed.set_style_by_name("p", "Heading 1")
    p = ed.get_paragraph("p")
    assert p is not None
    assert p.style.named_style == "H1"
    assert p.style.align == "center"  # resolved para baked
    assert p.runs[0].style.bold is True  # resolved char baked


def test_throws_for_an_unknown_style_name_or_a_document_without_a_stylesheet() -> None:
    with pytest.raises(EditorError, match="no style named"):
        DocumentEditor(styled_doc()).set_style_by_name("p", "Nope")
    with pytest.raises(EditorError, match="no style named"):
        DocumentEditor(doc_of(para("p", "x"))).set_style_by_name("p", "Heading 1")


# --- DocumentEditor - moveBlock ----------------------------------------------


def test_moves_a_body_block_to_a_new_index_in_one_step() -> None:
    ed = DocumentEditor(doc_of(para("a", "A"), para("b", "B"), para("c", "C")))
    ed.move_block("a", 2)
    assert [x.id for x in ed.doc.blocks] == ["b", "c", "a"]
    ed.undo()
    assert [x.id for x in ed.doc.blocks] == ["a", "b", "c"]


def test_is_a_no_op_nothing_committed_when_already_at_the_destination_index() -> None:
    ed = DocumentEditor(doc_of(para("a", "A"), para("b", "B")))
    ed.move_block("b", 0)  # real move → [b, a]
    before = ed.doc
    ed.move_block("b", 0)  # b is already at index 0 → no-op
    assert ed.doc is before  # same reference: no new commit
    assert [x.id for x in ed.doc.blocks] == ["b", "a"]


def test_throws_for_a_block_that_exists_but_is_not_top_level_nested_in_a_table() -> None:
    doc = Document(section=section(), blocks=(table2("t", [["Name"]]),))
    ed = DocumentEditor(doc)
    # a cell paragraph
    with pytest.raises(EditorError, match="not a top-level body block"):
        ed.move_block("t-Name", 0)
    with pytest.raises(EditorError, match="not a top-level body block"):
        ed.move_block("missing", 0)


# --- DocumentEditor - table row/column edits ---------------------------------


def test_inserts_a_row_with_the_given_cell_texts_at_an_index() -> None:
    doc = Document(
        section=section(), blocks=(table2("t", [["Name", "Age"], ["Ada", "36"]]),)
    )
    ed = DocumentEditor(doc)
    ed.insert_table_row_at("t", 1, ["Bob", "40"])
    t = ed.doc.blocks[0]
    assert isinstance(t, TableBlock)
    assert len(t.rows) == 3
    assert text_of(t.rows[1].cells[0].blocks[0]) == "Bob"
    assert text_of(t.rows[1].cells[1].blocks[0]) == "40"


def test_pads_missing_cell_texts_to_the_column_count_empty_cells() -> None:
    doc = Document(section=section(), blocks=(table2("t", [["Name", "Age"]]),))
    ed = DocumentEditor(doc)
    ed.insert_table_row_at("t", 1, ["only"])
    t = ed.doc.blocks[0]
    assert isinstance(t, TableBlock)
    assert len(t.rows[1].cells) == 2
    assert t.rows[1].cells[1].blocks[0].runs == ()  # empty cell


def test_deletes_a_column_by_its_header_text() -> None:
    doc = Document(
        section=section(), blocks=(table2("t", [["Name", "Age"], ["Ada", "36"]]),)
    )
    ed = DocumentEditor(doc)
    ed.delete_column_by_header("t", "Age")
    t = ed.doc.blocks[0]
    assert isinstance(t, TableBlock)
    assert len(t.rows[0].cells) == 1
    assert text_of(t.rows[0].cells[0].blocks[0]) == "Name"


def test_throws_for_an_unknown_header() -> None:
    doc = Document(section=section(), blocks=(table2("t", [["Name"]]),))
    with pytest.raises(EditorError, match="no column headed"):
        DocumentEditor(doc).delete_column_by_header("t", "Nope")


def test_uses_the_requested_cell_count_for_a_brand_new_empty_table_no_truncation() -> None:
    empty = TableBlock(id="t", revision=0, rows=())
    ed = DocumentEditor(Document(section=section(), blocks=(empty,)))
    ed.insert_table_row_at("t", 0, ["A", "B", "C"])
    t = ed.doc.blocks[0]
    assert isinstance(t, TableBlock)
    assert len(t.rows[0].cells) == 3  # all three cells kept, not forced to 1
    assert [text_of(c.blocks[0]) for c in t.rows[0].cells] == ["A", "B", "C"]
