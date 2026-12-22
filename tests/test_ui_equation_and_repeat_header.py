# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors

"""Regression tests for equation tools and repeat-header UI actions."""

from __future__ import annotations

from typing import Any

from e2e_helpers import build as build
from PySide6.QtWidgets import QAbstractButton
from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow

from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    RowProps,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.ui.floating_toolbars import _table_actions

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
    indent_left_px=18,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)


def _cell(text: str, block_id: str) -> TableCell:
    return TableCell(
        id=f"c-{block_id}",
        blocks=(
            Paragraph(
                id=block_id,
                revision=0,
                runs=(Run(text=text, style=CHAR),),
                style=PARA,
            ),
        ),
    )


def _two_row_table() -> tuple[TableBlock, str]:
    return (
        TableBlock(
            id="t1",
            revision=0,
            rows=(
                TableRow(
                    cells=(_cell("head", "p-head"), _cell("head2", "p-head2")),
                    props=RowProps(repeat_header=True),
                ),
                TableRow(
                    cells=(_cell("body", "p-body"), _cell("body2", "p-body2")),
                ),
            ),
        ),
        "p-body",
    )


def _repeat_flag(table: TableBlock, row_index: int) -> bool:
    props = table.rows[row_index].props
    return bool(props is not None and props.repeat_header)


def _table_of(editor: Any) -> TableBlock:
    table = next(b for b in editor.runtime.doc.blocks if isinstance(b, TableBlock))
    return table


def test_ui_equation_tools_tab_reachable(build: Any) -> None:
    """Selecting a display equation reveals the contextual tab; align/remove work."""
    editor = build()
    editor.set_selection(
        DocSelection(anchor=DocPosition("p0", 0), focus=DocPosition("p0", 0))
    )
    equation = MathEquation(
        root=MathRow(children=(MathIdent(text="x"),)), display=True
    )
    editor._ribbon_ctl._apply_equation(equation)  # noqa: SLF001 - seam under test
    doc = editor.runtime.doc
    equation_id = next(b.id for b in doc.blocks if getattr(b, "kind", None) == "equation")
    editor.select_object(equation_id)
    editor._ribbon_ctl.sync_toolbar()
    assert editor.current_format().in_equation is True
    button = editor.ribbon.button("equation")
    assert button is not None and button.isHidden() is False
    assert editor._ribbon_ctl._active_equation_block_id() == equation_id  # noqa: SLF001

    editor._ribbon_ctl._align_equation("right")  # noqa: SLF001
    aligned = next(b for b in editor.runtime.doc.blocks if b.id == equation_id)
    assert aligned.align == "right"
    editor._ribbon_ctl._remove_equation()  # noqa: SLF001
    assert all(b.id != equation_id for b in editor.runtime.doc.blocks)


def test_ui_repeat_header_rows_uses_caret_row(build: Any) -> None:
    """Repeat-header toggle reads and flips the caret row, not row zero."""
    table, caret_para = _two_row_table()
    editor = build(doc=Document(section=SECTION, blocks=(table,)))
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(caret_para, 0),
            focus=DocPosition(caret_para, 0),
        )
    )
    panel = editor._ribbon_ctl.tabs_by_id["table"].panel  # noqa: SLF001
    button = next(
        b
        for b in panel.findChildren(QAbstractButton)
        if b.toolTip() == "Repeat header rows across page breaks"
    )
    button.click()
    table_after = _table_of(editor)
    assert _repeat_flag(table_after, 0) is True
    assert _repeat_flag(table_after, 1) is True

    editor.set_selection(
        DocSelection(
            anchor=DocPosition(caret_para, 0),
            focus=DocPosition(caret_para, 0),
        )
    )
    _table_actions(editor).repeat_header()
    table_after = _table_of(editor)
    assert _repeat_flag(table_after, 0) is True
    assert _repeat_flag(table_after, 1) is False
