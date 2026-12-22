# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for nested content controls.

No Qt, no I/O beyond in-memory zip write + re-import."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    Document,
    FieldDef,
    FieldSpecDate,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.sdt import SdtProps

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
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


def rt(tag: str) -> SdtProps:
    return SdtProps(type="richText", tag=tag)


def para(
    id: str,
    runs: tuple[tuple[str, tuple[str, ...] | None], ...],
    sdt_path: tuple[str, ...] | None = None,
) -> Paragraph:
    return Paragraph(
        id=id,
        revision=0,
        style=replace(PARA),
        runs=tuple(
            Run(
                text=text,
                style=replace(CHAR, sdt_path=path) if path is not None else replace(CHAR),
            )
            for text, path in runs
        ),
        sdt_path=sdt_path,
    )


TABLE = TableBlock(
    id="t1",
    revision=0,
    sdt_path=("s0",),
    rows=(
        TableRow(
            cells=(
                TableCell(id="c1", blocks=(para("cp1", (("Label", None),)),)),
                TableCell(id="c2", blocks=(para("cp2", (("200", ("val",)),)),)),
            )
        ),
    ),
)

DOC = Document(
    section=SECTION,
    sdts={"s0": rt("section"), "inl": rt("inner"), "val": rt("value")},
    blocks=(
        # Block-level section (s0) on the paragraph; the inline control (inl) only on
        # run "b". A run's full chain is block.sdt_path ++ run path.
        para("p1", (("a", None), ("b", ("inl",)), ("c", None)), ("s0",)),
        TABLE,
    ),
)


def tags_of(d: Document, path: tuple[str, ...] | None) -> list[str]:
    sdts = d.sdts or {}
    out: list[str] = []
    for id in path or ():
        props = sdts.get(id)
        assert props is not None
        assert props.tag is not None
        out.append(props.tag)
    return out


def first_paragraph(d: Document) -> Paragraph:
    p = next((b for b in d.blocks if isinstance(b, Paragraph)), None)
    assert p is not None
    return p


def first_table(d: Document) -> TableBlock:
    t = next((b for b in d.blocks if isinstance(b, TableBlock)), None)
    assert t is not None
    return t


def run_of(p: Paragraph, text: str) -> Run:
    r = next((r for r in p.runs if r.text == text), None)
    assert r is not None
    return r


# ---------------------------------------------------------------------------


def test_preserves_nested_inline_and_block_level_controls_and_does_not_fragment_the_section() -> (
    None
):
    r"""
    "preserves nested inline + block-level controls and does not fragment the section"
    """
    back = run_import(write_docx(DOC).bytes).doc

    # Exactly three controls survive (no fragmentation of the section wrapper).
    assert len(back.sdts or {}) == 3

    p = first_paragraph(back)

    def chain(t: str) -> list[str]:
        return [*tags_of(back, p.sdt_path), *tags_of(back, run_of(p, t).style.sdt_path)]

    assert chain("a") == ["section"]
    assert chain("b") == ["section", "inner"]  # nesting preserved
    assert chain("c") == ["section"]

    # The table is wrapped by the section; the value cell keeps its own control.
    tbl = first_table(back)
    assert tags_of(back, tbl.sdt_path) == ["section"]
    value_para = tbl.rows[0].cells[1].blocks[0]
    assert isinstance(value_para, Paragraph)
    assert value_para.sdt_path is None  # not re-wrapped by the section
    assert tags_of(back, run_of(value_para, "200").style.sdt_path) == ["value"]


def test_preserves_an_inline_field_nested_inside_nested_content_controls() -> None:
    r"""
    "preserves an inline FIELD nested inside nested content controls"
    """
    # A DATE field whose result run sits inside an inner control, inside an outer
    # one: sdt_path (control ancestry) and field_id (field membership) are orthogonal
    # markers on the same run and must both survive the round-trip.
    date_def = FieldDef(
        kind="builtin",
        id="f1",
        instruction=' DATE \\@ "M/d/yyyy" ',
        name="DATE",
        spec=FieldSpecDate(format="M/d/yyyy"),
    )
    field_doc = Document(
        section=SECTION,
        sdts={"o": rt("outer"), "i": rt("inner")},
        fields={"f1": date_def},
        blocks=(
            Paragraph(
                id="p1",
                revision=0,
                style=replace(PARA),
                runs=(
                    Run(text="x", style=replace(CHAR, sdt_path=("o",))),
                    Run(
                        text="1/1/2026",
                        style=replace(CHAR, sdt_path=("o", "i"), field_id="f1"),
                    ),
                    Run(text="y", style=replace(CHAR, sdt_path=("o",))),
                ),
            ),
        ),
    )
    back = run_import(write_docx(field_doc).bytes).doc

    # The field definition survives.
    date = next((d for d in (back.fields or {}).values() if d.name == "DATE"), None)
    assert date is not None
    assert date.spec == FieldSpecDate(format="M/d/yyyy")

    # The result run carries BOTH the nested control ancestry and the field id.
    p = back.blocks[0]
    assert isinstance(p, Paragraph)
    field_run = run_of(p, "1/1/2026")
    assert tags_of(back, field_run.style.sdt_path) == ["outer", "inner"]
    assert field_run.style.field_id == date.id
    # The controls themselves still round-trip (two, un-fragmented).
    assert len(back.sdts or {}) == 2
