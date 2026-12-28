# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for SVG vector decoding, ODF charts, ODF vector shapes, and ODF clip/contour."""

from __future__ import annotations

import gzip
import io
import struct
import zipfile
import zlib

from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.odt.import_odt import run_odt_import
from solidwriting.formats.svg_shapes import svg_to_shape_block
from solidwriting.model.document import ImageBlock, ShapeBlock


def _tiny_png() -> bytes:
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(tag: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(tag + payload) & 0xFFFFFFFF
        return struct.pack(">I", len(payload)) + tag + payload + struct.pack(">I", crc)

    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    raw = b"\x00\xff\x00\x00\x00\xff\x00\x00\x00\x00\xff\xff\xff\xff"
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _make_odt(
    content_body: str,
    *,
    auto_styles: str = "",
    extra_files: dict[str, bytes] | None = None,
) -> bytes:
    content_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
        'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
        'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0" '
        'xmlns:xlink="http://www.w3.org/1999/xlink" '
        'office:version="1.3">'
        f"<office:automatic-styles>{auto_styles}</office:automatic-styles>"
        f"<office:body><office:text>{content_body}</office:text></office:body>"
        "</office:document-content>"
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        zf.writestr("content.xml", content_xml.encode("utf-8"))
        for name, data in (extra_files or {}).items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_svg_to_shape_block_renders_paths_gradients_and_text() -> None:
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 120 60">'
        "<defs>"
        '<linearGradient id="g0" x1="0%" y1="0%" x2="100%" y2="0%">'
        '<stop offset="0%" stop-color="#1a73e8"/>'
        '<stop offset="100%" stop-color="#34a853"/>'
        "</linearGradient>"
        "</defs>"
        '<rect x="5" y="5" width="50" height="30" rx="4" fill="url(#g0)" stroke="#222"/>'
        '<path d="M65 10 Q85 0 105 10 A10 10 0 01105 40 Z" fill="#ea4335"/>'
        '<text x="10" y="52" font-size="10">Vector</text>'
        "</svg>"
    )
    shape = svg_to_shape_block("svg-1", gzip.compress(svg.encode("utf-8")), 240.0, 120.0)
    assert shape is not None
    assert shape.group is not None
    assert len(shape.group.children) == 3
    rect_child = shape.group.children[0].shape
    assert rect_child.geometry.preset == "roundRect"
    assert rect_child.fill_extra_xml is not None and "a:gradFill" in rect_child.fill_extra_xml


def test_odt_svg_only_frame_imports_as_vector_shape() -> None:
    svg_bytes = (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 50">'
        b'<circle cx="25" cy="25" r="20" fill="#218ae3"/>'
        b'<rect x="55" y="10" width="35" height="30" fill="#293036"/>'
        b"</svg>"
    )
    body = (
        "<text:p>"
        '<draw:frame text:anchor-type="as-char" svg:width="2in" svg:height="1in">'
        '<draw:image xlink:href="Pictures/logo.svg"/>'
        "</draw:frame>"
        "</text:p>"
    )
    res = run_odt_import(_make_odt(body, extra_files={"Pictures/logo.svg": svg_bytes}))
    shapes = [b for b in res.doc.blocks if isinstance(b, ShapeBlock)]
    assert len(shapes) == 1
    assert shapes[0].group is not None and len(shapes[0].group.children) == 2
    assert not any(w.code == "odt-drawing-skipped" for w in res.warnings)
    pdf = run_export(res.doc, "pdf").bytes
    assert pdf.startswith(b"%PDF")


