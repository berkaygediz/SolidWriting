# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for RTF 1.9.1 fidelity and PDF data-URI image embedding."""

from __future__ import annotations

import struct
import zlib

import pymupdf

from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.rtf.import_rtf import run_rtf_import
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import ImageBlock, Paragraph, ShapeBlock, TableBlock


def _tiny_png_bytes() -> bytes:
    """Build a valid 2x2 RGBA PNG with pure stdlib."""
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    raw = b"\x00\xff\x00\x00\x00\xff\x00\x00\x00\x00\xff\xff\xff\xff"
    idat = zlib.compress(raw)
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _minimal_wmf_bytes() -> bytes:
    """Build a valid minimal WMF drawing one rectangle."""
    # Placeable header (22 bytes) + standard header (18 bytes) + records
    records = bytearray()
    # META_SETWINDOWORG (0x020B): y=0, x=0
    records += struct.pack("<IHhh", 5, 0x020B, 0, 0)
    # META_SETWINDOWEXT (0x020C): y=100, x=200
    records += struct.pack("<IHhh", 5, 0x020C, 100, 200)
    # META_RECTANGLE (0x041B): bottom=80, right=180, top=10, left=10
    records += struct.pack("<IHhhhh", 7, 0x041B, 80, 180, 10, 10)
    # META_EOF (0x0000)
    records += struct.pack("<IH", 3, 0x0000)

    total_words = 9 + len(records) // 2
    std_hdr = struct.pack("<HHHIHIH", 1, 9, 0x0300, total_words, 0, 7, 0)
    return std_hdr + bytes(records)


def test_rtf_stylesheet_sbasedon_inheritance() -> None:
    rtf = (
        r"{\rtf1\ansi\deff0"
        r"{\fonttbl{\f0 Times New Roman;}{\f1 Arial;}}"
        r"{\colortbl;\red0\green0\blue0;\red17\green54\blue77;}"
        r"{\stylesheet"
        r"{\s0\f0\fs24\sa120 Normal;}"
        r"{\s1\sbasedon0\f1\fs36\b\cf2\outlinelevel0 Heading 1;}"
        r"{\*\cs10\i Emphasis;}}"
        r"\pard\s1 Title Line\par"
        r"\pard\s0 Plain {\cs10 Slanted} End\par}"
    ).encode("ascii")

    doc = run_rtf_import(rtf)
    paras = [b for b in doc.blocks if isinstance(b, Paragraph)]
    assert len(paras) == 2

    title = paras[0]
    assert title.style.named_style == "Heading1"
    assert title.style.space_after_px == 8.0  # inherited from \s0 (\sa120)
    assert title.runs[0].style.font_family == "Arial"
    assert title.runs[0].style.bold is True
    assert title.runs[0].style.color == "#11364d"

    body = paras[1]
    slanted = [r for r in body.runs if "Slanted" in r.text]
    assert slanted and slanted[0].style.italic is True


def test_rtf_headers_footers_live_page_tokens_and_band_anchors() -> None:
    png_hex = _tiny_png_bytes().hex()
    rtf = (
        r"{\rtf1\ansi\deff0\titlepg\headery720\footery720"
        r"{\fonttbl{\f0 Arial;}}"
        r"{\header\pard\ql Page {\field{\*\fldinst PAGE}{\fldrslt 1}}"
        r" of {\field{\*\fldinst NUMPAGES}{\fldrslt 1}}"
        r"{\shp{\*\shpinst\shpleft6000\shpright7800\shptop-150\shpbottom1650"
        r"\shpfhdr1\shpbxmargin\shpbypara\shpwr2"
        r"{\sp{\sn pib}{\sv{\pict\pngblip\picwgoal1800\pichgoal1800 "
        + png_hex
        + r"}}}}{\shprslt\par}}\par}"
        r"{\footer\pard\qc Footer Text\par}"
        r"\pard Body Paragraph\par}"
    ).encode("ascii")

    doc = run_rtf_import(rtf)
    assert doc.section.title_pg is True
    assert doc.section.header_distance_px == 48.0
    assert doc.section.footer_distance_px == 48.0
    assert doc.section.header is not None
    assert doc.section.footer is not None

    # Header image must NOT leak into the main body.
    assert all(not isinstance(b, ImageBlock) for b in doc.blocks)
    header_imgs = [b for b in doc.section.header if isinstance(b, ImageBlock)]
    assert len(header_imgs) == 1
    assert header_imgs[0].anchor is not None
    assert header_imgs[0].anchor.offset_x_px == 400.0
    assert header_imgs[0].anchor.offset_y_px == -10.0

    # Header text contains live page/pages tokens.
    header_text = "".join(
        r.text
        for b in doc.section.header
        if isinstance(b, Paragraph)
        for r in b.runs
    )
    assert "{page}" in header_text
    assert "{pages}" in header_text

    # Band layout applies offset_x_px and offset_y_px for anchored header images.
    doc_no_tp = run_rtf_import(rtf.replace(b"\\titlepg", b""))
    tree2 = create_layout_engine().layout(doc_no_tp)
    placed_hdr = tree2.pages[0].header or ()
    img_pb = [pb for pb in placed_hdr if pb.image is not None]
    assert len(img_pb) == 1
    # Margin left (120px legacy) + offset_x (400px) = 520px.
    assert abs(img_pb[0].x - 520.0) < 0.5


