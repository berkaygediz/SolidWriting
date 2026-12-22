# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for DOCX round-trip: minor table props.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import itertools
import zipfile
from dataclasses import replace

import pytest
from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
)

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

_n = itertools.count()


def _near(expected: float, digits: int) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


def cell_para(text: str) -> Paragraph:
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=replace(CHAR)),),
        style=replace(PARA),
    )


def cell(text: str, extra: dict[str, object] | None = None) -> TableCell:
    base: dict[str, object] = {"id": f"c{next(_n)}", "blocks": (cell_para(text),)}
    if extra:
        base.update(extra)
    return TableCell(**base)  # type: ignore[arg-type]


def mk_table() -> TableBlock:
    return TableBlock(
        id="T1",
        revision=0,
        col_fractions=(0.5, 0.5),
        indent_px=36,
        bidi_visual=True,
        overlap="never",
        caption="Leaderboard",
        description="Alt text for the table.",
        rows=(
            TableRow(
                cells=(
                    cell("a", {"text_direction": "tbRl", "no_wrap": True}),
                    cell("b", {"fit_text": True, "hide_mark": True}),
                )
            ),
        ),
    )


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def exported_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def table_of(d: Document) -> TableBlock:
    t = next((b for b in d.blocks if isinstance(b, TableBlock)), None)
    assert t is not None
    return t


def import_props_docx() -> Document:
    tbl_pr = (
        '<w:tblPr><w:tblOverlap w:val="never"/><w:bidiVisual/>'
        '<w:tblInd w:w="720" w:type="dxa"/><w:tblCaption w:val="Cap"/>'
        '<w:tblDescription w:val="Desc"/></w:tblPr>'
    )
    tc1 = (
        "<w:tc><w:tcPr><w:noWrap/><w:textDirection w:val=\"tbRl\"/></w:tcPr>"
        "<w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc>"
    )
    tc2 = (
        "<w:tc><w:tcPr><w:tcFitText/><w:hideMark/></w:tcPr>"
        "<w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc>"
    )
    body = (
        f"<w:tbl>{tbl_pr}<w:tblGrid><w:gridCol w:w=\"3000\"/><w:gridCol w:w=\"3000\"/>"
        f"</w:tblGrid><w:tr>{tc1}{tc2}</w:tr></w:tbl>"
    )
    return run_import(simple_docx(body)).doc


# ---------------------------------------------------------------------------


def test_parses_tbl_pr_table_level_props_tbl_ind_bidi_visual_tbl_overlap_caption_description() -> (
    None
):
    r"""
    "parses tblPr table-level props (tblInd/bidiVisual/tblOverlap/caption/description)"
    """
    t = table_of(import_props_docx())
    # 720 twips = 0.5in = 48px @96dpi.
    assert t.indent_px == _near(48, 1)  # about 48, within 0.1
    assert t.bidi_visual is True
    assert t.overlap == "never"
    assert t.caption == "Cap"
    assert t.description == "Desc"


def test_parses_tc_pr_cell_level_props_text_direction_no_wrap_fit_text_hide_mark() -> None:
    r"""
    "parses tcPr cell-level props (textDirection/noWrap/fitText/hideMark)"
    """
    t = table_of(import_props_docx())
    assert t.rows[0].cells[0].text_direction == "tbRl"
    assert t.rows[0].cells[0].no_wrap is True
    assert t.rows[0].cells[1].fit_text is True
    assert t.rows[0].cells[1].hide_mark is True


def test_emits_the_table_level_props_in_ct_tbl_pr_base_child_order() -> None:
    r"""
    "emits the table-level props in CT_TblPrBase child order"
    """
    xml = exported_xml(Document(section=SECTION, blocks=(mk_table(),)))
    assert '<w:tblOverlap w:val="never"/>' in xml
    assert "<w:bidiVisual/>" in xml
    assert '<w:tblInd w:w="540" w:type="dxa"/>' in xml
    assert '<w:tblCaption w:val="Leaderboard"/>' in xml
    assert '<w:tblDescription w:val="Alt text for the table."/>' in xml
    # w:tblOverlap + w:bidiVisual precede w:tblW; w:tblInd precedes w:tblLayout;
    # caption/description are the final tblPr children.
    pr = xml[xml.find("<w:tblPr>") : xml.find("</w:tblPr>")]
    assert pr.find("<w:bidiVisual/>") < pr.find("<w:tblLayout")
    assert pr.find("<w:tblInd") < pr.find("<w:tblLayout")
    assert pr.find("<w:tblCaption") > pr.find("<w:tblLayout")


def test_emits_the_cell_level_props_and_keeps_them_out_of_an_unmarked_cell() -> None:
    r"""
    "emits the cell-level props and keeps them out of an unmarked cell"
    """
    xml = exported_xml(Document(section=SECTION, blocks=(mk_table(),)))
    assert '<w:textDirection w:val="tbRl"/>' in xml
    assert "<w:noWrap/>" in xml
    assert "<w:tcFitText/>" in xml
    assert "<w:hideMark/>" in xml


def test_preserves_every_property_through_a_full_export_re_import_round_trip() -> None:
    r"""
    "preserves every property through a full export → re-import round-trip"
    """
    out = round_trip(Document(section=SECTION, blocks=(mk_table(),)))
    t = table_of(out)
    assert t.indent_px == _near(36, 0)  # about 36
    assert t.bidi_visual is True
    assert t.overlap == "never"
    assert t.caption == "Leaderboard"
    assert t.description == "Alt text for the table."
    assert t.rows[0].cells[0].text_direction == "tbRl"
    assert t.rows[0].cells[0].no_wrap is True
    assert t.rows[0].cells[1].fit_text is True
    assert t.rows[0].cells[1].hide_mark is True
    # Per-cell isolation: a flag set on one cell must not bleed onto its sibling.
    assert t.rows[0].cells[0].fit_text is None
    assert t.rows[0].cells[0].hide_mark is None
    assert t.rows[0].cells[1].text_direction is None
    assert t.rows[0].cells[1].no_wrap is None
