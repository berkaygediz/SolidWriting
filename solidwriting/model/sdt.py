# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""
SDT membership is an ORDERED ANCESTRY PATH (outer→inner): inline controls put
their ids on ``CharStyle.sdt_path``, block-level controls on ``Block.sdt_path``.
Paths are immutable (always replaced) and never stored as ``()`` - use None.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from solidwriting.model.document import Block, CharStyle

__all__ = [
    "SdtType",
    "SdtListItem",
    "SdtSymbol",
    "SdtProps",
    "innermost_sdt_id",
    "block_innermost_sdt_id",
    "full_sdt_chain",
    "sdt_path_eq",
    "common_prefix_len",
    "in_sdt",
    "block_in_sdt",
    "norm_sdt_path",
    "push_sdt",
    "remove_sdt",
    "ancestry_through",
]

SdtType = Literal["richText", "plainText", "checkbox", "dropDown", "comboBox", "date"]


@dataclass(frozen=True, slots=True)
class SdtListItem:

    display: str
    value: str


@dataclass(frozen=True, slots=True)
class SdtSymbol:

    font: str
    # UPPER-CASE hex code point OOXML stores (e.g. "2612", "F0FE").
    val: str


@dataclass(frozen=True, slots=True)
class SdtProps:

    type: SdtType
    # Title shown on the control's tab (w:alias).
    alias: str | None = None
    # Machine-readable tag (w:tag).
    tag: str | None = None
    # Content is currently the gray placeholder - typing replaces it whole.
    placeholder: bool | None = None
    # Dropdown / combo box choices (w:listItem).
    list_items: tuple[SdtListItem, ...] | None = None
    # Date display format (w:date/@w:fullDate format, e.g. "M/d/yyyy").
    date_format: str | None = None
    # Checkbox state (w14:checkbox).
    checked: bool | None = None
    # Checkbox glyph shown when checked (w14:checkedState); absent = producer default.
    checked_symbol: SdtSymbol | None = None
    # Checkbox glyph shown when unchecked (w14:uncheckedState); absent = producer default.
    unchecked_symbol: SdtSymbol | None = None
    # w:lock="sdtContentLocked" - contents cannot be edited.
    lock_content: bool | None = None
    # w:lock="sdtLocked" - the control cannot be deleted.
    lock_control: bool | None = None
    # w:temporary - remove control wrapper once its contents are edited.
    temporary: bool | None = None
    # w:text/@w:multiLine - allow line breaks inside a plainText control.
    multi_line: bool | None = None


def innermost_sdt_id(style: CharStyle) -> str | None:
    path = style.sdt_path
    return path[-1] if path else None


def block_innermost_sdt_id(block: Block) -> str | None:
    path = block.sdt_path
    return path[-1] if path else None


def full_sdt_chain(block: Block | None, style: CharStyle) -> tuple[str, ...]:
    block_path: tuple[str, ...] = block.sdt_path if block is not None and block.sdt_path else ()
    inline_path: tuple[str, ...] = style.sdt_path or ()
    # Always a FRESH tuple (never aliases the input path).
    return (*block_path, *inline_path)


def sdt_path_eq(a: Sequence[str] | None, b: Sequence[str] | None) -> bool:
    path_a: tuple[str, ...] = tuple(a) if a else ()
    path_b: tuple[str, ...] = tuple(b) if b else ()
    return path_a == path_b


def common_prefix_len(a: Sequence[str], b: Sequence[str]) -> int:
    limit = min(len(a), len(b))
    index = 0
    while index < limit and a[index] == b[index]:
        index += 1
    return index


def in_sdt(style: CharStyle, id: str) -> bool:
    return style.sdt_path is not None and id in style.sdt_path


def block_in_sdt(block: Block, id: str) -> bool:
    return block.sdt_path is not None and id in block.sdt_path


def norm_sdt_path(path: Sequence[str] | None) -> tuple[str, ...] | None:
    if not path:
        return None
    return tuple([*path])


def push_sdt(path: Sequence[str] | None, id: str) -> tuple[str, ...]:
    if not path:
        return (id,)
    return (*path, id)


def remove_sdt(path: Sequence[str] | None, id: str) -> tuple[str, ...] | None:
    if path is None:
        return None
    remaining = tuple(x for x in path if x != id)
    return remaining if remaining else None


def ancestry_through(path: Sequence[str] | None, id: str) -> tuple[str, ...] | None:
    if path is None:
        return None
    try:
        index = list(path).index(id)
    except ValueError:
        return None
    return tuple(path[: index + 1])