def test_rtf_list_tables_bullets_and_nfc255_suppression() -> None:
    rtf = (
        r"{\rtf1\ansi\deff0"
        r"{\fonttbl{\f0 Arial;}}"
        r"{\*\listtable"
        r"{\list\listtemplateid1{\listlevel\levelnfc255\leveljc0\levelstartat1\levelfollow2"
        r"{\leveltext \'00;}{\levelnumbers;}\fi-360\li720}\listid1}"
        r"{\list\listtemplateid2{\listlevel\levelnfc23\leveljc0\levelstartat1\levelfollow0"
        r"{\leveltext \'01\u-3913 ?;}{\levelnumbers;}\fi-360\li720}\listid2}}"
        r"{\*\listoverridetable"
        r"{\listoverride\listid1\listoverridecount0\ls1}"
        r"{\listoverride\listid2\listoverridecount0\ls2}}"
        r"\pard\ls1\ilvl0 Unnumbered Heading\par"
        r"\pard\ls2\ilvl0{\listtext\pard\plain \u-3913 ?\tab} Bullet Item\par}"
    ).encode("ascii")

    doc = run_rtf_import(rtf)
    assert doc.lists is not None
    assert doc.lists["rtf-list-1"].levels[0].text == ""
    bullet_lvl = doc.lists["rtf-list-2"].levels[0]
    assert bullet_lvl.format == "bullet"
    assert bullet_lvl.bullet_char == "\u2022"


def test_rtf_table_merges_borders_shading_valign_and_late_trowd() -> None:
    rtf = (
        r"{\rtf1\ansi\deff0"
        r"{\fonttbl{\f0 Arial;}}"
        r"{\colortbl;\red0\green0\blue0;\red220\green230\blue240;}"
        r"\trowd\trrh480"
        r"\clmgf\clvertalc\clcbpat2\clbrdrt\brdrs\brdrw20\brdrcf1\cellx3000"
        r"\clmrg\cellx6000"
        r"\pard\intbl Merged Header\cell\pard\intbl\cell\row"
        r"\trowd\trrh360"
        r"\clvmgf\cellx3000\cellx6000"
        r"\pard\intbl Left Tall\cell\pard\intbl Right Top\cell\row"
        r"\trowd\trrh360"
        r"\clvmrg\cellx3000\cellx6000"
        r"\pard\intbl\cell\pard\intbl Right Bottom\cell\row}"
    ).encode("ascii")

    doc = run_rtf_import(rtf)
    tables = [b for b in doc.blocks if isinstance(b, TableBlock)]
    assert len(tables) == 1
    tbl = tables[0]
    assert len(tbl.rows) == 3
    # Row 0 horizontal merge: col_span=2, shading + vertical center + top border.
    assert len(tbl.rows[0].cells) == 1
    c0 = tbl.rows[0].cells[0]
    assert c0.col_span == 2
    assert c0.v_align == "center"
    assert c0.shading == "#dce6f0"
    assert c0.borders is not None and c0.borders.top is not None
    assert tbl.rows[0].props is not None and tbl.rows[0].props.height is not None
    assert tbl.rows[0].props.height.value == 32.0
    # Row 1..2 vertical merge on col 0.
    assert tbl.rows[1].cells[0].row_span == 2
    assert len(tbl.rows[2].cells) == 1


