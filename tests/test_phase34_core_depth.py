# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for shape gradients/patterns/shadows, contour wrap, justify shrink,
and Qt Screen-vs-PDF parity."""

from __future__ import annotations

import os
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.pdf.font_resolver import register_builtin_fonts, resolve_font
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.layout.engine import create_layout_engine
from solidwriting.layout.metrics import swap_measure_context
from solidwriting.layout.shape_effects import (
    ParsedGradientFill,
    ParsedPatternFill,
    gradient_endpoints,
    parse_shape_effect_xml,
    parse_shape_fill_xml,
    pattern_lines,
)
from solidwriting.layout.wrap_geometry import (
    parse_wrap_xml,
    polygon_horizontal_span,
    scale_wrap_polygon,
)
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    ImageAnchor,
    ImageBlock,
    PageMargins,
    Paragraph,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeFillNone,
    ShapeGeometry,
    ShapeStrokeSolid,
    TableBlock,
    TableCell,
    TableFloat,
    TablePreferredWidth,
    TableRow,
)


def _page_section(width: float = 500.0, height: float = 700.0) -> SectionProps:
    return SectionProps(
        page_width_px=width,
        page_height_px=height,
        margin_px=PageMargins(top=48.0, right=48.0, bottom=48.0, left=48.0),
    )


def test_shape_effects_gradient_pattern_and_outer_shadow_parsing() -> None:
    grad_xml = (
        "<a:gradFill>"
        "<a:gsLst>"
        '<a:gs pos="0"><a:srgbClr val="112233"/></a:gs>'
        '<a:gs pos="100000"><a:srgbClr val="445566"><a:alpha val="50000"/></a:srgbClr></a:gs>'
        "</a:gsLst>"
        '<a:lin ang="5400000"/>'
        "</a:gradFill>"
    )
    gf = parse_shape_fill_xml(grad_xml)
    assert isinstance(gf, ParsedGradientFill)
    assert gf.kind == "linear"
    assert abs(gf.angle_deg - 90.0) < 1e-3
    assert len(gf.stops) == 2
    assert gf.stops[0].color == "#112233" and gf.stops[0].alpha == 1.0
    assert gf.stops[1].color == "#445566" and abs(gf.stops[1].alpha - 0.5) < 1e-3
    gx0, gy0, gx1, gy1 = gradient_endpoints(90.0, 10.0, 20.0, 100.0, 40.0)
    assert abs(gx0 - gx1) < 1e-6 and abs((gy1 - gy0) - 40.0) < 1e-6

    radial_xml = (
        "<a:gradFill>"
        '<a:gsLst><a:gs pos="0"><a:schemeClr val="accent1"/></a:gs>'
        '<a:gs pos="100000"><a:srgbClr val="ffffff"/></a:gs></a:gsLst>'
        '<a:path path="circle"/>'
        "</a:gradFill>"
    )
    rf = parse_shape_fill_xml(radial_xml)
    assert isinstance(rf, ParsedGradientFill) and rf.kind == "radial"

    patt_xml = (
        '<a:pattFill prst="dnDiag">'
        '<a:fgClr><a:srgbClr val="223344"/></a:fgClr>'
        '<a:bgClr><a:srgbClr val="eef0f2"/></a:bgClr>'
        "</a:pattFill>"
    )
    pf = parse_shape_fill_xml(patt_xml)
    assert isinstance(pf, ParsedPatternFill)
    assert pf.preset == "dnDiag" and pf.fg_color == "#223344" and pf.bg_color == "#eef0f2"
    assert len(pattern_lines("dnDiag", 0.0, 0.0, 60.0, 30.0)) > 0

    shdw_xml = (
        "<a:effectLst>"
        '<a:outerShdw blurRad="38100" dist="38100" dir="2700000">'
        '<a:srgbClr val="000000"><a:alpha val="40000"/></a:srgbClr>'
        "</a:outerShdw>"
        "</a:effectLst>"
    )
    sh = parse_shape_effect_xml(shdw_xml)
    assert sh is not None
    assert sh.dx_px > 2.0 and sh.dy_px > 2.0 and sh.blur_px > 3.0
    assert sh.color == "#000000" and abs(sh.alpha - 0.4) < 1e-3


def test_wrap_top_and_bottom_contour_polygon_and_table_float_margins() -> None:
    # 1. wp:wrapTopAndBottom must drop text completely below a narrow centered image.
    img = ImageBlock(
        id="im1",
        revision=0,
        src=(
            "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwC"
            "AAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
        ),
        width_px=80.0,
        height_px=60.0,
        align="left",
        anchor=ImageAnchor(
            rel_from_h="margin",
            rel_from_v="margin",
            offset_x_px=150.0,
            offset_y_px=0.0,
            behind=False,
        ),
        wrap="square",
        wrap_xml='<wp:wrapTopAndBottom distT="0" distB="95250"/>',
    )
    para = Paragraph(
        id="p1",
        revision=0,
        runs=(Run(text="Below top-and-bottom float", style=DEFAULT_CHAR_STYLE),),
        style=DEFAULT_PARA_STYLE,
    )
    doc = Document(section=_page_section(), blocks=(img, para))
    tree = create_layout_engine().layout(doc)
    p_pb = next(pb for pb in tree.pages[0].blocks if pb.block_id == "p1")
    # Image is 60px tall + 10px distB -> paragraph starts at >= 48 + 70 = 118px.
    assert p_pb.y >= 117.0

    # 2. Triangular wp:wrapTight polygon widens with y, so lower lines indent further right.
    tri_xml = (
        '<wp:wrapTight wrapText="bothSides" distL="0" distR="95250">'
        "<wp:wrapPolygon>"
        '<wp:start x="0" y="0"/>'
        '<wp:lineTo x="5400" y="0"/>'
        '<wp:lineTo x="21600" y="21600"/>'
        '<wp:lineTo x="0" y="21600"/>'
        '<wp:lineTo x="0" y="0"/>'
        "</wp:wrapPolygon>"
        "</wp:wrapTight>"
    )
    info = parse_wrap_xml(tri_xml)
    assert info is not None and info.mode == "tight" and info.polygon_norm is not None
    scaled = scale_wrap_polygon(info.polygon_norm, 0.0, 0.0, 100.0, 100.0)
    top_span = polygon_horizontal_span(scaled, 0.0, 10.0)
    bot_span = polygon_horizontal_span(scaled, 85.0, 95.0)
    assert top_span is not None and bot_span is not None
    assert top_span[1] < 40.0 and bot_span[1] > 90.0

    # 3. Floating table honors explicit rightFromText horizontal clearance.
    fp = TableFloat(
        horz_anchor="margin",
        vert_anchor="margin",
        left_offset_px=0.0,
        top_offset_px=0.0,
        right_from_text_px=30.0,
    )
    cell_p = Paragraph(
        id="cp1",
        revision=0,
        runs=(Run(text="Cell", style=DEFAULT_CHAR_STYLE),),
        style=DEFAULT_PARA_STYLE,
    )
    tbl = TableBlock(
        id="t1",
        revision=0,
        rows=(TableRow(cells=(TableCell(id="c1", blocks=(cell_p,)),)),),
        preferred_width=TablePreferredWidth(type="px", value=100.0),
        float_props=fp,
    )
    body_p = Paragraph(
        id="bp1",
        revision=0,
        runs=(Run(text="Text wrapping beside floating table", style=DEFAULT_CHAR_STYLE),),
        style=DEFAULT_PARA_STYLE,
    )
    tree_tbl = create_layout_engine().layout(
        Document(section=_page_section(), blocks=(tbl, body_p))
    )
    bp_pb = next(pb for pb in tree_tbl.pages[0].blocks if pb.block_id == "bp1")
    # Margin 48 + table 100 + rightFromText 30 = 178px.
    assert bp_pb.x + bp_pb.lines[0].fragments[0].x >= 177.0


def test_justify_space_compression_pulls_narrow_overflow_onto_line() -> None:
    register_builtin_fonts()
    install_measure_host()
    prev = swap_measure_context(PdfMeasureContext())
    try:
        # Construct a justified paragraph where one extra short word overflows by < 25% of spaces.
        style_j = replace(
            DEFAULT_PARA_STYLE,
            align="justify",
            line_height=1.15,
            space_before_px=0.0,
            space_after_px=0.0,
        )
        style_l = replace(
            DEFAULT_PARA_STYLE,
            align="left",
            line_height=1.15,
            space_before_px=0.0,
            space_after_px=0.0,
        )
        text = "one two three four five six seven eight nine ten eleven twelve thirteen fourteen"
        cs = replace(DEFAULT_CHAR_STYLE, font_family="Arimo", font_size_px=16.0)
        # Find a width where left-aligned wraps to 2 lines with small overflow (~5px) so
        # justify 25% space compression pulls a word back with negative word_spacing_px.
        found_compressed = False
        engine = create_layout_engine()
        for width in range(280, 440, 2):
            sec = SectionProps(
                page_width_px=float(width + 96),
                page_height_px=600.0,
                margin_px=PageMargins(top=48.0, right=48.0, bottom=48.0, left=48.0),
            )
            p_l = Paragraph(id="pl", revision=0, runs=(Run(text=text, style=cs),), style=style_l)
            p_j = Paragraph(id="pj", revision=0, runs=(Run(text=text, style=cs),), style=style_j)
            tl = engine.layout(Document(section=sec, blocks=(p_l,)))
            tj = engine.layout(
                Document(
                    section=sec,
                    blocks=(p_j,),
                    compat_legacy_flags=(("wpJustification", None),),
                )
            )
            l0_j = tj.pages[0].blocks[0].lines[0]
            l0_l = tl.pages[0].blocks[0].lines[0]
            ws = [f.word_spacing_px for f in l0_j.fragments if f.word_spacing_px is not None]
            if ws and any(v < 0 for v in ws):
                assert len("".join(f.text for f in l0_j.fragments)) > len(
                    "".join(f.text for f in l0_l.fragments)
                )
                rightmost = max(f.x + f.width for f in l0_j.fragments)
                assert rightmost <= float(width) + 0.5
                found_compressed = True
                break
        assert found_compressed
    finally:
        swap_measure_context(prev)


def test_screen_qt_vs_pdf_parity_for_gradients_shadows_and_synthetic_styles() -> None:
    import numpy as np
    import pymupdf
    from PySide6.QtGui import QImage
    from PySide6.QtWidgets import QApplication

    from solidwriting.ui.main_window import _load_bundled_faces
    from solidwriting.ui.qt_canvas import QPainterPaintSurface
    from solidwriting.ui.renderer import PaintInputs, paint_page
    from tools.render_parity_metrics import compare_rgb_arrays

    _app = QApplication.instance() or QApplication([])
    register_builtin_fonts()
    _load_bundled_faces()
    install_measure_host()
    prev = swap_measure_context(PdfMeasureContext())
    try:
        # Verify single-face CJK resolves with synthetic bold + italic flags.
        cjk_bi = resolve_font("Noto Sans SC", bold=True, italic=True)
        assert cjk_bi.synth_bold is True and cjk_bi.synth_italic is True

        grad_shape = ShapeBlock(
            id="s1",
            revision=0,
            geometry=ShapeGeometry(preset="roundRect"),
            width_px=240.0,
            height_px=72.0,
            align="left",
            fill=ShapeFillNone(),
            stroke=ShapeStrokeSolid(color="#224466", width_pt=1.5),
            fill_extra_xml=(
                "<a:gradFill><a:gsLst>"
                '<a:gs pos="0"><a:srgbClr val="3b82f6"/></a:gs>'
                '<a:gs pos="100000"><a:srgbClr val="1e3a8a"/></a:gs>'
                '</a:gsLst><a:lin ang="0"/></a:gradFill>'
            ),
            effect_extra_xml=(
                '<a:effectLst><a:outerShdw blurRad="38100" dist="50800" dir="2700000">'
                '<a:srgbClr val="000000"><a:alpha val="35000"/></a:srgbClr>'
                "</a:outerShdw></a:effectLst>"
            ),
        )
        p1 = Paragraph(
            id="p1",
            revision=0,
            runs=(
                Run(
                    text=(
                        "Justified screen-vs-PDF parity verification paragraph "
                        "with multiple words."
                    ),
                    style=replace(DEFAULT_CHAR_STYLE, font_family="Arimo", font_size_px=15.0),
                ),
            ),
            style=replace(
                DEFAULT_PARA_STYLE,
                align="justify",
                line_height=1.15,
                space_before_px=12.0,
                space_after_px=8.0,
            ),
        )
        p_cjk = Paragraph(
            id="p2",
            revision=0,
            runs=(
                Run(
                    text="中文粗斜体测试",
                    style=replace(
                        DEFAULT_CHAR_STYLE,
                        font_family="Noto Sans SC",
                        font_size_px=16.0,
                        bold=True,
                        italic=True,
                    ),
                ),
            ),
            style=DEFAULT_PARA_STYLE,
        )
        doc = Document(section=_page_section(480.0, 400.0), blocks=(grad_shape, p1, p_cjk))
        pdf_bytes = run_export(doc, "pdf").bytes
        assert pdf_bytes.startswith(b"%PDF")

        tree = create_layout_engine().layout(doc)
        page0 = tree.pages[0]
        scale = 150.0 / 96.0
        w_px = int(round(page0.width_px * scale))
        h_px = int(round(page0.height_px * scale))
        img = QImage(w_px, h_px, QImage.Format.Format_RGBA8888)
        img.fill(0xFFFFFFFF)
        surf = QPainterPaintSurface(img)
        paint_page(surf, page0, PaintInputs(scale=scale))
        surf.end()

        qt_rgb = (
            np.frombuffer(img.constBits(), dtype=np.uint8)
            .reshape((h_px, img.bytesPerLine() // 4, 4))[:, :w_px, :3]
            .copy()
        )
        pdf_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        pix = pdf_doc[0].get_pixmap(dpi=150, alpha=False)
        pdf_rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape((pix.height, pix.width, 3))
        pdf_doc.close()

        mh = min(qt_rgb.shape[0], pdf_rgb.shape[0])
        mw = min(qt_rgb.shape[1], pdf_rgb.shape[1])
        metrics = compare_rgb_arrays(pdf_rgb[:mh, :mw], qt_rgb[:mh, :mw])
        assert metrics.ssim_mean >= 0.92, (
            f"Screen-vs-PDF SSIM too low: {metrics.ssim_mean:.4f}"
        )
        assert metrics.delta_e_mean <= 3.0, (
            f"Screen-vs-PDF deltaE too high: {metrics.delta_e_mean:.2f}"
        )
    finally:
        swap_measure_context(prev)
