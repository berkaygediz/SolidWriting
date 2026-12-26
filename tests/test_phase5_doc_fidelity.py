# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for binary .doc SPRMs, lists, tables, OfficeArt, and WMF/EMF metafiles."""

from __future__ import annotations

import struct

from unified_libs.msdoc.lists import DocLfo, DocListDef, DocListLevel
from unified_libs.msdoc.sprm import (
    SPRM_CFCAPS,
    SPRM_CFSMALLCAPS,
    SPRM_CRGLID0,
    SPRM_PDXALEFT80,
    SPRM_PDXALEFT180,
    SPRM_PDXARIGHT80,
    SPRM_TDEFTABLESHD,
    SPRM_TDYAROWHEIGHT,
    SPRM_TSHD,
    SPRM_TTABLEBORDERS,
    Prl,
)
from unified_libs.msdoc.tap import Tap, Tc80

from solidwriting.formats.doc._helpers import (
    build_doc_lists,
    decode_chg_tabs_papx,
    decode_row_props_and_styling,
    lcid_to_bcp47,
    normalize_variable_grid_rows,
)
from solidwriting.formats.doc.field import parse_fields
from solidwriting.formats.doc.importer import _char_changes, _para_changes
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.metafile_shapes import metafile_to_shape_block
from solidwriting.formats.pdf.font_resolver import register_builtin_fonts
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.layout.metrics import swap_measure_context
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    PageMargins,
    Paragraph,
    Run,
    SectionProps,
    ShapeBlock,
    TableCell,
    TableRow,
)


