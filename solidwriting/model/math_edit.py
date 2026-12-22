# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Direct text editing helpers for the immutable math syntax tree."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from unified_libs.math.math_ast import (
    MathEquation,
    MathFenced,
    MathFrac,
    MathIdent,
    MathLimit,
    MathMatrix,
    MathNary,
    MathNode,
    MathNumber,
    MathOperator,
    MathRadical,
    MathRow,
    MathScript,
    MathSpace,
    MathText,
    MathUnknown,
    math_slots,
)

__all__ = [
    "MathEditCursor",
    "MathEditResult",
    "delete_math_text",
    "insert_math_text",
]


@dataclass(frozen=True, slots=True)
class MathEditCursor:
    """An insertion point addressed by math-tree path and leaf text offset."""

    path: tuple[int, ...]
    offset: int


@dataclass(frozen=True, slots=True)
class MathEditResult:
    """The changed equation and the insertion point after the edit."""

    equation: MathEquation
    cursor: MathEditCursor


EditCallback = Callable[[MathNode, int], tuple[MathNode, int] | None]


def insert_math_text(
    equation: MathEquation, cursor: MathEditCursor, text: str
) -> MathEditResult | None:
    """Insert text into an equation leaf without changing its node kind."""
    if not text:
        return None
    result = _edit_at(
        equation,
        cursor,
        _InsertCallback(text),
    )
    if result is None:
        return None
    updated, new_cursor = result
    return MathEditResult(updated, new_cursor)


def delete_math_text(
    equation: MathEquation, cursor: MathEditCursor, *, backward: bool
) -> MathEditResult | None:
    """Delete one Python character before or after an equation insertion point."""
    result = _edit_at(
        equation,
        cursor,
        lambda node, offset: _delete_from(node, offset, backward),
    )
    if result is None:
        return None
    updated, new_cursor = result
    return MathEditResult(updated, new_cursor)


def _edit_at(
    equation: MathEquation,
    cursor: MathEditCursor,
    edit: EditCallback,
) -> tuple[MathEquation, MathEditCursor] | None:
    if not cursor.path:
        root = equation.root
        if root.children:
            return None
        changed = _perform_edit(root, cursor.offset, edit)
        if changed is None:
            return None
        node, new_offset = changed
        if isinstance(node, MathRow):
            return replace(equation, root=node), MathEditCursor((), new_offset)
        return (
            replace(equation, root=replace(root, children=(node,))),
            MathEditCursor((0,), new_offset),
        )

    root_slot = cursor.path[0]
    if not 0 <= root_slot < len(equation.root.children):
        return None
    root_child = equation.root.children[root_slot]
    changed = _update_node(root_child, cursor.path[1:], cursor.offset, edit)
    if changed is None:
        return None
    updated_child, new_offset = changed
    children = list(equation.root.children)
    children[root_slot] = updated_child
    return (
        replace(equation, root=replace(equation.root, children=tuple(children))),
        MathEditCursor(cursor.path, new_offset),
    )


def _update_node(
    node: MathNode, path: tuple[int, ...], offset: int, edit: EditCallback
) -> tuple[MathNode, int] | None:
    if not path:
        return _perform_edit(node, offset, edit)
    slots = math_slots(node)
    slot_index = path[0]
    if not 0 <= slot_index < len(slots):
        return None
    changed = _update_node(slots[slot_index], path[1:], offset, edit)
    if changed is None:
        return None
    child, new_offset = changed
    parent = _replace_slot(node, slot_index, child)
    return (parent, new_offset) if parent is not None else None


def _perform_edit(
    node: MathNode, offset: int, edit: EditCallback
) -> tuple[MathNode, int] | None:
    if isinstance(node, (MathIdent, MathNumber, MathOperator, MathText)):
        text = node.text
        offset = min(max(offset, 0), len(text))
        return edit(node, offset)
    if isinstance(node, MathNary):
        offset = min(max(offset, 0), len(node.op))
        return edit(node, offset)
    if isinstance(node, MathRow) and not node.children:
        if isinstance(edit, _InsertCallback):
            created = MathIdent(text=edit.text)
            return created, len(edit.text)
    if isinstance(node, (MathSpace, MathUnknown)) and isinstance(edit, _InsertCallback):
        created = MathIdent(text=edit.text)
        return created, len(edit.text)
    return None


