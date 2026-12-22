# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Document operations: text edits, paragraph merges and splits, fields, TOC,
and table row/column changes, including their inverse operations."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    FieldDef,
    FieldSpecPage,
    PageMargins,
    Paragraph,
    ParaStyle,
    RowHeight,
    RowProps,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeGeometry,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import (
    DeleteRangeOp,
    InsertTextOp,
    MergeParagraphsOp,
    SetFieldOp,
    SetRowHeightOp,
    SetTocInstructionOp,
    SplitParagraphOp,
    apply_op,
    style_eq,
)
from solidwriting.model.position import DocPosition
from solidwriting.model.text import text_of_runs

# ---------------------------------------------------------------------------
# Fixtures.


def section() -> SectionProps:
    return SectionProps(
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
    )


_CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
_PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(id: str, text: str) -> Paragraph:
    return Paragraph(id=id, revision=0, runs=(Run(text=text, style=_CHAR),), style=_PARA)


def doc_of(*blocks: Block) -> Document:
    return Document(section=section(), blocks=tuple(blocks))


def page_field(id: str) -> FieldDef:
    return FieldDef(
        id=id,
        instruction=" PAGE \\* roman ",
        name="PAGE",
        kind="builtin",
        spec=FieldSpecPage(num_fmt="roman"),
    )


class TestSetField:
    def test_registers_a_field_def_and_its_inverse_removes_it(self) -> None:
        defn = page_field("f0")
        r = apply_op(doc_of(para("p", "x")), SetFieldOp(id="f0", def_=defn))
        assert r.doc.fields is not None
        assert r.doc.fields["f0"] == defn
        back = apply_op(r.doc, r.inverse).doc
        assert back.fields is None or "f0" not in back.fields

    def test_removing_a_field_def_round_trips_via_inverse(self) -> None:
        defn = page_field("f0")
        d = replace(doc_of(para("p", "x")), fields={"f0": defn})
        r = apply_op(d, SetFieldOp(id="f0", def_=None))
        assert r.doc.fields is None or r.doc.fields.get("f0") is None
        back = apply_op(r.doc, r.inverse).doc
        assert back.fields is not None
        assert back.fields["f0"] == defn

    def test_does_not_mutate_the_input_document(self) -> None:
        d = doc_of(para("p", "x"))
        apply_op(d, SetFieldOp(id="f0", def_=page_field("f0")))
        assert d.fields is None


class TestSetTocInstruction:
    def test_sets_the_instruction_and_inverse_restores_the_prior_value(self) -> None:
        r = apply_op(
            doc_of(para("p", "x")),
            SetTocInstructionOp(instruction=' TOC \\o "1-5" \\h '),
        )
        assert r.doc.toc_instruction == ' TOC \\o "1-5" \\h '
        back = apply_op(r.doc, r.inverse).doc
        assert back.toc_instruction is None

    def test_replacing_an_existing_instruction_round_trips_via_inverse(self) -> None:
        d = replace(doc_of(para("p", "x")), toc_instruction=' TOC \\o "1-3" ')
        r = apply_op(d, SetTocInstructionOp(instruction=' TOC \\o "1-2" \\z '))
        assert r.doc.toc_instruction == ' TOC \\o "1-2" \\z '
        back = apply_op(r.doc, r.inverse).doc
        assert back.toc_instruction == ' TOC \\o "1-3" '

    def test_does_not_mutate_the_input_document(self) -> None:
        d = doc_of(para("p", "x"))
        apply_op(d, SetTocInstructionOp(instruction=" TOC "))
        assert d.toc_instruction is None


class TestSplitParagraphBlockLevelContentControl:
    def test_carries_new_sdt_path_onto_the_tail(self) -> None:
        # Enter at the end of a paragraph inside a block-level SDT must keep the
        # tail inside the control.
        src = replace(para("p", "hello world"), sdt_path=("sec",))
        r = apply_op(
            doc_of(src),
            SplitParagraphOp(
                at=DocPosition(block_id="p", offset=5),
                new_block_id="p2",
                new_sdt_path=("sec",),
            ),
        )
        head, tail = r.doc.blocks
        assert head.sdt_path == ("sec",)  # head keeps it (untouched)
        assert tail.sdt_path == ("sec",)  # tail inherits it

    def test_a_split_without_new_sdt_path_leaves_the_tail_outside_a_control(self) -> None:
        r = apply_op(
            doc_of(para("p", "hello world")),
            SplitParagraphOp(at=DocPosition(block_id="p", offset=5), new_block_id="p2"),
        )
        tail = r.doc.blocks[1]
        assert tail.sdt_path is None

    def test_merge_inverse_restores_the_tail_block_level_control(self) -> None:
        head = replace(para("p", "hello "), sdt_path=("sec",))
        tail = replace(para("p2", "world"), sdt_path=("sec",))
        merge = apply_op(doc_of(head, tail), MergeParagraphsOp(first_block_id="p"))
        assert len(merge.doc.blocks) == 1
        # Undo: the re-split must put the control back on the restored tail.
        undo = apply_op(merge.doc, merge.inverse)
        assert undo.doc.blocks[1].sdt_path == ("sec",)


def shape_doc(*shape_paras: Paragraph) -> Document:
    return Document(
        section=section(),
        blocks=(
            para("body", "Body"),
            ShapeBlock(
                id="s",
                revision=0,
                geometry=ShapeGeometry(preset="rect"),
                width_px=200,
                height_px=100,
                align="left",
                text=ShapeTextBody(blocks=tuple(shape_paras)),
            ),
        ),
    )


def shape_text(d: Document, pi: int = 0) -> str:
    shape = d.blocks[1]
    assert isinstance(shape, ShapeBlock) and shape.text is not None
    return text_of_runs(shape.text.blocks[pi].runs)


