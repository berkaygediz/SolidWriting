# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for equation operations.

The setEquation / setEquationAlign / setEquationScale ops replace a display
equation's math, alignment, or scale, exactly invertible (undo restores the
prior value). All are container-aware - the equation may live in the body, a
header/footer band, or a table cell - and resolve through the generic
locate_block/locate_equation helper."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

import pytest
from unified_libs.math.math_ast import MathEquation, MathNumber, MathRow

from solidwriting.model.document import (
    Block,
    CharStyle,
    Document,
    EquationBlock,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.ops import (
    OpError,
    SetEquationAlignOp,
    SetEquationOp,
    SetEquationScaleOp,
    apply_op,
    locate_block,
    locate_equation,
)

# ---------------------------------------------------------------------------
# Fixtures.
# Fixtures.


def eq(text: str) -> MathEquation:
    return MathEquation(root=MathRow(children=(MathNumber(text=text),)), display=True)


def equation_block(id: str, equation: MathEquation) -> EquationBlock:
    return EquationBlock(id=id, revision=0, equation=equation, align="center")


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


def para(id: str) -> Paragraph:
    return Paragraph(id=id, revision=0, runs=(Run(text="", style=_CHAR),), style=_PARA)


def table_with(id: str, blocks: Sequence[Block]) -> TableBlock:
    cell = TableCell(id=f"{id}-c0", blocks=tuple(blocks))
    return TableBlock(id=id, revision=0, rows=(TableRow(cells=(cell,)),))


def doc_of(
    blocks: Sequence[Block],
    *,
    header: Sequence[Block] | None = None,
    footer: Sequence[Block] | None = None,
) -> Document:
    return Document(
        section=SectionProps(
            page_width_px=816,
            page_height_px=1056,
            margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
            header=tuple(header) if header is not None else None,
            footer=tuple(footer) if footer is not None else None,
        ),
        blocks=tuple(blocks),
    )


def doc_with(equation: MathEquation) -> Document:
    return doc_of([equation_block("e1", equation)])


def number_text(equation: MathEquation) -> str:
    """The first child of the equation root, as a MathNumber's text."""
    first = equation.root.children[0]
    assert isinstance(first, MathNumber)
    return first.text


class TestSetEquationOp:
    def test_replaces_the_equation_and_inverts_cleanly(self) -> None:
        doc = doc_with(eq("1"))
        r = apply_op(doc, SetEquationOp(block_id="e1", equation=eq("2")))
        after = r.doc.blocks[0]
        assert isinstance(after, EquationBlock)
        assert number_text(after.equation) == "2"
        assert after.revision == 1

        # Inverse restores the original.
        back = apply_op(r.doc, r.inverse).doc.blocks[0]
        assert isinstance(back, EquationBlock)
        assert number_text(back.equation) == "1"

    def test_throws_for_a_non_equation_block_id(self) -> None:
        doc = doc_with(eq("1"))
        with pytest.raises(OpError):
            apply_op(doc, SetEquationOp(block_id="missing", equation=eq("9")))

    def test_throws_when_the_id_is_a_top_level_block_of_another_kind(self) -> None:
        doc = doc_of([para("p1")])
        with pytest.raises(OpError):
            apply_op(doc, SetEquationOp(block_id="p1", equation=eq("9")))


class TestSetEquationAlignOp:
    def test_sets_the_alignment_and_inverts_to_the_prior_value(self) -> None:
        doc = doc_with(eq("1"))  # default align "center"
        r = apply_op(doc, SetEquationAlignOp(block_id="e1", align="right"))
        block = r.doc.blocks[0]
        assert isinstance(block, EquationBlock)
        assert block.align == "right"
        back = apply_op(r.doc, r.inverse).doc.blocks[0]
        assert isinstance(back, EquationBlock)
        assert back.align == "center"


class TestSetEquationScaleOp:
    def test_sets_the_scale_and_inverts_to_the_prior_value(self) -> None:
        doc = doc_with(eq("1"))  # no scale field → treated as 1
        r = apply_op(doc, SetEquationScaleOp(block_id="e1", scale=1.5))
        block = r.doc.blocks[0]
        assert isinstance(block, EquationBlock)
        assert block.scale == 1.5
        assert block.revision == 1
        back = apply_op(r.doc, r.inverse).doc.blocks[0]
        assert isinstance(back, EquationBlock)
        assert (back.scale if back.scale is not None else 1) == 1

    def test_inverts_back_to_an_explicit_prior_scale(self) -> None:
        doc = doc_of([replace(equation_block("e1", eq("1")), scale=2)])
        r = apply_op(doc, SetEquationScaleOp(block_id="e1", scale=0.5))
        block = r.doc.blocks[0]
        assert isinstance(block, EquationBlock)
        assert block.scale == 0.5
        back = apply_op(r.doc, r.inverse).doc.blocks[0]
        assert isinstance(back, EquationBlock)
        assert back.scale == 2

    def test_normalizes_scale_1_away_dropping_the_field(self) -> None:
        doc = doc_of([replace(equation_block("e1", eq("1")), scale=2)])
        r = apply_op(doc, SetEquationScaleOp(block_id="e1", scale=1))
        block = r.doc.blocks[0]
        assert isinstance(block, EquationBlock)
        assert block.scale is None  # the field is dropped
        # Inverse restores the explicit prior scale.
        back = apply_op(r.doc, r.inverse).doc.blocks[0]
        assert isinstance(back, EquationBlock)
        assert back.scale == 2

    def test_throws_for_a_non_equation_block_id(self) -> None:
        doc = doc_with(eq("1"))
        with pytest.raises(OpError):
            apply_op(doc, SetEquationScaleOp(block_id="missing", scale=2))

    def test_scales_an_equation_inside_a_table_cell_and_inverts(self) -> None:
        doc = doc_of([table_with("t1", [equation_block("e1", eq("1"))])])
        r = apply_op(doc, SetEquationScaleOp(block_id="e1", scale=1.25))
        table = r.doc.blocks[0]
        assert isinstance(table, TableBlock)
        cell = table.rows[0].cells[0]
        scaled = cell.blocks[0]
        assert isinstance(scaled, EquationBlock)
        assert scaled.scale == 1.25
        # The table itself is path-cloned (revision bumped) so layout re-runs.
        assert table.revision == 1
        back = apply_op(r.doc, r.inverse).doc
        back_table = back.blocks[0]
        assert isinstance(back_table, TableBlock)
        back_eq = back_table.rows[0].cells[0].blocks[0]
        assert isinstance(back_eq, EquationBlock)
        assert back_eq.scale != 1.25


def cell_equation_of(doc: Document) -> EquationBlock:
    block = doc.blocks[0]
    assert isinstance(block, TableBlock)
    first = block.rows[0].cells[0].blocks[0]
    assert isinstance(first, EquationBlock)
    return first


class TestNestedEquations:
    def test_edits_an_equation_inside_a_table_cell_and_inverts(self) -> None:
        doc = doc_of([table_with("t1", [equation_block("e1", eq("1"))])])
        r = apply_op(doc, SetEquationOp(block_id="e1", equation=eq("2")))
        assert number_text(cell_equation_of(r.doc).equation) == "2"
        assert cell_equation_of(r.doc).revision == 1
        # The table itself is path-cloned (revision bumped) so layout re-runs.
        assert r.doc.blocks[0].revision == 1

        back = apply_op(r.doc, r.inverse).doc
        assert number_text(cell_equation_of(back).equation) == "1"

    def test_aligns_an_equation_inside_a_table_cell_and_inverts(self) -> None:
        doc = doc_of([table_with("t1", [para("p0"), equation_block("e1", eq("1"))])])
        r = apply_op(doc, SetEquationAlignOp(block_id="e1", align="left"))
        table = r.doc.blocks[0]
        assert isinstance(table, TableBlock)
        cell = table.rows[0].cells[0]
        aligned = cell.blocks[1]
        assert isinstance(aligned, EquationBlock)
        assert aligned.align == "left"
        # Sibling paragraph is untouched.
        assert cell.blocks[0].id == "p0"

        back = apply_op(r.doc, r.inverse).doc
        back_table = back.blocks[0]
        assert isinstance(back_table, TableBlock)
        back_eq = back_table.rows[0].cells[0].blocks[1]
        assert isinstance(back_eq, EquationBlock)
        assert back_eq.align == "center"

    def test_edits_an_equation_in_a_header_band_and_inverts(self) -> None:
        doc = doc_of([para("body0")], header=[equation_block("e1", eq("1"))])
        r = apply_op(doc, SetEquationOp(block_id="e1", equation=eq("2")))
        header = r.doc.section.header
        assert header is not None
        block = header[0]
        assert isinstance(block, EquationBlock)
        assert number_text(block.equation) == "2"
        # The body story is left alone.
        assert r.doc.blocks[0].id == "body0"

        back = apply_op(r.doc, r.inverse).doc
        back_header = back.section.header
        assert back_header is not None
        back_block = back_header[0]
        assert isinstance(back_block, EquationBlock)
        assert number_text(back_block.equation) == "1"

    def test_edits_an_equation_inside_a_table_cell_within_a_footer_band(self) -> None:
        doc = doc_of([para("body0")], footer=[table_with("ft", [equation_block("e1", eq("1"))])])
        r = apply_op(doc, SetEquationAlignOp(block_id="e1", align="right"))
        footer = r.doc.section.footer
        assert footer is not None
        table = footer[0]
        assert isinstance(table, TableBlock)
        ft_cell = table.rows[0].cells[0]
        aligned = ft_cell.blocks[0]
        assert isinstance(aligned, EquationBlock)
        assert aligned.align == "right"


class TestLocateEquationAndLocateBlock:
    def test_locates_a_body_top_level_equation(self) -> None:
        doc = doc_with(eq("1"))
        loc = locate_equation(doc, "e1")
        assert loc is not None
        assert loc.kind == "top"
        assert loc.where == "body"
        assert loc.index == 0

    def test_locates_an_equation_inside_a_table_cell_with_its_full_path(self) -> None:
        doc = doc_of([para("p0"), table_with("t1", [para("c0"), equation_block("e1", eq("1"))])])
        loc = locate_equation(doc, "e1")
        assert loc is not None
        assert loc.kind == "cell"
        assert loc.where == "body"
        assert (loc.bi, loc.ri, loc.ci, loc.ii) == (1, 0, 0, 1)

    def test_locates_an_equation_in_a_band(self) -> None:
        doc = doc_of([para("body0")], header=[para("h0"), equation_block("e1", eq("1"))])
        loc = locate_equation(doc, "e1")
        assert loc is not None
        assert loc.kind == "top"
        assert loc.where == "header"
        assert loc.index == 1

    def test_returns_none_for_non_equation_ids_and_respects_the_kind(self) -> None:
        doc = doc_of([table_with("t1", [equation_block("e1", eq("1"))])])
        assert locate_equation(doc, "missing") is None
        assert locate_equation(doc, "t1") is None  # a table, not an equation
        # The same locator finds the table when asked for that kind.
        loc = locate_block(doc, "t1", "table")
        assert loc is not None
        assert loc.kind == "top"
        assert loc.where == "body"
        assert loc.index == 0
