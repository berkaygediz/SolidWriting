# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table style definitions and their application to cells."""

from __future__ import annotations

import weakref
from collections.abc import Iterable, Mapping, Set
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any, Final, Literal

from solidwriting.model.document import (
    CellBorders,
    CharStyle,
    Paragraph,
    ParaStyle,
    Run,
    TableCondOverrides,
)
from solidwriting.model.table_grid import build_table_grid, rebuild_rows
from solidwriting.model.versioned_dict import VersionedDict

if TYPE_CHECKING:
    from solidwriting.model.document import (
        Block,
        CellMargin,
        TableBlock,
        TableCell,
        TableRow,
    )
    from solidwriting.model.table_grid import GridSlot

__all__ = [
    "TableCond",
    "TableCondProps",
    "TableStyle",
    "CellCondFlags",
    "DirectCellFormatting",
    "TableContentDefaults",
    "WeakIdentityMap",
    "table_style_by_id",
    "resolve_table_style",
    "effective_cell_props",
    "active_cond_types",
    "cell_cond_flags",
    "DEFAULT_TBL_LOOK",
    "bake_table_style_rows",
    "TABLE_COND_LABELS",
]

TableCond = Literal[
    "wholeTable",
    "firstRow",
    "lastRow",
    "firstCol",
    "lastCol",
    "band1Horz",
    "band2Horz",
    "band1Vert",
    "band2Vert",
    "nwCell",
    "neCell",
    "swCell",
    "seCell",
]


@dataclass(frozen=True, slots=True)
class TableCondProps:

    # Partial<CharStyle>/<ParaStyle> content deltas - copy-on-construct; immutable.
    char: dict[str, Any] | None = None
    para: dict[str, Any] | None = None
    shading: str | None = None
    borders: CellBorders | None = None
    margin: CellMargin | None = None

    def __post_init__(self) -> None:
        if self.char is not None:
            object.__setattr__(self, "char", VersionedDict(self.char))
        if self.para is not None:
            object.__setattr__(self, "para", VersionedDict(self.para))


@dataclass(frozen=True, slots=True)
class TableStyle:

    id: str
    name: str
    # Per-condition formatting; `wholeTable` is the base. Copy-on-construct;
    # treat as immutable (keys are TableCond literals, values are frozen).
    conds: dict[TableCond, TableCondProps]
    based_on: str | None = None
    # Banding stripe sizes (rows/cols per stripe). Default 1.
    row_band_size: int | None = None
    col_band_size: int | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "conds", VersionedDict(self.conds))


@dataclass(frozen=True, slots=True)
class CellCondFlags:

    first_row: bool | None = None
    last_row: bool | None = None
    first_col: bool | None = None
    last_col: bool | None = None
    # Row band parity for banded rows (1 = band1Horz, 2 = band2Horz).
    row_band: Literal[1, 2] | None = None
    # Column band parity for banded cols.
    col_band: Literal[1, 2] | None = None


@dataclass(frozen=True, slots=True)
class DirectCellFormatting:

    shading: str | None = None
    # Explicit clear: resolves to no shading, beating a band fill.
    shading_cleared: bool | None = None
    borders: CellBorders | None = None
    margin: CellMargin | None = None


class WeakIdentityMap[V]:
    """
    Identity-keyed and weak: entries vanish when the key (a ``Run``/``Paragraph``,
    which carry ``weakref_slot``) is garbage-collected. Keys must be weakref-able.
    """

    __slots__ = ("_entries",)

    def __init__(self, items: Iterable[tuple[object, V]] = ()) -> None:
        self._entries: dict[int, tuple[weakref.ReferenceType[object], V]] = {}
        for obj, value in items:
            self.set(obj, value)

    def set(self, obj: object, value: V) -> None:
        oid = id(obj)

        def on_dead(dead: weakref.ReferenceType[object]) -> None:
            entry = self._entries.get(oid)
            if entry is not None and entry[0] is dead and dead() is None:
                del self._entries[oid]

        self._entries[oid] = (weakref.ref(obj, on_dead), value)

    def get(self, obj: object) -> V | None:
        entry = self._entries.get(id(obj))
        if entry is None or entry[0]() is not obj:
            return None
        return entry[1]


@dataclass(frozen=True, slots=True)
class TableContentDefaults:

    char: CharStyle
    para: ParaStyle
    # Per-object provenance: content run / paragraph → explicitly-set style keys.
    explicit_char: WeakIdentityMap[Set[str]] | None = None
    explicit_para: WeakIdentityMap[Set[str]] | None = None


def table_style_by_id(styles: Mapping[str, TableStyle], id: str) -> TableStyle | None:
    return styles.get(id)


