# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for capture-only round trips of unsupported DrawingML shape fills
(``a:gradFill`` / ``a:pattFill``) and effects (``a:effectLst`` / ``a:effectDag``).

The subtrees are kept verbatim in ``ShapeBlock.fill_extra_xml`` /
``effect_extra_xml`` and re-emitted in schema position by the writer; the
painter does not render them yet. No Qt, no I/O beyond in-memory zip
read/write through :mod:`zipfile`."""

from __future__ import annotations

# ruff: noqa: E501 - verbatim XML fixture literals; one attribute per line.
import io
import itertools
import zipfile
from dataclasses import replace

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    Document,
    PageMargins,
    SectionProps,
    ShapeBlock,
    ShapeFillSolid,
    ShapeGeometry,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = itertools.count()


def shape(**patch: object) -> ShapeBlock:
    base = ShapeBlock(
        id=f"s{next(_n)}",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=96,
        height_px=96,
        align="left",
    )
    return replace(base, **patch) if patch else base  # type: ignore[arg-type]


def doc_of(s: ShapeBlock) -> Document:
    return Document(section=SECTION, blocks=(s,))


def round_trip(doc: Document) -> Document:
    return run_import(write_docx(doc).bytes).doc


def exported_doc_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def first_shape(d: Document) -> ShapeBlock:
    s = next((b for b in d.blocks if isinstance(b, ShapeBlock)), None)
    assert s is not None
    return s


# ---------------------------------------------------------------------------


def test_grad_fill_two_stop_linear_round_trips_capture_only() -> None:
    r"""
    "a two-stop linear a:gradFill round-trips verbatim (capture-only)"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="Grad"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
            <a:gradFill><a:gsLst><a:gs pos="0"><a:srgbClr val="FF0000"/></a:gs><a:gs pos="100000">\
<a:srgbClr val="0000FF"/></a:gs></a:gsLst>\
<a:lin ang="5400000" scaled="1"/></a:gradFill>
          </wps:spPr><wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    grad = (
        '<a:gradFill><a:gsLst><a:gs pos="0"><a:srgbClr val="FF0000"></a:srgbClr></a:gs>'
        '<a:gs pos="100000"><a:srgbClr val="0000FF"></a:srgbClr></a:gs></a:gsLst>'
        '<a:lin ang="5400000" scaled="1"></a:lin></a:gradFill>'
    )
    res = run_import(simple_docx(drawing))
    s = first_shape(res.doc)
    # capture-only: the modeled fill stays empty, the verbatim subtree is kept.
    assert s.fill is None
    assert s.fill_extra_xml is not None
    assert "gradFill" in s.fill_extra_xml
    assert 'val="FF0000"' in s.fill_extra_xml
    out_xml = exported_doc_xml(res.doc)
    assert grad in out_xml
    reimported = first_shape(round_trip(res.doc))
    assert reimported.fill is None
    assert reimported.fill_extra_xml == s.fill_extra_xml


def test_patt_fill_round_trips_capture_only() -> None:
    r"""
    "an a:pattFill (prst=diagStripe, fg/bg srgbClr) round-trips verbatim (capture-only)"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="Hatch"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
            <a:pattFill prst="diagStripe"><a:fgClr><a:srgbClr val="FF0000"/></a:fgClr>\
<a:bgClr><a:srgbClr val="00FF00"/></a:bgClr></a:pattFill>
          </wps:spPr><wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    patt = (
        '<a:pattFill prst="diagStripe"><a:fgClr><a:srgbClr val="FF0000"></a:srgbClr></a:fgClr>'
        '<a:bgClr><a:srgbClr val="00FF00"></a:srgbClr></a:bgClr></a:pattFill>'
    )
    res = run_import(simple_docx(drawing))
    s = first_shape(res.doc)
    assert s.fill is None
    assert s.fill_extra_xml is not None
    assert "pattFill" in s.fill_extra_xml
    assert 'prst="diagStripe"' in s.fill_extra_xml
    out_xml = exported_doc_xml(res.doc)
    assert patt in out_xml
    reimported = first_shape(round_trip(res.doc))
    assert reimported.fill is None
    assert reimported.fill_extra_xml == s.fill_extra_xml


def test_effect_lst_round_trips_capture_only() -> None:
    r"""
    "an a:effectLst (outerShdw) round-trips verbatim (capture-only)"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="Shadow"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
            <a:solidFill><a:srgbClr val="d9ead3"/></a:solidFill>
            <a:effectLst>\
