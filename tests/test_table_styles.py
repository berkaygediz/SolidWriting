# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for table styles."""

from __future__ import annotations

import gc
from dataclasses import replace

from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    CellMargin,
    Paragraph,
    Run,
    TableBlock,
    TableCell,
    TableCondOverrides,
    TableRow,
)
from solidwriting.model.table_styles import (
    DirectCellFormatting,
    TableCondProps,
    TableContentDefaults,
    TableStyle,
    WeakIdentityMap,
    bake_table_style_rows,
    cell_cond_flags,
    effective_cell_props,
    resolve_table_style,
)

_STYLE = TableStyle(
    id="Grid",
    name="Grid",
    row_band_size=1,
    conds={
        "wholeTable": TableCondProps(
            shading="#ffffff",
            borders=CellBorders(top=CellBorder(color="#000", width_px=1.0)),
        ),
        "firstRow": TableCondProps(shading="#4472c4", char={"bold": True}),
        "band1Horz": TableCondProps(shading="#d9e2f3"),
    },
)
_STYLES = {"Grid": _STYLE}


class TestResolveTableStyle:
    def test_collapses_based_on_chain_child_overriding_per_condition(self) -> None:
        base = TableStyle(
            id="Base",
            name="Base",
            conds={
                "wholeTable": TableCondProps(
                    shading="#eeeeee",
                    margin=CellMargin(top=2.0, right=2.0, bottom=2.0, left=2.0),
                )
            },
        )
        child = TableStyle(
            id="Child",
            name="Child",
            based_on="Base",
            conds={"wholeTable": TableCondProps(shading="#ffffff")},
        )
        r = resolve_table_style({"Base": base, "Child": child}, "Child")
        assert r["wholeTable"].shading == "#ffffff"  # child overrides
        assert r["wholeTable"].margin == CellMargin(  # inherited
            top=2.0, right=2.0, bottom=2.0, left=2.0
        )

    def test_is_cycle_guarded(self) -> None:
        a = TableStyle(id="A", name="A", based_on="B", conds={})
        b = TableStyle(id="B", name="B", based_on="A", conds={})
        assert resolve_table_style({"A": a, "B": b}, "A") == {}


class TestEffectiveCellPropsPrecedence:
    def test_first_row_overrides_whole_table_and_banding(self) -> None:
        resolved = resolve_table_style(_STYLES, "Grid")
        flags = cell_cond_flags(0, 0, 4, 3, first_row=True, band_rows=True)
        props = effective_cell_props(resolved, flags)
        assert props.shading == "#4472c4"
        assert props.char is not None
        assert props.char["bold"] is True

    def test_banded_body_row_gets_band1_and_whole_table_border_survives(self) -> None:
        resolved = resolve_table_style(_STYLES, "Grid")
        # Row 1 is the first body row (header at row 0) → band1.
        flags = cell_cond_flags(1, 0, 4, 3, first_row=True, band_rows=True)
        assert flags.row_band == 1
        props = effective_cell_props(resolved, flags)
        assert props.shading == "#d9e2f3"
        # wholeTable border merged through
        assert props.borders is not None and props.borders.top is not None

    def test_direct_cell_formatting_wins_last(self) -> None:
        resolved = resolve_table_style(_STYLES, "Grid")
        flags = cell_cond_flags(0, 0, 4, 3, first_row=True)
        props = effective_cell_props(
            resolved, flags, DirectCellFormatting(shading="#ff0000")
        )
        assert props.shading == "#ff0000"


# --- bakeTableStyleRows content provenance ----------------------------

# A header band that recolors first-row text white - conflicts with a cell whose
# run was explicitly set back to the default color.
_BAND = TableStyle(
    id="Hdr",
    name="Hdr",
    conds={"firstRow": TableCondProps(char={"color": "#ffffff"})},
)
_ALIGN_BAND = TableStyle(
    id="Align",
    name="Align",
    conds={"firstRow": TableCondProps(para={"align": "center"})},
)


def _header_table() -> tuple[TableBlock, Run]:
    run = Run(text="H", style=DEFAULT_CHAR_STYLE)  # colour equals the default
    para = Paragraph(id="p", revision=0, runs=(run,), style=DEFAULT_PARA_STYLE)
    table = TableBlock(
        id="t",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c", blocks=(para,)),)),),
    )
    return table, run


def _baked_run(rows: tuple[TableRow, ...]) -> Run:
    block = rows[0].cells[0].blocks[0]
    assert isinstance(block, Paragraph)
    return block.runs[0]


def _baked_align(rows: tuple[TableRow, ...]) -> str | None:
    block = rows[0].cells[0].blocks[0]
    assert isinstance(block, Paragraph)
    return block.style.align