def shape_rev(d: Document) -> int:
    shape = d.blocks[1]
    assert isinstance(shape, ShapeBlock)
    return shape.revision


class TestEditableShapeTextBoxBody:
    def test_inserts_text_and_inverse_restores_it(self) -> None:
        d = shape_doc(para("t0", "Hi"))
        r = apply_op(d, InsertTextOp(at=DocPosition(block_id="t0", offset=2), text="!"))
        assert shape_text(r.doc) == "Hi!"
        assert shape_rev(r.doc) == 1  # shape revision bumped
        assert shape_text(apply_op(r.doc, r.inverse).doc) == "Hi"  # undo

    def test_deletes_a_range_and_inverse_restores_it(self) -> None:
        d = shape_doc(para("t0", "Hello"))
        r = apply_op(d, DeleteRangeOp(block_id="t0", start=0, end=3))
        assert shape_text(r.doc) == "lo"
        assert shape_text(apply_op(r.doc, r.inverse).doc) == "Hello"

    def test_splits_a_text_box_paragraph_and_the_inverse_merges_them_back(self) -> None:
        d = shape_doc(para("t0", "onetwo"))
        r = apply_op(
            d,
            SplitParagraphOp(at=DocPosition(block_id="t0", offset=3), new_block_id="t1"),
        )
        shape = r.doc.blocks[1]
        assert isinstance(shape, ShapeBlock) and shape.text is not None
        assert [text_of_runs(p.runs) for p in shape.text.blocks] == ["one", "two"]
        # Undo: merge restores the single paragraph.
        undo_shape = apply_op(r.doc, r.inverse).doc.blocks[1]
        assert isinstance(undo_shape, ShapeBlock) and undo_shape.text is not None
        assert len(undo_shape.text.blocks) == 1
        assert text_of_runs(undo_shape.text.blocks[0].runs) == "onetwo"

    def test_merges_two_text_box_paragraphs_and_the_inverse_splits_them_back(self) -> None:
        d = shape_doc(para("t0", "one"), para("t1", "two"))
        r = apply_op(d, MergeParagraphsOp(first_block_id="t0"))
        shape = r.doc.blocks[1]
        assert isinstance(shape, ShapeBlock) and shape.text is not None
        assert len(shape.text.blocks) == 1
        assert text_of_runs(shape.text.blocks[0].runs) == "onetwo"
        # Undo: re-split restores both paragraphs.
        undo_shape = apply_op(r.doc, r.inverse).doc.blocks[1]
        assert isinstance(undo_shape, ShapeBlock) and undo_shape.text is not None
        assert [text_of_runs(p.runs) for p in undo_shape.text.blocks] == ["one", "two"]


def cell(id: str, text: str) -> TableCell:
    return TableCell(id=id, blocks=(para(id, text),))


def table_doc(*rows: TableRow) -> Document:
    return doc_of(TableBlock(id="t0", revision=0, rows=tuple(rows)))


def first_row(d: Document) -> TableRow:
    block = d.blocks[0]
    assert isinstance(block, TableBlock)
    return block.rows[0]


class TestSetRowHeight:
    def test_writes_a_rows_height_as_at_least_and_inverse_clears_it(self) -> None:
        d = table_doc(TableRow(cells=(cell("a", "x"),)), TableRow(cells=(cell("b", "y"),)))
        r = apply_op(
            d,
            SetRowHeightOp(table_id="t0", row_index=0, height=RowHeight(value=80, rule="atLeast")),
        )
        props = first_row(r.doc).props
        assert props is not None
        assert props.height == RowHeight(value=80, rule="atLeast")
        # the second row is untouched
        assert r.doc.blocks[0].rows[1].props is None
        undo = apply_op(r.doc, r.inverse)
        assert first_row(undo.doc).props is None

    def test_replacing_an_existing_height_round_trips_preserving_sibling_props(self) -> None:
        d = table_doc(
            TableRow(
                cells=(cell("a", "x"),),
                props=RowProps(height=RowHeight(value=50, rule="exact"), cant_split=True),
            )
        )
        r = apply_op(
            d,
            SetRowHeightOp(
                table_id="t0", row_index=0, height=RowHeight(value=120, rule="atLeast")
            ),
        )
        assert first_row(r.doc).props == RowProps(
            height=RowHeight(value=120, rule="atLeast"), cant_split=True
        )
        undo = apply_op(r.doc, r.inverse)
        assert first_row(undo.doc).props == RowProps(
            height=RowHeight(value=50, rule="exact"), cant_split=True
        )

    def test_clearing_height_drops_the_props_when_nothing_else_remains(self) -> None:
        d = table_doc(
            TableRow(
                cells=(cell("a", "x"),),
                props=RowProps(height=RowHeight(value=60, rule="atLeast")),
            )
        )
        r = apply_op(d, SetRowHeightOp(table_id="t0", row_index=0, height=None))
        assert first_row(r.doc).props is None
        # inverse restores the prior height
        back = apply_op(r.doc, r.inverse)
        props = first_row(back.doc).props
        assert props is not None
        assert props.height == RowHeight(value=60, rule="atLeast")


class TestStyleEq:
    def test_runs_differing_only_in_field_id_are_not_equal(self) -> None:
        # Inline field markers are run boundaries: they survive normalization.
        assert style_eq(replace(_CHAR, field_id="f0"), _CHAR) is False
        assert style_eq(replace(_CHAR, field_id="f0"), replace(_CHAR, field_id="f1")) is False
        assert style_eq(replace(_CHAR, field_id="f0"), replace(_CHAR, field_id="f0")) is True