def test_odt_embedded_office_chart_imports_as_vector_shape() -> None:
    chart_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<office:document-content '
        b'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        b'xmlns:chart="urn:oasis:names:tc:opendocument:xmlns:chart:1.0" '
        b'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        b'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        b'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        b'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
        b'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0">'
        b"<office:automatic-styles>"
        b'<style:style style:name="s1" style:family="chart">'
        b'<style:graphic-properties draw:fill-color="#4472c4"/>'
        b"</style:style>"
        b"</office:automatic-styles>"
        b"<office:body><office:chart>"
        b'<chart:chart chart:class="chart:bar">'
        b"<chart:title><text:p>Quarterly Sales</text:p></chart:title>"
        b'<chart:legend chart:legend-position="bottom"/>'
        b"<chart:plot-area>"
        b'<chart:axis chart:dimension="x">'
        b'<chart:categories table:cell-range-address="local-table.$A$2:.$A$3"/>'
        b"</chart:axis>"
        b'<chart:axis chart:dimension="y"><chart:grid chart:class="major"/></chart:axis>'
        b'<chart:series chart:style-name="s1" '
        b'chart:label-cell-address="local-table.$B$1" '
        b'chart:values-cell-range-address="local-table.$B$2:.$B$3"/>'
        b"</chart:plot-area>"
        b'<table:table table:name="local-table">'
        b"<table:table-row><table:table-cell/>"
        b"<table:table-cell><text:p>Rev</text:p></table:table-cell></table:table-row>"
        b"<table:table-row><table:table-cell><text:p>Q1</text:p></table:table-cell>"
        b'<table:table-cell office:value="120">'
        b"<text:p>120</text:p></table:table-cell></table:table-row>"
        b"<table:table-row><table:table-cell><text:p>Q2</text:p></table:table-cell>"
        b'<table:table-cell office:value="185">'
        b"<text:p>185</text:p></table:table-cell></table:table-row>"
        b"</table:table>"
        b"</chart:chart></office:chart></office:body></office:document-content>"
    )
    body = (
        "<text:p>"
        '<draw:frame text:anchor-type="as-char" svg:width="4in" svg:height="2.5in">'
        '<draw:object xlink:href="./Object 1"/>'
        "</draw:frame>"
        "</text:p>"
    )
    res = run_odt_import(_make_odt(body, extra_files={"Object 1/content.xml": chart_xml}))
    shapes = [b for b in res.doc.blocks if isinstance(b, ShapeBlock)]
    assert len(shapes) == 1
    assert shapes[0].group is not None and len(shapes[0].group.children) >= 5
    assert not any(w.code == "odt-math-object-skipped" for w in res.warnings)
    pdf = run_export(res.doc, "pdf").bytes
    assert pdf.startswith(b"%PDF")


def test_odt_vector_primitives_and_ooxml_presets() -> None:
    auto_styles = (
        '<style:style style:name="gr1" style:family="graphic">'
        '<style:graphic-properties draw:fill="solid" draw:fill-color="#336699" '
        'draw:stroke="solid" svg:stroke-color="#112233" svg:stroke-width="2pt"/>'
        "</style:style>"
    )
    body = (
        "<text:p>"
        '<draw:rect draw:style-name="gr1" text:anchor-type="paragraph" '
        'svg:x="0.5in" svg:y="0.2in" svg:width="1in" svg:height="0.5in" draw:corner-radius="6pt"/>'
        '<draw:ellipse draw:style-name="gr1" text:anchor-type="paragraph" '
        'svg:x="2in" svg:y="0.2in" svg:width="0.8in" svg:height="0.8in"/>'
        '<draw:line draw:style-name="gr1" text:anchor-type="paragraph" '
        'svg:x1="0in" svg:y1="1in" svg:x2="3in" svg:y2="1.5in"/>'
        '<draw:polygon draw:style-name="gr1" text:anchor-type="paragraph" '
        'svg:x="0in" svg:y="2in" svg:width="1in" svg:height="1in" '
        'svg:viewBox="0 0 100 100" draw:points="0,100 50,0 100,100"/>'
        '<draw:path draw:style-name="gr1" text:anchor-type="paragraph" '
        'svg:x="1.5in" svg:y="2in" svg:width="1in" svg:height="1in" '
        'svg:viewBox="0 0 100 100" svg:d="M0 50 Q50 0 100 50 Z"/>'
        '<draw:connector draw:style-name="gr1" text:anchor-type="paragraph" '
        'svg:x1="0in" svg:y1="0in" svg:x2="2in" svg:y2="1in" '
        'svg:viewBox="0 0 200 100" svg:d="M0 0 L100 0 L100 100 L200 100"/>'
        '<draw:custom-shape draw:style-name="gr1" text:anchor-type="paragraph" '
        'svg:x="3in" svg:y="2in" svg:width="1in" svg:height="1in">'
        '<draw:enhanced-geometry draw:type="ooxml-star5"/>'
        "</draw:custom-shape>"
        "</text:p>"
    )
    res = run_odt_import(_make_odt(body, auto_styles=auto_styles))
    shapes = [b for b in res.doc.blocks if isinstance(b, ShapeBlock)]
    assert len(shapes) == 7
    assert shapes[0].geometry.preset == "roundRect"
    assert shapes[1].geometry.preset == "ellipse"
    assert shapes[2].geometry.custom is not None
    assert shapes[3].geometry.custom is not None
    assert shapes[4].geometry.custom is not None
    assert shapes[5].geometry.custom is not None
    assert shapes[6].geometry.preset == "star5"


