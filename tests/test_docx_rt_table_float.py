# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip for the floating-table anchor element w:tblpPr.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`.

The element is capture-only for layout (floating tables are not anchored yet),
so these tests pin the lenient decode, the position in the tblPr child order,
and round-trip equality.
"""

from __future__ import annotations

import io
import zipfile

import pytest
from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    ParaStyle,
    SectionProps,
    TableBlock,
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
    line_height=1.0,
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

FULL = (
    '<w:tblpPr w:horzAnchor="page" w:vertAnchor="margin" '
    'w:tblpX="-567" w:tblpY="2835" w:tblpXSpec="inside" w:tblpYSpec="bottom" '
    'w:leftFromText="1134" w:rightFromText="1134" w:topFromText="567" '
    'w:bottomFromText="567"/>'
)


def _near(expected: float, digits: int) -> pytest.approx:
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


def float_table(tbl_pr_body: str) -> bytes:
    return simple_docx(
        "<w:tbl>"
        f"<w:tblPr>{tbl_pr_body}</w:tblPr>"
        '<w:tblGrid><w:gridCol w:w="3000"/><w:gridCol w:w="3000"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc></w:tr>"
        "</w:tbl>"
    )


def table_of(doc: Document) -> TableBlock:
    t = next((b for b in doc.blocks if isinstance(b, TableBlock)), None)
    assert t is not None
    return t


def exported_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def test_parses_all_tblp_pr_attributes() -> None:
    t = table_of(run_import(float_table(FULL)).doc)
    f = t.float_props
    assert f is not None
    assert f.horz_anchor == "page"
    assert f.vert_anchor == "margin"
    assert f.left_offset_px == _near(-37.8, 2)  # -567 twips @ 15 px/twip
    assert f.top_offset_px == _near(189, 2)
    assert f.left_align == "inside"
    assert f.top_align == "bottom"
    assert f.left_from_text_px == _near(75.6, 2)
    assert f.right_from_text_px == _near(75.6, 2)
    assert f.top_from_text_px == _near(37.8, 2)
    assert f.bottom_from_text_px == _near(37.8, 2)


def test_float_props_round_trips_through_export() -> None:
    t = table_of(run_import(float_table(FULL)).doc)
    out = table_of(round_trip(Document(section=SECTION, blocks=(t,))))
    assert out.float_props == t.float_props


def test_emission_order_tblp_pr_before_tbl_overlap_and_tbl_w() -> None:
    body = (
        FULL
        + '<w:tblOverlap w:val="never"/>'
        + '<w:tblLayout w:type="fixed"/>'
        + '<w:tblW w:w="5670" w:type="dxa"/>'
    )
    xml = exported_xml(
        Document(section=SECTION, blocks=(table_of(run_import(float_table(body)).doc),))
    )
    pr = xml[xml.find("<w:tblPr>") : xml.find("</w:tblPr>")]
    pos = [pr.find(tag) for tag in ("<w:tblpPr", "<w:tblOverlap", "<w:tblW", "<w:tblLayout")]
    assert all(p >= 0 for p in pos)
    assert pos[0] < pos[1] < pos[2] < pos[3]


def test_keeps_both_spec_and_offset_per_axis() -> None:
    # The OOXML spec supersedes the offset per axis; both are kept in the model.
    t = table_of(run_import(float_table(FULL)).doc)
    f = t.float_props
    assert f is not None
    assert f.left_align == "inside" and f.left_offset_px is not None
    assert f.top_align == "bottom" and f.top_offset_px is not None


def test_unknown_anchor_token_is_dropped_with_a_warning() -> None:
    result = run_import(float_table('<w:tblpPr w:horzAnchor="weird" w:vertAnchor="margin"/>'))
    t = table_of(result.doc)
    assert t.float_props is not None
    assert t.float_props.horz_anchor is None
    assert t.float_props.vert_anchor == "margin"
    assert any(w.code == "tblppr-attr-dropped" for w in result.warnings)


def test_unparsable_offset_is_dropped_with_a_warning() -> None:
    result = run_import(float_table('<w:tblpPr w:tblpX="@@" w:tblpY="2835"/>'))
    t = table_of(result.doc)
    assert t.float_props is not None
    assert t.float_props.left_offset_px is None
    assert t.float_props.top_offset_px == _near(189, 2)
    assert any(w.code == "tblppr-attr-dropped" for w in result.warnings)


def test_element_presence_is_kept_when_every_attribute_is_dropped() -> None:
    result = run_import(float_table('<w:tblpPr w:horzAnchor="weird" w:tblpX="@@"/>'))
    t = table_of(result.doc)
    # Presence survives - Word honors w:tblpPr (float with defaults).
    assert t.float_props is not None
    assert t.float_props.horz_anchor is None
    assert t.float_props.left_offset_px is None


def test_negative_twips_offset_survives_the_round_trip() -> None:
    t = table_of(run_import(float_table('<w:tblpPr w:tblpX="-567"/>')).doc)
    out = table_of(round_trip(Document(section=SECTION, blocks=(t,))))
    assert out.float_props is not None
    assert out.float_props == t.float_props
    assert out.float_props.left_offset_px == _near(-37.8, 2)


def test_absence_of_tblp_pr_emits_no_element() -> None:
    xml = exported_xml(Document(section=SECTION, blocks=()))
    assert "<w:tblpPr" not in xml


def test_column_anchor_is_treated_as_text_and_round_trips() -> None:
    # w:horzAnchor="column" is non-conforming per ST_HAnchor, but Word and
    # LibreOffice emit it; the tolerant parse keeps it.
    t = table_of(run_import(float_table('<w:tblpPr w:horzAnchor="column"/>')).doc)
    assert t.float_props is not None
    assert t.float_props.horz_anchor == "column"


def test_column_anchor_round_trips_through_export() -> None:
    t = table_of(run_import(float_table('<w:tblpPr w:horzAnchor="column"/>')).doc)
    out = table_of(round_trip(Document(section=SECTION, blocks=(t,))))
    assert out.float_props is not None
    assert out.float_props.horz_anchor == "column"


def test_negative_from_text_distance_round_trips() -> None:
    t = table_of(run_import(float_table('<w:tblpPr w:leftFromText="-100"/>')).doc)
    f = t.float_props
    assert f is not None
    assert f.left_from_text_px == _near(-6.667, 2)
