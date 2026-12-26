# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table > Data > Formula.

This suite pins the COMMAND layer, not the evaluator (the evaluator is
``tests/test_table_formula.py``): what the editor does with a formula once the caret is in a
cell.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from docx_fixture import simple_docx

from solidwriting.editor.commands import (
    formula_anchor,
    formula_table_cmd,
    formula_table_view,
    suggested_formula,
    update_field_cmd,
)
from solidwriting.editor.state import EditorState
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import (
    CharStyle,
    Document,
    FieldSpecFormula,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.field_eval import build_instruction, field_name, parse_field_spec
from solidwriting.model.fields import parse_field_instruction
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition, DocSelection

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.35,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = 0


def cell(text: str) -> TableCell:
    global _n
    _n += 1
    return TableCell(
        id=f"c{_n}",
        blocks=(
            Paragraph(
                id=f"p{_n}", revision=0, runs=(Run(text=text, style=CHAR),), style=PARA
            ),
        ),
    )


def grid(*rows: Sequence[str], col_spans: Sequence[int] | None = None) -> TableBlock:
    """A table whose FIRST row's cell 0 spans ``col_spans[0]`` columns when
    given - the HTML row model: ``colSpan`` widens, row 1 keeps plain cells."""
    global _n
    first = list(rows[0]) if rows else []
    if col_spans:
        # Rebuild row 0 so cell 0 carries the spans.
        _n += 1
        spanned = TableCell(
            id=f"c{_n}",
            col_span=col_spans[0],
            blocks=(
                Paragraph(
                    id=f"p{_n}",
                    revision=0,
                    runs=(Run(text=first[0], style=CHAR),),
                    style=PARA,
                ),
            ),
        )
        rest = [cell(t) for t in first[1:]]
        table_rows = (TableRow(cells=tuple([spanned, *rest])),) + tuple(
            TableRow(cells=tuple(cell(t) for t in row)) for row in rows[1:]
        )
        return TableBlock(id="t1", revision=0, rows=table_rows)
    table_rows = tuple(
        TableRow(cells=tuple(cell(t) for t in row)) for row in rows
    )
    return TableBlock(id="t1", revision=0, rows=table_rows)


def state_at(table: TableBlock, row: int, col: int, offset: int = 0) -> EditorState:
    """A collapsed text caret inside ``table``'s cell (row, col) - the state the
    command sees when the user has typed into a cell and pressed Formula."""
    para = table.rows[row].cells[col].blocks[0]
    assert isinstance(para, Paragraph)
    at = DocPosition(block_id=para.id, offset=offset)
    return EditorState(
        doc=Document(section=SECTION, blocks=(table,)),
        selection=DocSelection(anchor=at, focus=at),
    )


def state_in_paragraph(block_id: str) -> EditorState:
    para = Paragraph(
        id=block_id, revision=0, runs=(Run(text="Hello", style=CHAR),), style=PARA
    )
    at = DocPosition(block_id=block_id, offset=0)
    return EditorState(
        doc=Document(section=SECTION, blocks=(para,)),
        selection=DocSelection(anchor=at, focus=at),
    )


def run(state: EditorState, cmd: Any) -> tuple[EditorState, Any]:
    """Dispatch a command and apply its ops, returning the resulting state."""
    trn = cmd(state)
    if trn is None:
        return state, None
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return EditorState(doc=doc, selection=trn.selection_after), trn


def tables(doc: Document) -> TableBlock:
    return next(b for b in doc.blocks if isinstance(b, TableBlock))


def only_formula_id(doc: Document) -> str:
    found = [k for k, v in (doc.fields or {}).items() if isinstance(v.spec, FieldSpecFormula)]
    assert len(found) == 1, f"expected exactly one formula field, got {found}"
    return found[0]


def field_runs_text(doc: Document, fid: str) -> str:
    """Every run in the document tagged with ``fid`` - the field's result."""
    out: list[str] = []
    for row in tables(doc).rows:
        for c in row.cells:
            for b in c.blocks:
                if isinstance(b, Paragraph):
                    out.extend(r.text for r in b.runs if r.style.field_id == fid)
    return "".join(out)


def with_cell_text(table: TableBlock, row: int, col: int, text: str) -> TableBlock:
    """The same table with one cell's paragraph text replaced - how the cells
    change between an insert and a later Update Field."""
    rows = list(table.rows)
    cells = list(rows[row].cells)
    para = cells[col].blocks[0]
    assert isinstance(para, Paragraph)
    cells[col] = replace(
        cells[col],
        blocks=(replace(para, runs=(Run(text=text, style=CHAR),)),) + cells[col].blocks[1:],
    )
    rows[row] = replace(rows[row], cells=tuple(cells))
    return replace(table, rows=tuple(rows))


# ---------------------------------------------------------------------------
# Inserting


def test_a_formula_field_lands_at_the_caret_and_shows_the_sum() -> None:
    """puts a formula field at the caret showing the cells' sum"""
    state = state_at(grid(("5",), ("3",), ("",)), 2, 0)
    state, trn = run(state, formula_table_cmd("=SUM(ABOVE)"))
    assert trn is not None
    fid = only_formula_id(state.doc)
    def_ = state.doc.fields[fid]
    assert isinstance(def_.spec, FieldSpecFormula)
    assert def_.instruction == "=SUM(ABOVE)"
    assert def_.name == "=SUM(ABOVE)"
    assert field_runs_text(state.doc, fid) == "8"


def test_a_bare_sum_reads_above_when_a_number_is_above() -> None:
    """a bare `sum` takes ABOVE when a cell above holds a number"""
    state = state_at(grid(("5", "9"), ("1", "")), 1, 1)
    state, trn = run(state, formula_table_cmd("sum"))
    assert trn is not None
    fid = only_formula_id(state.doc)
    assert state.doc.fields[fid].instruction == "=SUM(ABOVE)"
    assert field_runs_text(state.doc, fid) == "9"


def test_a_bare_sum_reads_left_when_nothing_above_holds_a_number() -> None:
    """a bare `sum` takes LEFT when no cell above holds a number"""
    state = state_at(grid(("5", "x"), ("1", "")), 1, 1)
    state, trn = run(state, formula_table_cmd("sum"))
    assert trn is not None
    fid = only_formula_id(state.doc)
    assert state.doc.fields[fid].instruction == "=SUM(LEFT)"
    assert field_runs_text(state.doc, fid) == "1"


def test_the_instruction_is_stored_upper_case_with_one_leading_equals() -> None:
    """keeps the `\\#` picture as typed and upper-cases the formula"""
    state = state_at(grid(("5",), ("3",), ("",)), 2, 0)
    state, trn = run(state, formula_table_cmd(r'=sum(above) \# "0.00"'))
    assert trn is not None
    fid = only_formula_id(state.doc)
    assert state.doc.fields[fid].instruction == r'=SUM(ABOVE) \# "0.00"'
    assert field_runs_text(state.doc, fid) == "8.00"


def test_the_field_helpers_round_trip_the_formula() -> None:
    """build_instruction / field_name still agree with parse_field_spec"""
    parsed = parse_field_instruction(r'=sum(above) \# "0.00"')
    spec = parse_field_spec(parsed, CHAR)
    assert isinstance(spec, FieldSpecFormula)
    assert build_instruction(spec) == r'=SUM(ABOVE) \# "0.00"'
    assert field_name(spec) == "=SUM(ABOVE)"


def test_a_formula_that_does_not_evaluate_inserts_nothing() -> None:
    """a formula that does not evaluate is an error, not a half-written field"""
    state = state_at(grid(("5",), ("",)), 1, 0)
    state, trn = run(state, formula_table_cmd("=1/0"))
    assert trn is None
    assert not state.doc.fields or all(
        not isinstance(v.spec, FieldSpecFormula) for v in state.doc.fields.values()
    )


def test_a_formula_outside_a_table_is_a_no_op() -> None:
    """no table under the caret - nothing to read, nothing inserted"""
    state = state_in_paragraph("p1")
    assert formula_table_cmd("=SUM(ABOVE)")(state) is None
    assert formula_anchor(state.doc, DocPosition(block_id="p1", offset=0)) is None


# ---------------------------------------------------------------------------
# Merged cells


def test_a_merged_cell_is_addressed_by_its_grid_column() -> None:
    """the array -> grid map walks the cell's origin, not its array index"""
    table = grid(("L", "R"), ("1", ""), col_spans=(2,))
    # Row 0 cell 0 spans grid columns 0-1; cell 1 sits at grid column 2.
    view = formula_table_view(table)
    assert view.grid_col_of(0, 1) == 2
    assert view.at_grid(0, 1) == "L"
    anchor = formula_anchor(
        state_at(table, 0, 1).doc,
        DocPosition(block_id=table.rows[0].cells[1].blocks[0].id, offset=0),
    )
    assert anchor is not None
    assert (anchor.row, anchor.col, anchor.grid_col) == (0, 1, 2)


# ---------------------------------------------------------------------------
# Update Field (F9)


def test_update_field_re_reads_the_cells() -> None:
    """F9 recomputes from what the cells hold now"""
    state = state_at(grid(("5",), ("3",), ("",)), 2, 0)
    state, trn = run(state, formula_table_cmd("=SUM(ABOVE)"))
    assert trn is not None
    fid = only_formula_id(state.doc)
    assert field_runs_text(state.doc, fid) == "8"

    changed = replace(state.doc, blocks=(with_cell_text(tables(state.doc), 0, 0, "15"),))
    state2 = EditorState(doc=changed, selection=None)
    state2, trn2 = run(state2, update_field_cmd(fid))
    assert trn2 is not None
    assert field_runs_text(state2.doc, fid) == "18"


def test_update_field_keeps_the_result_when_the_cells_go_bad() -> None:
    """a formula that not evaluates leaves the field as it stands"""
    state = state_at(grid(("5",), ("",)), 1, 0)
    state, trn = run(state, formula_table_cmd("=A1"))
    assert trn is not None
    fid = only_formula_id(state.doc)
    assert field_runs_text(state.doc, fid) == "5"

    broken = replace(state.doc, blocks=(with_cell_text(tables(state.doc), 0, 0, "banana"),))
    state2 = EditorState(doc=broken, selection=None)
    assert update_field_cmd(fid)(state2) is None
    assert field_runs_text(state2.doc, fid) == "5"


# ---------------------------------------------------------------------------
# DOCX import


def fld(t: str) -> str:
    return f'<w:r><w:fldChar w:fldCharType="{t}"/></w:r>'


def instr(s: str) -> str:
    return f'<w:r><w:instrText xml:space="preserve">{s}</w:instrText></w:r>'


def txt(s: str) -> str:
    return f"<w:r><w:t>{s}</w:t></w:r>"


def test_an_imported_formula_field_keeps_its_result_and_gains_a_spec() -> None:
    """an imported `=SUM(ABOVE)` becomes a FORMULA field, not a custom one"""
    body = (
        f"<w:p>{fld('begin')}{instr(' =SUM(ABOVE) ')}{fld('separate')}"
        f"{txt('12')}{fld('end')}</w:p>"
    )
    doc = run_import(simple_docx(body)).doc
    fid = only_formula_id(doc)
    def_ = doc.fields[fid]
    assert def_.kind == "builtin"
    assert def_.instruction == " =SUM(ABOVE) "  # verbatim w:instrText
    assert def_.name == "=SUM(ABOVE)"
    assert isinstance(def_.spec, FieldSpecFormula)
    assert def_.spec.formula == "=SUM(ABOVE)"
    para = next(b for b in doc.blocks if isinstance(b, Paragraph))
    assert "".join(r.text for r in para.runs) == "12"  # OOXML's cached result
    assert para.runs[0].style.field_id == fid


# ---------------------------------------------------------------------------
# The dialog's opening text


def test_the_formula_suggestion_follows_the_numbers_next_to_the_cell() -> None:
    """The caret suggestion: SUM(ABOVE)
    when the cell ABOVE holds a number, SUM(LEFT) when only the one to the
    LEFT does, a bare ``=`` when neither does, and ``=`` outside a table."""
    above = grid(("5",), ("",))
    assert suggested_formula(state_at(above, 1, 0)) == "=SUM(ABOVE)"

    left = grid(("x",), ("5", ""))
    assert suggested_formula(state_at(left, 1, 1)) == "=SUM(LEFT)"

    # Text is not a number, so it never becomes the direction's reason.
    words = grid(("x",), ("",))
    assert suggested_formula(state_at(words, 1, 0)) == "="

    blank = grid(("", ""), ("", ""))
    assert suggested_formula(state_at(blank, 1, 1)) == "="

    # No table under the caret: nothing to read, nothing to suggest.
    assert suggested_formula(state_in_paragraph("p0")) == "="