def _wmf_rec(fn: int, params: bytes = b"") -> bytes:
    if len(params) & 1:
        params += b"\x00"
    return struct.pack("<IH", 3 + len(params) // 2, fn) + params


def _sample_wmf() -> bytes:
    recs = (
        _wmf_rec(0x020B, struct.pack("<hh", 0, 0))
        + _wmf_rec(0x020C, struct.pack("<hh", 100, 200))
        + _wmf_rec(0x02FC, struct.pack("<HIH", 0, 0x004472C4, 0))
        + _wmf_rec(0x012D, struct.pack("<H", 0))
        + _wmf_rec(0x041B, struct.pack("<hhhh", 80, 160, 10, 20))
        + _wmf_rec(0x0000)
    )
    std_hdr = struct.pack("<HHHIHIH", 1, 9, 0x0300, (18 + len(recs)) // 2, 1, 16, 0)
    placeable = struct.pack("<IHhhhhHIH", 0x9AC6CDD7, 0, 0, 0, 200, 100, 96, 0, 0)
    return placeable + std_hdr + recs


def test_doc_metafile_wmf_converts_to_vector_shape_and_exports_pdf() -> None:
    shape = metafile_to_shape_block("m1", _sample_wmf(), 200.0, 100.0)
    assert isinstance(shape, ShapeBlock)
    assert shape.group is not None
    assert len(shape.group.children) == 1
    doc = Document(
        section=SectionProps(
            page_width_px=793.73,
            page_height_px=1122.53,
            margin_px=PageMargins(top=96.0, right=96.0, bottom=96.0, left=96.0),
        ),
        blocks=(shape,),
    )
    register_builtin_fonts()
    install_measure_host()
    swap_measure_context(PdfMeasureContext())
    pdf = run_export(doc, "pdf")
    assert pdf.bytes.startswith(b"%PDF")


def test_doc_legacy_indents_caps_lcid_and_tabs() -> None:
    char_prls = (
        Prl(SPRM_CFCAPS, b"\x01"),
        Prl(SPRM_CFSMALLCAPS, b"\x00"),
        Prl(SPRM_CRGLID0, struct.pack("<H", 0x041F)),
    )
    cc = _char_changes(char_prls, ("Times New Roman",))
    assert cc["caps"] is True
    assert cc["small_caps"] is False
    assert cc["lang"].val == "tr-TR"  # type: ignore[union-attr]
    assert lcid_to_bcp47(0x041F) == "tr-TR"
    assert lcid_to_bcp47(0x0409) == "en-US"

    para_prls = (
        Prl(SPRM_PDXALEFT80, struct.pack("<h", 720)),
        Prl(SPRM_PDXARIGHT80, struct.pack("<h", 360)),
        Prl(SPRM_PDXALEFT180, struct.pack("<h", -360)),
    )
    pc = _para_changes(para_prls)
    assert pc["indent_left_px"] == 48.0
    assert pc["indent_right_px"] == 24.0
    assert pc["indent_first_line_px"] == -24.0

    # sprmPChgTabsPapx: cb(1), itbdDel=0, itbdAdd=2, pos=[1440, 2880], tbd=[right+dot, center]
    tab_op = bytes([9, 0, 2]) + struct.pack("<hh", 1440, 2880) + bytes([(1 << 3) | 2, 1])
    stops = decode_chg_tabs_papx(tab_op)
    assert len(stops) == 2
    assert stops[0].pos_px == 96.0 and stops[0].align == "right" and stops[0].leader == "dot"
    assert stops[1].pos_px == 192.0 and stops[1].align == "center"


def test_doc_lists_row_props_and_variable_grid_normalization() -> None:
    lsts = {
        7: DocListDef(
            lsid=7,
            simple=True,
            levels=(
                DocListLevel(
                    start=1,
                    nfc=23,
                    format="bullet",
                    text="\uf0b7",
                    jc="left",
                    suffix="tab",
                    indent_left_twips=720,
                    hanging_twips=360,
                ),
            ),
        )
    }
    lfos = (DocLfo(lsid=7, start_overrides=()),)
    doc_lists = build_doc_lists(lsts, lfos)
    assert "1" in doc_lists
    assert doc_lists["1"].levels[0].bullet_char == "\u2022"
    assert doc_lists["1"].levels[0].indent_left_px == 48.0

    # Row height exact (-400 twips) + Shd80 yellow background (icoBack=7 -> bits 5..9 = 7)
    shd80 = struct.pack("<H", 7 << 5)
    r_prls = (
        Prl(SPRM_TDYAROWHEIGHT, struct.pack("<h", -400)),
        Prl(SPRM_TSHD, bytes([2]) + shd80),
    )
    r_props, _bdr, shadings = decode_row_props_and_styling(r_prls, None)
    assert r_props is not None and r_props.height is not None
    assert r_props.height.rule == "exact"
    assert shadings == ("#ffff00",)

    # Variable grid: 1-col header spanning [0..6000] over 2-col body [0..3000, 3000..6000]
    p = Paragraph(
        id="p0",
        revision=0,
        runs=(Run(text="X", style=DEFAULT_CHAR_STYLE),),
        style=DEFAULT_PARA_STYLE,
    )
    tc_plain = Tc80(False, False, False, False, False, 0, 0, b"\x00" * 16)
    taps = [
        Tap(itc_mac=1, rgdxa_center=(0, 6000), tc80s=(tc_plain,)),
        Tap(itc_mac=2, rgdxa_center=(0, 3000, 6000), tc80s=(tc_plain, tc_plain)),
    ]
    rows = [
        TableRow(cells=(TableCell(id="c0", blocks=(p,)),)),
        TableRow(cells=(TableCell(id="c1", blocks=(p,)), TableCell(id="c2", blocks=(p,)))),
    ]
    norm_rows, norm_widths = normalize_variable_grid_rows(rows, taps)
    assert norm_widths == (3000, 3000)
    assert norm_rows[0].cells[0].col_span == 2
    assert norm_rows[1].cells[0].col_span is None


def test_doc_header_footer_fields_emit_live_page_tokens() -> None:
    raw = "Page \x13 PAGE \x142\x15 of \x13 NUMPAGES \x149\x15"
    spans = parse_fields(raw, 100, field_tokens=True)
    assert [t[2] for t in spans.tokens] == ["{page}", "{pages}"]


def test_doc_modern_borders_and_ten_byte_shading_do_not_paint_black() -> None:
    # 0xD613 is 6x 8-byte modern Brc (auto color + 4 eighth-pt single), NOT shading.
    one_brc = bytes([0, 0, 0, 0xFF, 4, 1, 0, 0])
    # 0xD612 is 10-byte Shd: cvFore=auto, cvBack=#f2f2f2, ipat=0.
    one_shd = bytes([0, 0, 0, 0xFF, 0xF2, 0xF2, 0xF2, 0x00, 0, 0])
    prls = (
        Prl(SPRM_TTABLEBORDERS, bytes([48]) + one_brc * 6),
        Prl(SPRM_TDEFTABLESHD, bytes([10]) + one_shd),
    )
    _props, borders, shadings = decode_row_props_and_styling(prls, None)
    assert borders is not None and borders.top is not None
    assert borders.top.color == "#000000"
    assert shadings == ("#f2f2f2",)
    # Auto/nil 10-byte shading stays transparent (None).
    auto_shd = bytes([0, 0, 0, 0xFF, 0, 0, 0, 0xFF, 0, 0])
    _, _, auto_shadings = decode_row_props_and_styling(
        (Prl(SPRM_TDEFTABLESHD, bytes([10]) + auto_shd),), None
    )
    assert auto_shadings == (None,)


def test_doc_runs_coalesce_across_characters_in_same_chpx() -> None:
    from unified_libs.msdoc.fkp import ChpxRun
    from unified_libs.msdoc.piece import Piece

    from solidwriting.formats.doc.importer import (
        _FcLookup,
        _PieceLookup,
        _runs_for_segment,
    )

    text = "opportunities for everyone"
    piece = Piece(cp_start=0, cp_end=len(text), fc_base=0, compressed=True, prm=0)
    chpx = ChpxRun(fc_start=0, fc_end=len(text), prls=())
    runs = _runs_for_segment(
        text,
        0,
        len(text),
        _PieceLookup((piece,)),
        _FcLookup((chpx,)),
        ("Times New Roman",),
        bytearray(len(text)),
        (),
    )
    assert len(runs) == 1
    assert runs[0].text == text
