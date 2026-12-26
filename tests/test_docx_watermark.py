# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""OOXML's text watermark (Design > Watermark) round trip.

OOXML's watermark is a VML shape (``v:textpath``) that a header part carries
behind the page (ECMA-376 Part 4). solidwriting would import it as a stray
``shape`` block and DROP it on export (a real data-loss gap). It is now hoisted
out of the block stream onto ``Document.watermark`` and re-emitted as a VML
shape in every header part, so an imported watermark survives a save.

The canvas renderers do not draw it yet (the frozen render pipeline has no
watermark pass), so these tests pin the ROUND TRIP only - the model field and
the exported VML - matching how the format-revisions work preserved what OOXML
wrote without fabricating a renderer."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    header_part_xml,
    make_docx,
    rels_xml,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx

# OOXML's own watermark shape: a v:shapetype + v:shape with a v:textpath, and
# the PowerPlusWaterMarkObject id OOXML writes. Rotation 315 gives a diagonal watermark;
# v:fill opacity .5 gives a semitransparent fill.
_WM_VML = (
    "<w:p><w:r><w:rPr><w:noProof/></w:rPr><w:pict>"
    '<v:shapetype id="_x0000_t136" coordsize="21600,21600" o:spt="136" '
    'path="m0,0l21600,0m0,21600l21600,21600e">'
    '<v:path textpathok="t"/><v:textpath on="t" fitshape="t"/></v:shapetype>'
    '<v:shape id="PowerPlusWaterMarkObject1" type="#_x0000_t136" '
    'style="position:absolute;width:468.0pt;height:113.5pt;rotation:315;'
    'z-index:-251654144;mso-position-horizontal:center;'
    'mso-position-horizontal-relative:margin;mso-position-vertical:center;'
    'mso-position-vertical-relative:margin" o:allowincell="f" fillcolor="#c0c0c0" '
    'stroked="f">'
    '<v:fill opacity=".5"/>'
    '<v:textpath style="font-family:&quot;Calibri&quot;;font-size:1pt" string="DRAFT"/>'
    "</v:shape></w:pict></w:r></w:p>"
)


def _header_with(body: str) -> str:
    """A w:hdr part carrying VML, with the v:/o: namespaces OOXML declares."""
    return header_part_xml(body).replace(
        "<w:hdr ",
        '<w:hdr xmlns:v="urn:schemas-microsoft-com:vml" '
        'xmlns:o="urn:schemas-microsoft-com:office:office" ',
    )


def _docx_with_header(header_body: str, body_text: str = "body") -> bytes:
    """A docx whose body sectPr references one header part."""
    parts = {
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(
            f"<w:p><w:r><w:t>{body_text}</w:t></w:r></w:p>"
            '<w:sectPr><w:headerReference w:type="default" r:id="rH0"/>'
            '<w:pgSz w:w="12240" w:h="15840"/></w:sectPr>'
        ),
        "word/_rels/document.xml.rels": rels_xml(
            [RelSpec(id="rH0", type=REL_TYPES.header, target="header0.xml")]
        ),
        "word/header0.xml": _header_with(header_body),
    }
    return make_docx(parts)


# ---------------------------------------------------------------------------


def test_reads_a_word_watermark_into_the_document_model() -> None:
    r"""
    "reads a OOXML watermark into Document.watermark, hoisted out of the blocks"
    """
    r = run_import(_docx_with_header(_WM_VML))
    wm = r.doc.watermark
    assert wm is not None
    assert wm.text == "DRAFT"
    assert wm.font == "Calibri"
    assert wm.color_hex == "#c0c0c0"
    assert wm.diagonal is True
    assert wm.semitransparent is True


def test_the_watermark_is_hoisted_out_of_the_header_blocks() -> None:
    r"""
    "the watermark shape does NOT remain a body block (it is document-wide)"
    """
    r = run_import(_docx_with_header(_WM_VML))
    # The header still has the (now empty) paragraph the watermark run sat in,
    # but NO shape block: the watermark was lifted to Document.watermark.
    assert r.doc.watermark is not None
    if r.doc.section.header:
        for block in r.doc.section.header:
            assert block.kind != "shape"


def test_a_document_without_a_watermark_keeps_none() -> None:
    r"""
    "a header with no watermark leaves Document.watermark unset"
    """
    r = run_import(
        _docx_with_header("<w:p><w:r><w:t>head</w:t></w:r></w:p>", body_text="plain")
    )
    assert r.doc.watermark is None


def test_export_re_emits_the_watermark_vml_in_the_header() -> None:
    r"""
    "export re-emits the watermark as a VML shape in the header part"
    """
    r = run_import(_docx_with_header(_WM_VML))
    out = write_docx(r.doc)
    with zipfile.ZipFile(io.BytesIO(out.bytes)) as z:
        headers = [n for n in z.namelist() if n.startswith("word/header")]
        assert headers, "expected a header part"
        xml = z.read(headers[0]).decode("utf-8")
    assert "PowerPlusWaterMarkObject" in xml
    assert "v:textpath" in xml
    assert 'string="DRAFT"' in xml


def test_the_watermark_round_trips_idempotently() -> None:
    r"""
    "the watermark round trips: import -> export -> import keeps the same value"
    """
    r1 = run_import(_docx_with_header(_WM_VML))
    wm1 = r1.doc.watermark
    assert wm1 is not None
    # Re-import the EXPORTED package; the watermark must survive a second pass.
    r2 = run_import(write_docx(r1.doc).bytes)
    wm2 = r2.doc.watermark
    assert wm2 is not None
    assert wm2.text == wm1.text
    assert wm2.font == wm1.font
    assert wm2.color_hex == wm1.color_hex
    assert wm2.diagonal == wm1.diagonal
    assert wm2.semitransparent == wm1.semitransparent


def test_a_non_watermark_header_wordart_is_not_hoisted() -> None:
    r"""
    "header WordArt that is NOT OOXML's watermark shape is left alone"
    """
    # A v:shape with a textpath but a NON-watermark id and NOT centred: this is
    # ordinary header WordArt, not Design > Watermark, so it must not be lifted.
    wordart = (
        "<w:p><w:r><w:pict>"
        '<v:shape id="WordArt_Something" style="position:absolute;width:100pt;'
        'height:50pt" fillcolor="#ff0000" stroked="f">'
        '<v:textpath on="t" fitshape="t" string="LOGO"/>'
        "</v:shape></w:pict></w:r></w:p>"
    )
    r = run_import(_docx_with_header(wordart, body_text="art"))
    assert r.doc.watermark is None
