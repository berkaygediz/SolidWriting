# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for every style kind.

No Qt, no I/O beyond in-memory zip write + re-import."""

from __future__ import annotations

from dataclasses import asdict, replace

import pytest

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaListRef,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableCondOverrides,
    TableRow,
)
from solidwriting.model.lists import number_list_definition
from solidwriting.model.stylesheet import NamedStyle, Stylesheet, style_by_id, style_type
from solidwriting.model.table_styles import TableCondProps, TableStyle

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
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


def spread(style: object) -> dict[str, object]:
    return {k: v for k, v in asdict(style).items() if v is not None}


def cell_block(id: str, text: str, shading: str | None = None) -> TableCell:
    return TableCell(
        id=id,
        blocks=(
            Paragraph(
                id=f"t{id}",
                revision=0,
                style=replace(PARA),
                runs=(Run(text=text, style=replace(CHAR)),),
            ),
        ),
        shading=shading,
    )


TBL_STYLE = TableStyle(
    id="MyGrid",
    name="My Grid",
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
            shading="#2e7d32", char={"bold": True, "color": "#ffffff"}
        ),
        "band1Horz": TableCondProps(shading="#e8f5e9"),
    },
)


def authored_doc() -> Document:
    heading_para = Paragraph(
        id="h1",
        revision=0,
        style=replace(
            PARA, align="center", space_before_px=18, named_style="MyHeading"
        ),
        runs=(
            Run(
                text="Styled Heading",
                style=replace(CHAR, bold=True, color="#114488", font_size_px=28),
            ),
        ),
    )
    emph_para = Paragraph(
        id="p2",
        revision=0,
        style=replace(PARA),
        runs=(
            Run(text="Plain then ", style=replace(CHAR)),
            Run(
                text="emphasized",
                style=replace(
                    CHAR, italic=True, color="#cc0000", char_style_id="MyEmph"
                ),
            ),
            Run(text=" text.", style=replace(CHAR)),
        ),
    )
    list_para = Paragraph(
        id="li1",
        revision=0,
        style=replace(PARA, list=ParaListRef(list_id="mylist", level=0)),
        runs=(Run(text="First numbered item", style=replace(CHAR)),),
    )
    table = TableBlock(
        id="T1",
        revision=0,
        col_fractions=(0.5, 0.5),
        style_id="MyGrid",
        cond_overrides=TableCondOverrides(first_row=True, band_rows=True),
        rows=(
            TableRow(cells=(cell_block("c1", "H1", "#2e7d32"), cell_block("c2", "H2", "#2e7d32"))),
            TableRow(cells=(cell_block("c3", "a"), cell_block("c4", "b"))),
        ),
    )
    return Document(
        section=SECTION,
        stylesheet=Stylesheet(
            default_style_id="Normal",
            styles=(
                NamedStyle(
                    id="Normal",
                    name="Normal",
                    type="paragraph",
                    char=spread(CHAR),
                    para=spread(PARA),
                ),
                NamedStyle(
                    id="MyHeading",
                    name="My Heading",
                    type="paragraph",
                    based_on="Normal",
                    char={"bold": True, "color": "#114488", "font_size_px": 28},
                    para={"align": "center", "space_before_px": 18},
                ),
                NamedStyle(
                    id="MyEmph",
                    name="My Emphasis",
                    type="character",
                    char={"italic": True, "color": "#cc0000"},
                    para={},
                ),
            ),
        ),
        lists={"mylist": number_list_definition("mylist", "decimal", ".")},
        table_styles={"MyGrid": TBL_STYLE},
        blocks=(heading_para, emph_para, list_para, table),
    )


@pytest.fixture(scope="module")
def back() -> Document:
    return run_import(write_docx(authored_doc()).bytes).doc


def unapplied_doc() -> Document:
    return Document(
        section=SECTION,
        stylesheet=Stylesheet(
            default_style_id="Normal",
            styles=(
                NamedStyle(
                    id="Normal",
                    name="Normal",
                    type="paragraph",
                    char=spread(CHAR),
                    para=spread(PARA),
                ),
                NamedStyle(
                    id="UnusedPara",
                    name="Unused Para",
                    type="paragraph",
                    based_on="Normal",
                    char={"bold": True},
                    para={},
                ),
                NamedStyle(
                    id="UnusedChar",
                    name="Unused Char",
                    type="character",
                    char={"italic": True},
                    para={},
                ),
            ),
        ),
        lists={"unusedList": number_list_definition("unusedList", "lowerLetter", ")")},
        table_styles={
            "UnusedTable": replace(TBL_STYLE, id="UnusedTable", name="Unused Table")
        },
        blocks=(
            Paragraph(
                id="p",
                revision=0,
                style=replace(PARA),
                runs=(Run(text="no styles used here", style=replace(CHAR)),),
            ),
        ),
    )


@pytest.fixture(scope="module")
def unapplied_back() -> Document:
    return run_import(write_docx(unapplied_doc()).bytes).doc


def first_table(d: Document) -> TableBlock:
    t = next((b for b in d.blocks if isinstance(b, TableBlock)), None)
    assert t is not None
    return t


def para_block(d: Document, i: int) -> Paragraph:
    b = d.blocks[i]
    assert isinstance(b, Paragraph)
    return b


# ---------------------------------------------------------------------------


def test_paragraph_style(back: Document) -> None:
    r"""
    "paragraph style"
    """
    assert back.stylesheet is not None
    s = style_by_id(back.stylesheet, "MyHeading")
    assert s is not None
    assert style_type(s) == "paragraph"
    assert s.char["bold"] is True
    assert s.char["color"] == "#114488"
    assert s.para["align"] == "center"
    assert para_block(back, 0).style.named_style == "MyHeading"  # reference kept


def test_character_style(back: Document) -> None:
    r"""
    "character style"
    """
    assert back.stylesheet is not None
    s = style_by_id(back.stylesheet, "MyEmph")
    assert s is not None
    assert style_type(s) == "character"
    assert s.char["italic"] is True
    emph = next((r for r in para_block(back, 1).runs if r.text == "emphasized"), None)
    assert (emph.style.char_style_id if emph is not None else None) == "MyEmph"  # reference kept


def test_list_style(back: Document) -> None:
    r"""
    "list style"
    """
    defs = list((back.lists or {}).values())
    assert len(defs) == 1
    assert defs[0].levels[0].format == "decimal"
    # The list id is remapped to its numId on export; the paragraph references the
    # same key, so membership stays intact.
    list_para = para_block(back, 2)
    assert list_para.style.list is not None
    assert (back.lists or {}).get(list_para.style.list.list_id) is not None


def test_table_style(back: Document) -> None:
    r"""
    "table style"
    """
    s = (back.table_styles or {}).get("MyGrid")
    assert s is not None
    assert s.conds["firstRow"].shading == "#2e7d32"
    assert s.conds["band1Horz"].shading == "#e8f5e9"
    t = first_table(back)
    assert t.style_id == "MyGrid"
    assert t.cond_overrides is not None and t.cond_overrides.first_row is True


# ---------------------------------------------------------------------------


def test_keeps_the_unapplied_paragraph_character_list_table_styles(unapplied_back: Document) -> (
    None
):
    r"""
    "keeps the unapplied paragraph/character/list/table styles"
    """
    b = unapplied_back
    styles = b.stylesheet.styles if b.stylesheet is not None else ()
    up = next((s for s in styles if s.id == "UnusedPara"), None)
    assert (up.char.get("bold") if up is not None else None) is True
    uc = next((s for s in styles if s.id == "UnusedChar"), None)
    assert uc is not None
    assert style_type(uc) == "character"
    assert any(
        d.levels[0].format == "lowerLetter" for d in (b.lists or {}).values()
    )
    assert (b.table_styles or {}).get("UnusedTable") is not None
