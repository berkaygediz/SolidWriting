# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Resolve a pointer location to an editable equation in the document."""

from __future__ import annotations

from dataclasses import dataclass

from unified_libs.math.math_ast import MathEquation

from solidwriting.input import PagePoint
from solidwriting.layout.geometry import hit_test_equation, inline_equation_at
from solidwriting.layout.layout_tree import LayoutTree
from solidwriting.model.document import Document, EquationBlock
from solidwriting.model.query import get_block_by_id
from solidwriting.model.text import block_by_id, style_of_char_at


@dataclass(frozen=True, slots=True)
class EquationEdit:
    """Target for editing a display block or inline equation.

    ``offset`` is the U+FFFC character index for an inline equation. ``None``
    identifies a display-equation block.
    """

    block_id: str
    equation: MathEquation
    offset: int | None = None


def equation_edit_at(
    tree: LayoutTree, doc: Document, point: PagePoint
) -> EquationEdit | None:
    """Return the equation at a page point, including equations in table cells."""
    if (
        not point.inside
        or point.page_index < 0
        or point.page_index >= len(tree.pages)
    ):
        return None

    hit = hit_test_equation(tree, point.page_index, point.x, point.y)
    if hit is not None:
        block = get_block_by_id(doc, hit.block_id)
        if isinstance(block, EquationBlock):
            return EquationEdit(block_id=block.id, equation=block.equation)
        return None

    inline = inline_equation_at(tree, point.page_index, point.x, point.y)
    if inline is None:
        return None
    paragraph = block_by_id(doc, inline.block_id)
    if paragraph is None:
        return None
    style = style_of_char_at(paragraph.runs, inline.start)
    if style is None or style.equation is None:
        return None
    return EquationEdit(
        block_id=inline.block_id,
        equation=style.equation,
        offset=inline.start,
    )