<a:outerShdw blurRad="40000" dist="20000" dir="5400000" algn="ctr">\
<a:srgbClr val="000000"><a:alpha val="40000"/></a:srgbClr></a:outerShdw></a:effectLst>
          </wps:spPr><wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    eff = (
        '<a:effectLst><a:outerShdw blurRad="40000" dist="20000" dir="5400000" algn="ctr">'
        '<a:srgbClr val="000000"><a:alpha val="40000"></a:alpha></a:srgbClr>'
        "</a:outerShdw></a:effectLst>"
    )
    res = run_import(simple_docx(drawing))
    s = first_shape(res.doc)
    assert s.effect_extra_xml is not None
    assert "effectLst" in s.effect_extra_xml
    assert "outerShdw" in s.effect_extra_xml
    out_xml = exported_doc_xml(res.doc)
    assert eff in out_xml
    reimported = first_shape(round_trip(res.doc))
    assert reimported.effect_extra_xml == s.effect_extra_xml


def test_captured_fill_emits_before_a_ln_and_effect_after_a_ln() -> None:
    r"""
    "schema order: gradFill comes before <a:ln>, effectLst after <a:ln>"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="Order"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
            <a:gradFill><a:gsLst><a:gs pos="0"><a:srgbClr val="FF0000"/></a:gs>\
<a:gs pos="100000"><a:srgbClr val="0000FF"/></a:gs></a:gsLst></a:gradFill>
            <a:ln w="12700"><a:solidFill><a:srgbClr val="41719C"/></a:solidFill></a:ln>
            <a:effectLst>\
<a:outerShdw blurRad="40000" dist="20000" dir="5400000" algn="ctr">\
<a:srgbClr val="000000"><a:alpha val="40000"/></a:srgbClr></a:outerShdw></a:effectLst>
          </wps:spPr><wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    res = run_import(simple_docx(drawing))
    out_xml = exported_doc_xml(res.doc)
    i_grad = out_xml.index("<a:gradFill")
    i_ln = out_xml.index("<a:ln")
    i_eff = out_xml.index("<a:effectLst")
    assert i_grad < i_ln < i_eff


def test_shape_with_plain_solid_fill_exports_no_grad_fill_or_effect_lst() -> None:
    r"""
    "a plain solidFill shape exports no gradFill/pattFill/effectLst (regression pin)"
    """
    s = shape(fill=ShapeFillSolid(color="#bcd6ef"))
    doc = doc_of(s)
    out_xml = exported_doc_xml(doc)
    assert "<a:solidFill>" in out_xml
    assert "gradFill" not in out_xml
    assert "pattFill" not in out_xml
    assert "effectLst" not in out_xml
    out = first_shape(round_trip(doc))
    assert out.fill == ShapeFillSolid(color="#bcd6ef")
    assert out.fill_extra_xml is None
    assert out.effect_extra_xml is None


def test_shape_picture_fill_blip_fill_stays_dropped_with_a_warning() -> None:
    r"""
    "an a:blipFill picture fill stays dropped this phase - with the existing warning"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="PictureFill"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="914400" cy="914400"/></a:xfrm>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
            <a:blipFill><a:blip r:embed="rId9" \
xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/></a:blipFill>
          </wps:spPr><wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    res = run_import(simple_docx(drawing))
    out = first_shape(res.doc)
    # Phase boundary: blipFill is not captured this phase - dropped with a warning.
    assert out.fill is None
    assert out.fill_extra_xml is None
    assert any(w.code == "shape-fill-picture-dropped" for w in res.warnings)