def test_rtf_shp_pib_dedup_and_pdf_data_uri_embedding() -> None:
    png_hex = _tiny_png_bytes().hex()
    rtf = (
        r"{\rtf1\ansi\deff0"
        r"{\fonttbl{\f0 Arial;}}"
        r"\pard Before text "
        r"{\shp{\*\shpinst\shpleft0\shpright3000\shptop0\shpbottom2250"
        r"\shpbxcolumn\shpbypara\shpwr2"
        r"{\sp{\sn pib}{\sv{\pict\pngblip\picwgoal3000\pichgoal2250 "
        + png_hex
        + r"}}}}"
        r"{\shprslt\par{\pict\pngblip\picwgoal3000\pichgoal2250 "
        + png_hex
        + r"}}}"
        r" After text\par}"
    ).encode("ascii")

    doc = run_rtf_import(rtf)
    imgs = [b for b in doc.blocks if isinstance(b, ImageBlock)]
    assert len(imgs) == 1
    assert imgs[0].anchor is not None
    assert imgs[0].wrap == "square"
    assert imgs[0].width_px == 200.0
    assert imgs[0].height_px == 150.0

    # Exporting to PDF MUST decode and embed data:image/png;base64,... URIs.
    pdf_bytes = run_export(doc, "pdf").bytes
    pdf = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    assert sum(len(p.get_images()) for p in pdf) == 1


def test_rtf_wmetafile_converts_to_shape_block() -> None:
    wmf_hex = _minimal_wmf_bytes().hex()
    rtf = (
        r"{\rtf1\ansi\deff0"
        r"{\fonttbl{\f0 Arial;}}"
        r"\pard{\pict\wmetafile8\picwgoal3000\pichgoal1500 "
        + wmf_hex
        + r"}\par}"
    ).encode("ascii")

    doc = run_rtf_import(rtf)
    shapes = [b for b in doc.blocks if isinstance(b, ShapeBlock)]
    assert len(shapes) == 1
    assert shapes[0].width_px == 200.0
    assert shapes[0].height_px == 100.0


def test_rtf_fcharset_named_chars_tabs_footnotes_symbol_and_nouicompat() -> None:
    # cp1254 Turkish: \xf0 = ğ, \xfe = ş, \xdd = İ
    rtf = (
        r"{\rtf1\ansi\ansicpg1252\deff0\nouicompat"
        r"{\fonttbl{\f0\fcharset0 Arial;}{\f1\fcharset162 Arial Tur;}}"
        r"\pard\tqr\tldot\tx7200"
        r"{\f1\'ddstanbul\'f0\'fe}\tab "
        r"patient\rquote s\emdash note{\footnote\pard Footnote body\par} "
        r"{\field{\*\fldinst SYMBOL 65 \f \"Symbol\"}{\fldrslt A}} "
        r"{\caps loud}{\scaps small}{\super 2}{\v secret}\par}"
    ).encode("ascii")

    doc = run_rtf_import(rtf)
    # \nouicompat defaults to 1.0in (96px) L/R margins.
    assert doc.section.margin_px.left == 96.0
    assert doc.section.margin_px.right == 96.0

    paras = [b for b in doc.blocks if isinstance(b, Paragraph)]
    assert len(paras) == 1
    p = paras[0]
    full = "".join(r.text for r in p.runs)
    assert "\u0130stanbul\u011f\u015f" in full
    assert "patient\u2019s\u2014note" in full
    assert "\u0391" in full  # Greek Capital Alpha from SYMBOL 65 \f "Symbol"
    assert "secret" not in full  # \v hidden text suppressed

    assert p.style.tab_stops is not None and len(p.style.tab_stops) == 1
    assert p.style.tab_stops[0].align == "right"
    assert p.style.tab_stops[0].leader == "dot"
    assert p.style.tab_stops[0].pos_px == 480.0

    assert any(r.style.caps for r in p.runs if "loud" in r.text)
    assert any(r.style.small_caps for r in p.runs if "small" in r.text)
    assert any(r.style.vertical_align == "super" for r in p.runs if r.text == "2")

    assert doc.footnotes is not None and "fn1" in doc.footnotes
    fn_text = "".join(
        r.text for b in doc.footnotes["fn1"] if isinstance(b, Paragraph) for r in b.runs
    )
    assert "Footnote body" in fn_text