class TestBakeTableStyleRowsContentProvenance:
    def test_preserves_explicit_value_equal_to_default_against_band(self) -> None:
        table, run = _header_table()
        explicit_char = WeakIdentityMap()
        explicit_char.set(run, {"color"})
        rows = bake_table_style_rows(
            table,
            _BAND,
            {"Hdr": _BAND},
            TableCondOverrides(first_row=True),
            TableContentDefaults(
                char=DEFAULT_CHAR_STYLE,
                para=DEFAULT_PARA_STYLE,
                explicit_char=explicit_char,
            ),
        )
        # The author pinned the default color explicitly, so the band must NOT win.
        assert _baked_run(rows).style.color == DEFAULT_CHAR_STYLE.color

    def test_lets_genuinely_default_content_pick_up_the_band(self) -> None:
        table, _run = _header_table()  # same default color, no provenance recorded
        rows = bake_table_style_rows(
            table,
            _BAND,
            {"Hdr": _BAND},
            TableCondOverrides(first_row=True),
            TableContentDefaults(
                char=DEFAULT_CHAR_STYLE,
                para=DEFAULT_PARA_STYLE,
                explicit_char=WeakIdentityMap(),
            ),
        )
        assert _baked_run(rows).style.color == "#ffffff"

    def test_preserves_explicit_para_align_equal_to_default_against_band(self) -> None:
        table, _run = _header_table()
        para = table.rows[0].cells[0].blocks[0]  # alignment equals the default ("left")
        explicit_para = WeakIdentityMap()
        explicit_para.set(para, {"align"})
        rows = bake_table_style_rows(
            table,
            _ALIGN_BAND,
            {"Align": _ALIGN_BAND},
            TableCondOverrides(first_row=True),
            TableContentDefaults(
                char=DEFAULT_CHAR_STYLE,
                para=DEFAULT_PARA_STYLE,
                explicit_para=explicit_para,
            ),
        )
        assert _baked_align(rows) == DEFAULT_PARA_STYLE.align

    def test_lets_genuinely_default_para_align_pick_up_the_band(self) -> None:
        table, _run = _header_table()  # alignment equals the default, no provenance recorded
        rows = bake_table_style_rows(
            table,
            _ALIGN_BAND,
            {"Align": _ALIGN_BAND},
            TableCondOverrides(first_row=True),
            TableContentDefaults(
                char=DEFAULT_CHAR_STYLE,
                para=DEFAULT_PARA_STYLE,
                explicit_para=WeakIdentityMap(),
            ),
        )
        assert _baked_align(rows) == "center"


class TestCellCondFlagsBanding:
    def test_alternates_band1_band2_across_body_rows_excluding_header(self) -> None:
        opts = {"first_row": True, "band_rows": True}
        assert cell_cond_flags(0, 0, 5, 2, **opts).row_band is None  # header
        assert cell_cond_flags(1, 0, 5, 2, **opts).row_band == 1
        assert cell_cond_flags(2, 0, 5, 2, **opts).row_band == 2
        assert cell_cond_flags(3, 0, 5, 2, **opts).row_band == 1


class TestWeakIdentityMap:
    def test_identity_keyed_not_value_keyed(self) -> None:

        r1 = Run(text="a", style=DEFAULT_CHAR_STYLE)
        r2 = Run(text="a", style=DEFAULT_CHAR_STYLE)
        m: WeakIdentityMap[set[str]] = WeakIdentityMap()
        m.set(r1, {"color"})
        assert m.get(r1) == {"color"}
        assert m.get(r2) is None

    def test_entries_drop_when_key_is_collected(self) -> None:
        m: WeakIdentityMap[set[str]] = WeakIdentityMap()
        run = Run(text="a", style=DEFAULT_CHAR_STYLE)
        m.set(run, {"color"})
        assert m.get(run) == {"color"}
        del run
        gc.collect()
        assert m._entries == {}


class TestCopyOnConstruct:
    def test_table_style_conds_dict_is_copied(self) -> None:
        conds = {"wholeTable": TableCondProps(shading="#fff")}
        style = TableStyle(id="S", name="S", conds=conds)  # type: ignore[arg-type]
        assert style.conds is not conds
        assert style.conds == conds


def test_table_style_replaced_rows_rebuild_structure() -> None:
    """Smoke check: bake returns fresh frozen rows and leaves the input alone."""
    table, _run = _header_table()
    before = table.rows
    rows = bake_table_style_rows(
        table, _BAND, {"Hdr": _BAND}, TableCondOverrides(first_row=True)
    )
    assert rows is not before
    assert table.rows is before
    assert isinstance(rows[0], TableRow)
    assert replace(rows[0], props=None) == rows[0]
