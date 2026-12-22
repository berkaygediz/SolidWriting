# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX round-trip: table style.

No Qt; the command tests are pure model work (no I/O), the rest in-memory zip
write + re-import."""

from __future__ import annotations

import itertools
from dataclasses import replace

import pytest

from solidwriting.editor.commands import (
    apply_table_style,
    delete_table_style,
    upsert_table_style,
)
from solidwriting.editor.state import Command, EditorState
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    CellPreferredWidth,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableCondOverrides,
    TablePreferredWidth,
    TableRow,
)
from solidwriting.model.ops import apply_op
from solidwriting.model.position import DocPosition, DocSelection
from solidwriting.model.table_styles import TableCondProps, TableStyle

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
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

GRID_STYLE = TableStyle(
    id="GridAccent",
    name="Grid Accent",
    row_band_size=1,
    conds={
        "wholeTable": TableCondProps(
            borders=CellBorders(
                top=CellBorder(color="#000000", width_px=1),
                bottom=CellBorder(color="#000000", width_px=1),
                left=CellBorder(color="#000000", width_px=1),
                right=CellBorder(color="#000000", width_px=1),
            )
        ),
        "firstRow": TableCondProps(
            shading="#4472c4", char={"bold": True, "color": "#ffffff"}
        ),
        "band1Horz": TableCondProps(shading="#d9e2f3"),
    },
)

_n = itertools.count()


def cell_para(text: str) -> Paragraph:
    return Paragraph(
        id=f"tp{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=replace(CHAR)),),
        style=replace(PARA),
    )


def cell(text: str) -> TableCell:
    return TableCell(id=f"tc{next(_n)}", blocks=(cell_para(text),))


def mk_table(style_id: str | None = None) -> TableBlock:
    base = TableBlock(
        id="T1",
        revision=0,
        col_fractions=(0.5, 0.5),
        rows=(
            TableRow(cells=(cell("H1"), cell("H2"))),
            TableRow(cells=(cell("a"), cell("b"))),
            TableRow(cells=(cell("c"), cell("d"))),
        ),
    )
    if style_id is None:
        return base
    return replace(
        base,
        style_id=style_id,
        cond_overrides=TableCondOverrides(first_row=True, band_rows=True),
    )


def run(state: EditorState, cmd: Command) -> Document:
    trn = cmd(state)
    assert trn is not None
    doc = state.doc
    for op in trn.ops:
        doc = apply_op(doc, op).doc
    return doc


def first_cell_of(t: TableBlock, r: int, c: int) -> TableCell:
    return t.rows[r].cells[c]


def _near(expected: float, digits: int) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


def table_of(back: Document) -> TableBlock:
    t = next((b for b in back.blocks if isinstance(b, TableBlock)), None)
    assert t is not None
    return t


def table_block(d: Document) -> TableBlock:
    b = d.blocks[0]
    assert isinstance(b, TableBlock)
    return b


# ---------------------------------------------------------------------------


def test_apply_table_style_bakes_header_and_banding_onto_the_cells_and_sets_the_reference() -> (
    None
):
    r"""
    "applyTableStyle bakes header + banding onto the cells and sets the reference"
    """
    table = mk_table()
    doc = Document(
        section=SECTION, table_styles={"GridAccent": GRID_STYLE}, blocks=(table,)
    )
    focus_id = table.rows[0].cells[0].blocks[0].id
    state = EditorState(
        doc=doc,
        selection=DocSelection(
            anchor=DocPosition(focus_id, 0), focus=DocPosition(focus_id, 0)
        ),
    )
    out = run(state, apply_table_style("GridAccent"))
    t = table_block(out)
    assert t.style_id == "GridAccent"
    assert first_cell_of(t, 0, 0).shading == "#4472c4"  # header
    assert first_cell_of(t, 1, 0).shading == "#d9e2f3"  # first body row → band1
    borders = first_cell_of(t, 0, 0).borders
    assert (borders.top if borders is not None else None) is not None  # wholeTable border


def test_upsert_table_style_re_bakes_referencing_tables() -> None:
    r"""
    "upsert_table_style re-bakes referencing tables"
    """
    doc = Document(
        section=SECTION,
        table_styles={"GridAccent": GRID_STYLE},
        blocks=(mk_table("GridAccent"),),
    )
    recolored = replace(
        GRID_STYLE, conds={**GRID_STYLE.conds, "firstRow": TableCondProps(shading="#ff0000")}
    )
    out = run(
        EditorState(doc=doc, selection=None), upsert_table_style(recolored)
    )
    assert first_cell_of(table_block(out), 0, 0).shading == "#ff0000"


def test_upsert_table_style_re_bakes_tables_referencing_a_based_on_derived_style() -> None:
    r"""
    "upsert_table_style re-bakes tables referencing a basedOn-derived style"
    """
    # Table references a child style derived from GridAccent; editing the PARENT
    # must rebake the table (it inherits the parent's wholeTable/banding props).
    derived = TableStyle(
        id="GridAccentChild",
        name="Grid Accent Child",
        based_on="GridAccent",
        conds={},
    )
    doc = Document(
        section=SECTION,
        table_styles={"GridAccent": GRID_STYLE, "GridAccentChild": derived},
        blocks=(mk_table("GridAccentChild"),),
    )
    recolored = replace(
        GRID_STYLE, conds={**GRID_STYLE.conds, "band1Horz": TableCondProps(shading="#00ff00")}
    )
    out = run(
        EditorState(doc=doc, selection=None), upsert_table_style(recolored)
    )
    t = table_block(out)
    assert first_cell_of(t, 1, 0).shading == "#00ff00"  # inherited band picks up parent edit
    assert first_cell_of(t, 0, 0).shading == "#4472c4"  # inherited header retained


def test_delete_table_style_drops_the_expected_but_keeps_the_baked_cells() -> None:
    r"""
    "deleteTableStyle drops the reference but keeps the baked cells"
    """
    table0 = mk_table("GridAccent")
    row0 = table0.rows[0]
    table = replace(
        table0,
        rows=(
            replace(row0, cells=(replace(row0.cells[0], shading="#4472c4"), row0.cells[1])),
            *table0.rows[1:],
        ),
    )
    doc = Document(
        section=SECTION, table_styles={"GridAccent": GRID_STYLE}, blocks=(table,)
    )
    out = run(EditorState(doc=doc, selection=None), delete_table_style("GridAccent"))
    assert (out.table_styles or {}).get("GridAccent") is None
    t = table_block(out)
    assert t.style_id is None
    assert first_cell_of(t, 0, 0).shading == "#4472c4"  # baked formatting kept


# ---------------------------------------------------------------------------


def test_re_imports_the_table_style_conds_the_w_tbl_style_ref_and_w_tbl_look_flags() -> None:
    r"""
    "re-imports the table style (conds), the w:tblStyle ref and w:tblLook flags"
    """
    doc = Document(
        section=SECTION,
        table_styles={"GridAccent": GRID_STYLE},
        blocks=(mk_table("GridAccent"),),
    )
    bytes_ = write_docx(doc).bytes
    back = run_import(bytes_).doc

    st = (back.table_styles or {}).get("GridAccent")
    assert st is not None
    assert st.conds["firstRow"].shading == "#4472c4"
    assert st.conds["band1Horz"].shading == "#d9e2f3"
    whole = st.conds["wholeTable"].borders
    assert (whole.top if whole is not None else None) is not None

    t = table_of(back)
    assert t.style_id == "GridAccent"
    assert t.cond_overrides is not None and t.cond_overrides.first_row is True
    assert t.cond_overrides.band_rows is True


# ---------------------------------------------------------------------------


def test_round_trips_width_mode_autofit_contents_w_tbl_layout_autofit_w_tbl_w_auto() -> None:
    r"""
    "round-trips widthMode=autofitContents (w:tblLayout=autofit + w:tblW auto)"
    """
    t = replace(mk_table(), width_mode="autofitContents")
    back = run_import(write_docx(Document(section=SECTION, blocks=(t,))).bytes).doc
    assert table_of(back).width_mode == "autofitContents"


def test_round_trips_width_mode_autofit_window_w_tbl_layout_autofit_100_w_tbl_w() -> None:
    r"""
    "round-trips widthMode=autofitWindow (w:tblLayout=autofit + 100% w:tblW)"
    """
    t = replace(mk_table(), width_mode="autofitWindow")
    back = run_import(write_docx(Document(section=SECTION, blocks=(t,))).bytes).doc
    assert table_of(back).width_mode == "autofitWindow"


def test_keeps_fixed_tables_fixed_absent_width_mode_survives_as_absent() -> None:
    r"""
    Keeps fixed tables fixed (absent widthMode survives as absent).
    """
    back = run_import(
        write_docx(Document(section=SECTION, blocks=(mk_table(),))).bytes
    ).doc
    assert table_of(back).width_mode is None


def test_round_trips_a_per_cell_preferred_width_w_tc_w_dxa_within_rounding() -> None:
    r"""
    "round-trips a per-cell preferred width (w:tcW, dxa) within rounding"
    """
    base = mk_table()
    r0 = base.rows[0]
    rows = (
        replace(
            r0,
            cells=(
                replace(
                    r0.cells[0],
                    preferred_width=CellPreferredWidth(px=120, type="abs"),
                ),
                r0.cells[1],
            ),
        ),
        *base.rows[1:],
    )
    with_pref = replace(base, width_mode="autofitContents", rows=rows)
    back = run_import(
        write_docx(Document(section=SECTION, blocks=(with_pref,))).bytes
    ).doc
    pref = table_of(back).rows[0].cells[0].preferred_width
    assert pref is not None and pref.type == "abs"
    assert pref.px == _near(120, 0)  # px → twips (dxa) → px, exact to the pixel


def test_round_trips_a_fixed_table_s_absolute_preferred_total_width_w_tbl_w_dxa() -> None:
    r"""
    "round-trips a fixed table's absolute preferred TOTAL width (w:tblW dxa)"
    """
    t = replace(
        mk_table(), preferred_width=TablePreferredWidth(type="px", value=300)
    )
    back = table_of(
        run_import(write_docx(Document(section=SECTION, blocks=(t,))).bytes).doc
    )
    assert back.width_mode is None  # still fixed
    assert back.preferred_width is not None and back.preferred_width.type == "px"
    assert back.preferred_width.value == _near(300, 0)  # px → twips → px


def test_round_trips_a_fixed_table_s_percent_preferred_total_width_w_tbl_w_pct() -> None:
    r"""
    "round-trips a fixed table's percent preferred TOTAL width (w:tblW pct)"
    """
    t = replace(
        mk_table(), preferred_width=TablePreferredWidth(type="pct", value=60)
    )
    back = table_of(
        run_import(write_docx(Document(section=SECTION, blocks=(t,))).bytes).doc
    )
    assert back.width_mode is None
    assert back.preferred_width is not None and back.preferred_width.type == "pct"
    assert back.preferred_width.value == _near(60, 5)  # about 60, within 0.00001


def test_round_trips_table_alignment_w_jc_on_tbl_pr() -> None:
    r"""
    "round-trips table alignment (w:jc on tblPr)"
    """
    t = replace(
        mk_table(),
        preferred_width=TablePreferredWidth(type="pct", value=50),
        align="center",
    )
    back = table_of(
        run_import(write_docx(Document(section=SECTION, blocks=(t,))).bytes).doc
    )
    assert back.align == "center"


def test_a_plain_fixed_table_gains_no_width_align_fields_through_a_round_trip_no_drift() -> None:
    r"""
    "a plain fixed table gains no width/align fields through a round-trip (no drift)"
    """
    back = table_of(
        run_import(
            write_docx(Document(section=SECTION, blocks=(mk_table(),))).bytes
        ).doc
    )
    assert back.preferred_width is None
    assert back.align is None
    assert back.width_mode is None
