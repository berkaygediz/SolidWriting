# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
from __future__ import annotations

from dataclasses import replace
from typing import Any

from e2e_helpers import build as build  # noqa: F401 - fixture re-export
from e2e_helpers import char_key, doc_of, send
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow

from solidwriting.editor.commands import insert_inline_equation
from solidwriting.layout.geometry import CaretRect, object_rect
from solidwriting.model.document import EquationBlock, Paragraph
from solidwriting.model.ops import locate_equation
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.text import style_of_char_at, text_of_runs


def _mouse(
    kind: QEvent.Type,
    x: float,
    y: float,
    *,
    button: Qt.MouseButton = Qt.MouseButton.NoButton,
    buttons: Qt.MouseButton = Qt.MouseButton.NoButton,
) -> QMouseEvent:
    point = QPointF(x, y)
    return QMouseEvent(
        kind, point, point, button, buttons, Qt.KeyboardModifier.NoModifier
    )


def _double_click(editor: Any, x: float, y: float) -> None:
    send(
        editor,
        _mouse(
            QEvent.Type.MouseButtonPress,
            x,
            y,
            button=Qt.MouseButton.LeftButton,
            buttons=Qt.MouseButton.LeftButton,
        ),
    )
    send(
        editor,
        _mouse(QEvent.Type.MouseButtonRelease, x, y, button=Qt.MouseButton.LeftButton),
    )
    assert editor._math_edit_session is None
    send(
        editor,
        _mouse(
            QEvent.Type.MouseButtonDblClick,
            x,
            y,
            button=Qt.MouseButton.LeftButton,
            buttons=Qt.MouseButton.LeftButton,
        ),
    )
    send(
        editor,
        _mouse(QEvent.Type.MouseButtonRelease, x, y, button=Qt.MouseButton.LeftButton),
    )


def _client_point(editor: Any, page_index: int, x: float, y: float) -> tuple[float, float]:
    point = editor.view.layer.caret_to_container(
        CaretRect(page_index=page_index, x=x, y=y, height=1.0)
    )
    assert point is not None
    return point


def _equation() -> MathEquation:
    return MathEquation(
        root=MathRow(children=(MathIdent(text="x"),)), display=True
    )


def test_equation_double_click_enters_internal_math_caret_and_edits_undoably(
    build: Any,
) -> None:
    equation = _equation()
    block = EquationBlock(id="equation-direct-edit", revision=0, equation=equation)
    base = doc_of("A display equation:")
    editor = build(doc=replace(base, blocks=(*base.blocks, block)))

    rect = object_rect(editor.tree, block.id)
    assert rect is not None
    x, y = _client_point(
        editor,
        rect.page_index,
        rect.x + rect.width / 2,
        rect.y + rect.height / 2,
    )
    _double_click(editor, x, y)

    session = editor._math_edit_session
    assert session is not None
    assert session.block_id == block.id
    assert editor.view.layer._caret is not None
    assert editor._ribbon_ctl is not None
    assert editor._ribbon_ctl._equation_dlg is None

    send(editor, char_key("z"))

    changed = locate_equation(editor.runtime.doc, block.id)
    assert changed is not None
    changed_atom = changed.block.equation.root.children[0]
    assert isinstance(changed_atom, MathIdent)
    assert sorted(changed_atom.text) == ["x", "z"]
    assert editor._math_edit_session is not None

    editor.runtime.undo()

    restored = locate_equation(editor.runtime.doc, block.id)
    assert restored is not None
    assert restored.block.equation == equation


def test_inline_equation_double_click_enters_internal_math_caret_and_edits_undoably(
    build: Any,
) -> None:
    equation = replace(_equation(), display=False)
    editor = build(doc=doc_of("hello world"))
    editor.set_selection(
        DocSelection(
            anchor=DocPosition(block_id="p0", offset=5),
            focus=DocPosition(block_id="p0", offset=5),
        )
    )
    editor.runtime.dispatch(insert_inline_equation(equation))

    paragraph = editor.runtime.doc.blocks[0]
    assert isinstance(paragraph, Paragraph)
    text = text_of_runs(paragraph.runs)
    offset = text.index("\uFFFC")
    placed = next(
        block
        for page in editor.tree.pages
        for block in page.blocks
        if block.block_id == paragraph.id
    )
    fragment = next(
        fragment
        for line in placed.lines
        for fragment in line.fragments
        if fragment.equation is not None
    )
    page_index = next(
        index
        for index, page in enumerate(editor.tree.pages)
        if any(block.block_id == paragraph.id for block in page.blocks)
    )
    x, y = _client_point(
        editor,
        page_index,
        placed.x + fragment.x + fragment.width / 2,
        placed.y + next(
            line.y + line.height / 2
            for line in placed.lines
            if fragment in line.fragments
        ),
    )
    _double_click(editor, x, y)

    session = editor._math_edit_session
    assert session is not None
    assert session.block_id == paragraph.id
    assert session.inline_offset == offset
    assert editor.view.layer._caret is not None
    assert editor._ribbon_ctl is not None
    assert editor._ribbon_ctl._equation_dlg is None

    send(editor, char_key("z"))

    updated_paragraph = editor.runtime.doc.blocks[0]
    assert isinstance(updated_paragraph, Paragraph)
    updated_text = text_of_runs(updated_paragraph.runs)
    updated_offset = updated_text.index("\uFFFC")
    updated_style = style_of_char_at(updated_paragraph.runs, updated_offset)
    assert updated_style is not None and updated_style.equation is not None
    updated_atom = updated_style.equation.root.children[0]
    assert isinstance(updated_atom, MathIdent)
    assert sorted(updated_atom.text) == ["x", "z"]

    editor.runtime.undo()

    restored_paragraph = editor.runtime.doc.blocks[0]
    assert isinstance(restored_paragraph, Paragraph)
    restored_text = text_of_runs(restored_paragraph.runs)
    restored_offset = restored_text.index("\uFFFC")
    restored_style = style_of_char_at(restored_paragraph.runs, restored_offset)
    assert restored_style is not None
    assert restored_style.equation == equation