def _merge_borders(base: CellBorders | None, add: CellBorders) -> CellBorders:
    b = base if base is not None else CellBorders()
    return CellBorders(
        top=add.top if add.top is not None else b.top,
        right=add.right if add.right is not None else b.right,
        bottom=add.bottom if add.bottom is not None else b.bottom,
        left=add.left if add.left is not None else b.left,
    )


def _merge_cond(base: TableCondProps, add: TableCondProps) -> TableCondProps:
    char = base.char
    if add.char is not None:
        char = {**(base.char or {}), **add.char}
    para = base.para
    if add.para is not None:
        para = {**(base.para or {}), **add.para}
    shading = add.shading if add.shading is not None else base.shading
    borders = _merge_borders(base.borders, add.borders) if add.borders is not None else base.borders
    margin = add.margin if add.margin is not None else base.margin
    return TableCondProps(char=char, para=para, shading=shading, borders=borders, margin=margin)


def resolve_table_style(
    styles: Mapping[str, TableStyle], id: str
) -> dict[TableCond, TableCondProps]:
    chain: list[TableStyle] = []
    seen: set[str] = set()
    current = styles.get(id)
    while current is not None and current.id not in seen:
        seen.add(current.id)
        chain.insert(0, current)
        current = styles.get(current.based_on) if current.based_on else None
    out: dict[TableCond, TableCondProps] = {}
    for s in chain:
        for cond, props in s.conds.items():
            out[cond] = _merge_cond(out.get(cond, TableCondProps()), props)
    return out


COND_ORDER: Final[tuple[TableCond, ...]] = (
    "wholeTable",
    "band1Horz",
    "band2Horz",
    "band1Vert",
    "band2Vert",
    "firstRow",
    "lastRow",
    "firstCol",
    "lastCol",
    "nwCell",
    "neCell",
    "swCell",
    "seCell",
)


def _cond_active(cond: TableCond, flags: CellCondFlags) -> bool:
    if cond == "wholeTable":
        return True
    if cond == "firstRow":
        return bool(flags.first_row)
    if cond == "lastRow":
        return bool(flags.last_row)
    if cond == "firstCol":
        return bool(flags.first_col)
    if cond == "lastCol":
        return bool(flags.last_col)
    if cond == "band1Horz":
        return flags.row_band == 1
    if cond == "band2Horz":
        return flags.row_band == 2
    if cond == "band1Vert":
        return flags.col_band == 1
    if cond == "band2Vert":
        return flags.col_band == 2
    if cond == "nwCell":
        return bool(flags.first_row) and bool(flags.first_col)
    if cond == "neCell":
        return bool(flags.first_row) and bool(flags.last_col)
    if cond == "swCell":
        return bool(flags.last_row) and bool(flags.first_col)
    if cond == "seCell":
        return bool(flags.last_row) and bool(flags.last_col)
    return False


def active_cond_types(flags: CellCondFlags) -> tuple[TableCond, ...]:
    """
    The conditional bands effective for one cell, in ``COND_ORDER`` - which is
    also the merge order (later conds override the edges earlier ones set).
    Used for both the model props and the raw IR border cascade.
    """
    return tuple(cond for cond in COND_ORDER if _cond_active(cond, flags))


def effective_cell_props(
    resolved: Mapping[TableCond, TableCondProps],
    flags: CellCondFlags,
    direct: DirectCellFormatting | None = None,
) -> TableCondProps:
    out = TableCondProps()
    for cond in active_cond_types(flags):
        props = resolved.get(cond)
        if props is not None:
            out = _merge_cond(out, props)
    if direct is not None:
        # A direct cell fill wins over the bands; a direct clear beats
        # a band fill too, resolving to no shading.
        if direct.shading_cleared:
            out = replace(out, shading=None)
        elif direct.shading is not None:
            out = replace(out, shading=direct.shading)
        if direct.borders is not None:
            out = replace(out, borders=_merge_borders(out.borders, direct.borders))
        if direct.margin is not None:
            out = replace(out, margin=direct.margin)
    return out


def cell_cond_flags(
    row: int,
    col: int,
    row_count: int,
    col_count: int,
    *,
    first_row: bool = False,
    last_row: bool = False,
    first_col: bool = False,
    last_col: bool = False,
    band_rows: bool = False,
    band_cols: bool = False,
    row_band_size: int = 1,
    col_band_size: int = 1,
) -> CellCondFlags:
    is_first_row = first_row and row == 0
    is_last_row = last_row and row == row_count - 1
    is_first_col = first_col and col == 0
    is_last_col = last_col and col == col_count - 1
    values: dict[str, Any] = {}
    if is_first_row:
        values["first_row"] = True
    if is_last_row:
        values["last_row"] = True
    if is_first_col:
        values["first_col"] = True
    if is_last_col:
        values["last_col"] = True
    # Banding applies to the "body" rows/cols (excluding header/total/first/last).
    if band_rows and not is_first_row and not is_last_row:
        header_offset = 1 if first_row else 0
        band = (row - header_offset) // max(1, row_band_size)
        values["row_band"] = 1 if band % 2 == 0 else 2
    if band_cols and not is_first_col and not is_last_col:
        col_offset = 1 if first_col else 0
        band = (col - col_offset) // max(1, col_band_size)
        values["col_band"] = 1 if band % 2 == 0 else 2
    return CellCondFlags(**values)


