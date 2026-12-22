# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
from __future__ import annotations

from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow

from solidwriting.model.math_edit import (
    MathEditCursor,
    delete_math_text,
    insert_math_text,
)


def test_insert_math_text_updates_leaf_and_cursor() -> None:
    equation = MathEquation(
        root=MathRow(children=(MathIdent(text="xy"),)), display=True
    )

    result = insert_math_text(equation, MathEditCursor((0,), 1), "z")

    assert result is not None
    assert result.equation.root.children == (MathIdent(text="xzy"),)
    assert result.cursor == MathEditCursor((0,), 2)
    assert equation.root.children == (MathIdent(text="xy"),)


def test_delete_math_text_removes_adjacent_character() -> None:
    equation = MathEquation(
        root=MathRow(children=(MathIdent(text="xyz"),)), display=False
    )

    result = delete_math_text(equation, MathEditCursor((0,), 2), backward=True)

    assert result is not None
    assert result.equation.root.children == (MathIdent(text="xz"),)
    assert result.cursor == MathEditCursor((0,), 1)


def test_insert_math_text_replaces_empty_math_slot() -> None:
    equation = MathEquation(root=MathRow(children=()), display=True)

    result = insert_math_text(equation, MathEditCursor((), 0), "x")

    assert result is not None
    assert result.equation.root.children == (MathIdent(text="x"),)
    assert result.cursor == MathEditCursor((0,), 1)