def test_odt_fo_clip_and_contour_polygon_wrap() -> None:
    auto_styles = (
        '<style:style style:name="fr1" style:family="graphic">'
        '<style:graphic-properties style:horizontal-pos="from-left" '
        'style:horizontal-rel="paragraph" style:vertical-pos="from-top" '
        'style:vertical-rel="paragraph" style:wrap="parallel" '
        'style:run-through="foreground" fo:clip="rect(12px, 24px, 12px, 24px)"/>'
        "</style:style>"
    )
    body = (
        "<text:p>"
        '<draw:frame draw:style-name="fr1" text:anchor-type="paragraph" '
        'svg:x="0in" svg:y="0in" svg:width="120px" svg:height="96px">'
        '<draw:image xlink:href="Pictures/pic.png"/>'
        '<draw:contour-polygon svg:viewBox="0 0 100 100" draw:points="0,0 100,0 50,100"/>'
        "</draw:frame>"
        "Wrapping body text.</text:p>"
    )
    res = run_odt_import(
        _make_odt(body, auto_styles=auto_styles, extra_files={"Pictures/pic.png": _tiny_png()})
    )
    imgs = [b for b in res.doc.blocks if isinstance(b, ImageBlock)]
    assert len(imgs) == 1
    assert imgs[0].crop is not None
    assert imgs[0].crop.top > 0.0 and imgs[0].crop.left > 0.0
    assert imgs[0].wrap_xml is not None and "wp:wrapPolygon" in imgs[0].wrap_xml


def test_odt_caption_frame_with_annotation_unpacks_nested_figure() -> None:
    body = (
        "<text:p>"
        '<draw:frame text:anchor-type="paragraph" svg:width="4in">'
        '<draw:text-box fo:min-height="2in">'
        "<text:p>"
        '<draw:frame text:anchor-type="paragraph" svg:width="4in" svg:height="2in">'
        '<draw:image xlink:href="Pictures/fig.png"/>'
        "</draw:frame>"
        'Figure <text:sequence text:name="Illustration">1</text:sequence>: Caption'
        "</text:p>"
        "</draw:text-box>"
        "</draw:frame>"
        "<office:annotation><text:p>Note</text:p></office:annotation>"
        "</text:p>"
    )
    res = run_odt_import(_make_odt(body, extra_files={"Pictures/fig.png": _tiny_png()}))
    imgs = [b for b in res.doc.blocks if isinstance(b, ImageBlock)]
    assert len(imgs) == 1
    assert imgs[0].anchor is None


def test_odt_office_annotation_does_not_leak_into_body_text() -> None:
    body = (
        "<text:p>100 Par"
        "<office:annotation>"
        "<dc:creator>Reviewer</dc:creator>"
        "<dc:date>2026-12-28T00:00:00</dc:date>"
        "<text:p>Comment text</text:p>"
        "</office:annotation>"
        "agraphs"
        "<office:annotation-end/>"
        "</text:p>"
    )
    res = run_odt_import(_make_odt(body))
    text = " ".join(
        "".join(r.text for r in b.runs)
        for b in res.doc.blocks
        if hasattr(b, "runs")
    )
    assert "100 Paragraphs" in text
    assert "Reviewer" not in text
    assert "Comment text" not in text