DEFAULT_TBL_LOOK: Final[TableCondOverrides] = TableCondOverrides(
    first_row=True, band_rows=True
)

def _apply_band_props[ContentT: CharStyle | ParaStyle](
    current: ContentT,
    patch: Mapping[str, Any],
    defaults: CharStyle | ParaStyle,
    explicit: Set[str] | None,
) -> ContentT:
    """
    "Explicitly set" is `explicit` (builder provenance); for fields with no
    provenance, value-equality with `defaults` is the fallback. The provenance
    set is what lets an explicit value that HAPPENS to equal the default survive
    a conflicting band.
    """
    updates: dict[str, Any] = {}
    for key, value in patch.items():
        # Author explicitly set this field - keep it, even if it equals the default.
        if explicit is not None and key in explicit:
            continue
        if value is None:
            continue
        current_value = getattr(current, key, None)
        if current_value is None or current_value == getattr(defaults, key, None):
            updates[key] = value
    if not updates:
        return current
    return replace(current, **updates)


def _has_any_border(borders: CellBorders) -> bool:
    edges = (borders.top, borders.right, borders.bottom, borders.left)
    return any(edge is not None for edge in edges)


def bake_table_style_rows(
    table: TableBlock,
    style: TableStyle,
    styles: Mapping[str, TableStyle],
    overrides: TableCondOverrides,
    content_defaults: TableContentDefaults | None = None,
) -> tuple[TableRow, ...]:
    resolved = resolve_table_style(styles, style.id)
    grid = build_table_grid(table)

    def _map_cell(cell: TableCell, slot: GridSlot) -> TableCell:
        flags = cell_cond_flags(
            slot.origin_row,
            slot.origin_col,
            grid.rows,
            grid.cols,
            first_row=bool(overrides.first_row),
            last_row=bool(overrides.last_row),
            first_col=bool(overrides.first_col),
            last_col=bool(overrides.last_col),
            band_rows=bool(overrides.band_rows),
            band_cols=bool(overrides.band_cols),
            row_band_size=style.row_band_size if style.row_band_size is not None else 1,
            col_band_size=style.col_band_size if style.col_band_size is not None else 1,
        )
        props = effective_cell_props(resolved, flags)
        blocks: tuple[Block, ...] = cell.blocks
        if content_defaults is not None and (
            props.char is not None or props.para is not None
        ):
            mapped: list[Block] = []
            for block in blocks:
                if isinstance(block, Paragraph):
                    new_style = block.style
                    if props.para is not None:
                        explicit_para = (
                            content_defaults.explicit_para.get(block)
                            if content_defaults.explicit_para is not None
                            else None
                        )
                        new_style = _apply_band_props(
                            block.style, props.para, content_defaults.para, explicit_para
                        )
                    new_runs = block.runs
                    if props.char is not None:
                        runs: list[Run] = []
                        for run in block.runs:
                            explicit_char = (
                                content_defaults.explicit_char.get(run)
                                if content_defaults.explicit_char is not None
                                else None
                            )
                            runs.append(
                                Run(
                                    text=run.text,
                                    style=_apply_band_props(
                                        run.style,
                                        props.char,
                                        content_defaults.char,
                                        explicit_char,
                                    ),
                                )
                            )
                        new_runs = tuple(runs)
                    mapped.append(replace(block, style=new_style, runs=new_runs))
                else:
                    mapped.append(block)
            blocks = tuple(mapped)
        shading = props.shading
        borders = None
        if props.borders is not None and _has_any_border(props.borders):
            borders = props.borders
        # Applying a table style replaces the cell's direct shading/borders/margin
        # (like OOXML) - including a prior explicit clear: drop it.
        return replace(
            cell,
            shading=shading,
            borders=borders,
            margin=props.margin,
            shading_cleared=None,
            blocks=blocks,
        )

    return rebuild_rows(grid, _map_cell)


TABLE_COND_LABELS: Final[dict[TableCond, str]] = {
    "wholeTable": "Whole table",
    "firstRow": "Header row",
    "lastRow": "Total row",
    "firstCol": "First column",
    "lastCol": "Last column",
    "band1Horz": "Banded rows (odd)",
    "band2Horz": "Banded rows (even)",
    "band1Vert": "Banded columns (odd)",
    "band2Vert": "Banded columns (even)",
    "nwCell": "Top-left cell",
    "neCell": "Top-right cell",
    "swCell": "Bottom-left cell",
    "seCell": "Bottom-right cell",
}