class _InsertCallback:
    """Internal callable class would identify insertion into an empty slot."""

    def __init__(self, text: str) -> None:
        self.text = text

    def __call__(
        self, node: MathNode, offset: int
    ) -> tuple[MathNode, int] | None:
        return _insert_into(node, offset, self.text)


def _insert_into(
    node: MathNode, offset: int, text: str
) -> tuple[MathNode, int] | None:
    if isinstance(node, (MathIdent, MathNumber, MathOperator, MathText)):
        updated = replace(node, text=node.text[:offset] + text + node.text[offset:])
        return updated, offset + len(text)
    if isinstance(node, MathNary):
        updated_nary: MathNode = replace(
            node, op=node.op[:offset] + text + node.op[offset:]
        )
        return updated_nary, offset + len(text)
    return None


def _delete_from(
    node: MathNode, offset: int, backward: bool
) -> tuple[MathNode, int] | None:
    if isinstance(node, (MathIdent, MathNumber, MathOperator, MathText)):
        text = node.text
        if backward:
            if offset == 0:
                return None
            start, end, new_offset = offset - 1, offset, offset - 1
        else:
            if offset >= len(text):
                return None
            start, end, new_offset = offset, offset + 1, offset
        return replace(node, text=text[:start] + text[end:]), new_offset
    if isinstance(node, MathNary):
        if backward:
            if offset == 0:
                return None
            start, end, new_offset = offset - 1, offset, offset - 1
        else:
            if offset >= len(node.op):
                return None
            start, end, new_offset = offset, offset + 1, offset
        return replace(node, op=node.op[:start] + node.op[end:]), new_offset
    return None


def _replace_slot(parent: MathNode, index: int, child: MathNode) -> MathNode | None:
    match parent:
        case MathRow():
            return replace(
                parent,
                children=tuple(
                    child if i == index else node
                    for i, node in enumerate(parent.children)
                ),
            )
        case MathMatrix():
            cells = list(cell for row in parent.rows for cell in row)
            if not 0 <= index < len(cells):
                return None
            cells[index] = child
            cursor = 0
            rows: list[tuple[MathNode, ...]] = []
            for row in parent.rows:
                rows.append(tuple(cells[cursor : cursor + len(row)]))
                cursor += len(row)
            return replace(parent, rows=tuple(rows))
        case _:
            slots = math_slots(parent)
            if not 0 <= index < len(slots):
                return None
            replaced_slots = tuple(
                child if i == index else node for i, node in enumerate(slots)
            )
            match parent:
                case MathFrac():
                    return replace(
                        parent, num=replaced_slots[0], den=replaced_slots[1]
                    )
                case MathScript():
                    cursor = 1
                    sub = parent.sub
                    sup = parent.sup
                    if sub is not None:
                        sub = replaced_slots[cursor]
                        cursor += 1
                    if sup is not None:
                        sup = replaced_slots[cursor]
                    return replace(
                        parent,
                        base=replaced_slots[0],
                        sub=sub,
                        sup=sup,
                    )
                case MathRadical():
                    return replace(
                        parent,
                        radicand=replaced_slots[0],
                        index=replaced_slots[1] if parent.index is not None else None,
                    )
                case MathFenced():
                    return replace(parent, child=replaced_slots[0])
                case MathLimit():
                    cursor = 1
                    under = parent.under
                    over = parent.over
                    if under is not None:
                        under = replaced_slots[cursor]
                        cursor += 1
                    if over is not None:
                        over = replaced_slots[cursor]
                    return replace(
                        parent,
                        base=replaced_slots[0],
                        under=under,
                        over=over,
                    )
                case MathNary():
                    cursor = 0
                    sub = parent.sub
                    sup = parent.sup
                    if sub is not None:
                        sub = replaced_slots[cursor]
                        cursor += 1
                    if sup is not None:
                        sup = replaced_slots[cursor]
                        cursor += 1
                    return replace(
                        parent, sub=sub, sup=sup, body=replaced_slots[cursor]
                    )
                case _:
                    return None
