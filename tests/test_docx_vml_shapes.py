# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for VML shapes."""

from __future__ import annotations

import io
import zipfile

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    Document,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeStrokeNone,
    ShapeStrokeSolid,
)


def pict_docx(vml: str) -> bytes:
    """
    body; namespaces are matched by qualified name, like OOXML output)."""
    return simple_docx(f"<w:p><w:r><w:pict>{vml}</w:pict></w:r></w:p>")


def import_pict(vml: str):
    return run_import(pict_docx(vml))


def first_shape(d: Document) -> ShapeBlock:
    s = next(b for b in d.blocks if b.kind == "shape")
    assert isinstance(s, ShapeBlock)
    return s


def shape_of(vml: str) -> ShapeBlock:
    """
    firstShape(importPict(vml).doc).
    """
    return first_shape(import_pict(vml).doc)


def codes(r) -> list[str]:
    return [w.code for w in r.warnings]


def re_export_xml(d: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(d).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")

# ---------------------------------------------------------------------------


def test_imports_a_filled_vrect_preset_ptsize_fill_stroke() -> None:
    r"""
    "imports a filled v:rect (preset / pt-size / fill / stroke)"
    """
    s = shape_of(
        '<v:rect style="width:150pt;height:75pt" fillcolor="#4472c4" '
        'strokecolor="#2f5496" strokeweight="1.5pt"/>'
    )
    assert s.geometry.preset == "rect"
    assert s.width_px == 200  # 150pt = 200px @96dpi
    assert s.height_px == 100
    assert s.fill == ShapeFillSolid(color="#4472c4")
    assert s.stroke == ShapeStrokeSolid(color="#2f5496", width_pt=1.5)


def test_maps_voval_to_ellipse_and_vroundrect_to_roundrect() -> None:
    r"""
    "maps v:oval → ellipse and v:roundrect → roundRect"
    """
    assert shape_of('<v:oval style="width:80pt;height:80pt"/>').geometry.preset == "ellipse"
    assert (
        shape_of('<v:roundrect style="width:80pt;height:40pt"/>').geometry.preset
        == "roundRect"
    )


def test_imports_a_vline_deriving_its_box_from_fromto_endpoints() -> None:
    r"""
    "imports a v:line, deriving its box from from/to endpoints"
    """
    s = shape_of('<v:line from="0,0" to="150pt,0" strokecolor="#c00000" strokeweight="2pt"/>')
    assert s.geometry.preset == "line"
    assert s.width_px == 200  # |150pt - 0|
    assert s.stroke == ShapeStrokeSolid(color="#c00000", width_pt=2)
    # Degenerate axis (horizontal line) keeps a small selectable height, not 0.
    assert s.height_px > 0  # toBeGreaterThan(0)


def test_synthesizes_the_vml_default_stroke_for_a_bare_line_black_075pt() -> None:
    r"""
    "synthesizes the VML default stroke for a bare line (black, 0.75pt)"
    """
    assert shape_of('<v:line from="0,0" to="100pt,50pt"/>').stroke == ShapeStrokeSolid(
        color="#000000", width_pt=0.75
    )


def test_honours_filledf_strokedf_as_explicit_none() -> None:
    r"""
    'honours filled="f" / stroked="f" as explicit none'
    """
    s = shape_of('<v:rect style="width:60pt;height:60pt" filled="f" stroked="f"/>')
    assert s.fill == ShapeFillNone()
    assert s.stroke == ShapeStrokeNone()


def test_recognizes_every_vml_booleanoff_spelling_f_false_0_no_off() -> None:
    r"""
    "recognizes every VML boolean-off spelling (f/false/0/no/off)"
    """
    for off in ["f", "false", "0", "no", "off", "OFF", "False"]:
        s = shape_of(f'<v:rect style="width:20pt;height:20pt" filled="{off}" stroked="{off}"/>')
        assert s.fill == ShapeFillNone()
        assert s.stroke == ShapeStrokeNone()
    # A truthy value (or absence) does NOT clear the fill/stroke.
    truthy = shape_of('<v:rect style="width:20pt;height:20pt" filled="t" fillcolor="#4472c4"/>')
    assert truthy.fill == ShapeFillSolid(color="#4472c4")


def test_synthesizes_the_vml_default_border_for_a_bare_shape_black_075pt() -> None:
    r"""
    "synthesizes the VML default border for a bare shape (black 0.75pt)"
    """
    # VML shapes are stroked by default - a bare v:rect/v:oval still shows an
    # outline, so the importer materializes the default rather than dropping it.
    default = ShapeStrokeSolid(color="#000000", width_pt=0.75)
    assert shape_of('<v:rect style="width:60pt;height:60pt"/>').stroke == default
    assert shape_of('<v:oval style="width:60pt;height:60pt"/>').stroke == default


def test_warns_and_imports_only_the_first_shape_of_a_vml_group_multishape_pict() -> None:
    r"""
    "warns and imports only the first shape of a VML group / multi-shape pict"
    """
    r = import_pict(
        '<v:group style="width:200pt;height:100pt" coordsize="21600,21600">'
        '<v:rect style="width:80pt;height:80pt" fillcolor="#4472c4"/>'
        '<v:oval style="width:80pt;height:80pt" fillcolor="#ed7d31"/>'
        "</v:group>"
    )
    assert "vml-group-flattened" in codes(r)
    shapes = [b for b in r.doc.blocks if b.kind == "shape"]
    assert len(shapes) == 1  # only the first shape survives the flatten
    assert first_shape(r.doc).geometry.preset == "rect"
    assert first_shape(r.doc).fill == ShapeFillSolid(color="#4472c4")


def test_does_not_warn_about_a_group_for_a_lone_shape_even_a_text_box() -> None:
    r"""
    "does not warn about a group for a lone shape (even a text box)"
    """
    r = import_pict(
        '<v:shape type="#_x0000_t202" style="width:120pt;height:60pt">'
        "<v:textbox><w:txbxContent><w:p><w:r><w:t>solo</w:t></w:r></w:p>"
        "</w:txbxContent></v:textbox></v:shape>"
    )
    assert "vml-group-flattened" not in codes(r)  # no such code


def test_accepts_a_named_fill_colour_and_words_hex_themeidx_form() -> None:
    r"""
    "accepts a named fill colour and OOXML's '#hex [theme-idx]' form"
    """
    named = shape_of('<v:rect style="width:20pt;height:20pt" fillcolor="red"/>')
    assert named.fill == ShapeFillSolid(color="#ff0000")
    themed = shape_of('<v:rect style="width:20pt;height:20pt" fillcolor="#4472c4 [3204]"/>')
    assert themed.fill == ShapeFillSolid(color="#4472c4")


def test_resolves_a_vshapes_preset_from_its_shapetype_type_tnnn_suffix() -> None:
    r"""
    "resolves a v:shape's preset from its shapetype @type _tNNN suffix"
    """
    # _x0000_t4 = MSO diamond; a bare v:shape references the type by id.
    diamond = shape_of('<v:shape type="#_x0000_t4" style="width:60pt;height:60pt"/>')
    assert diamond.geometry.preset == "diamond"
    # Unknown / custom-geometry v:shape degrades to a rectangle box (still placed).
    unknown = shape_of('<v:shape type="#_x0000_t0" style="width:60pt;height:60pt" o:spt="0"/>')
    assert unknown.geometry.preset == "rect"


def test_maps_vml_preset_numbers_to_their_nearest_shape() -> None:
    r"""
    "maps VML MSOSPT preset numbers to their nearest painted shape"
    """
    # Nearest-shape: star4 (187) -> star5, rtTriangle (6) -> triangle.
    assert shape_of('<v:shape o:spt="187" style="width:60pt;height:60pt"/>').geometry.preset == (
        "star5"
    )
    assert shape_of('<v:shape o:spt="6" style="width:60pt;height:60pt"/>').geometry.preset == (
        "triangle"
    )
    # Heart (74) has no painted preset - falls through to the rect box.
    assert shape_of('<v:shape o:spt="74" style="width:60pt;height:60pt"/>').geometry.preset == (
        "rect"
    )
    # Left/down/up arrows map to the arrow family.
    for spt, expected in (
        ("66", "leftArrow"),
        ("67", "downArrow"),
        ("68", "upArrow"),
    ):
        s = shape_of(f'<v:shape o:spt="{spt}" style="width:60pt;height:60pt"/>')
        assert s.geometry.preset == expected


def test_resolves_the_spt_from_the_shapes_own_shapetype_element() -> None:
    r"""
    "resolves the spt from the shape's own v:shapetype element"
    """
    s = shape_of(
        '<v:shapetype id="_x0000_t187" o:spt="187" coordsize="21600,21600"/>'
        '<v:shape type="#_x0000_t187" style="width:60pt;height:60pt"/>'
    )
    assert s.geometry.preset == "star5"


def test_imports_a_vtextbox_body_as_the_shapes_text_a_paragraph_flow() -> None:
    r"""
    "imports a v:textbox body as the shape's text (a paragraph flow)"
    """
    s = shape_of(
        '<v:shapetype id="_x0000_t202" o:spt="202" coordsize="21600,21600"/>'
        '<v:shape type="#_x0000_t202" style="width:200pt;height:100pt" '
        'fillcolor="#fff2cc" strokecolor="#bf9000">'
        "<v:textbox><w:txbxContent>"
        "<w:p><w:r><w:t>Legacy text box</w:t></w:r></w:p>"
        "<w:p><w:r><w:t>second line</w:t></w:r></w:p>"
        "</w:txbxContent></v:textbox></v:shape>"
    )
    assert s.geometry.preset == "rect"  # spt 202 = text box → a box
    assert s.fill == ShapeFillSolid(color="#fff2cc")
    blocks = s.text.blocks if s.text is not None else None  # optional text blocks
    assert blocks is not None and len(blocks) == 2
    assert "".join(r.text for r in blocks[0].runs) == "Legacy text box"
    assert "".join(r.text for r in blocks[1].runs) == "second line"


def test_no_longer_warns_for_a_recognized_vml_shape_warning_relaxed() -> None:
    r"""
    "not warns for a recognized VML shape (warning relaxed)"
    """
    r = import_pict('<v:rect style="width:60pt;height:60pt" fillcolor="#4472c4"/>')
    all_codes = [w.code for w in r.warnings]
    assert "pict-skipped" not in all_codes  # no such code
    assert "images-skipped" not in all_codes  # no such code
    assert first_shape(r.doc) is not None


def test_still_warns_for_trulyunknown_pict_content_no_picture_no_shape() -> None:
    r"""
    "still warns for truly-unknown pict content (no picture, no shape)"
    """
    r = import_pict('<w:binData w:name="foo">AA==</w:binData>')
    assert "pict-skipped" in codes(r)
    assert any(b.kind == "shape" for b in r.doc.blocks) is False


def test_keeps_the_legacy_vml_picture_path_working_vimagedata_is_unchanged() -> None:
    r"""
    "keeps the legacy VML picture path working (v:imagedata is unchanged)"
    """
    # No image rel present, so it drops - but as a picture, not a shape: proves
    # the imagedata branch still runs first and doesn't fall through to a shape.
    r = import_pict(
        '<v:shape style="width:72pt;height:36pt"><v:imagedata r:id="rIdMissing"/></v:shape>'
    )
    assert any(b.kind == "shape" for b in r.doc.blocks) is False


def test_full_roundtrips_vml_model_drawingml_wps_model_readonly_import() -> None:
    r"""
    "full round-trips VML → model → DrawingML wps → model (read-only import)"
    """
    vml = (
        '<v:shape type="#_x0000_t202" style="width:180pt;height:90pt" fillcolor="#d9ead3" '
        'strokecolor="#38761d" strokeweight="1pt">'
        "<v:textbox><w:txbxContent><w:p><w:r><w:t>Boxed</w:t></w:r></w:p>"
        "</w:txbxContent></v:textbox></v:shape>"
    )
    imported = import_pict(vml).doc
    # Re-export emits modern DrawingML wps - NOT VML - per the intentional
    # VML→DrawingML normalization (documented in OOXML_COVERAGE.md).
    xml = re_export_xml(imported)
    assert "<wps:wsp>" in xml
    assert "<v:" not in xml
    assert "w:pict" not in xml
    # …and the re-imported document matches the first import (lossless model).
    round_ = first_shape(run_import(write_docx(imported).bytes).doc)
    first = first_shape(imported)
    assert round_.geometry.preset == first.geometry.preset
    assert round_.width_px == first.width_px
    assert round_.fill == first.fill
    assert round_.stroke == first.stroke
    blocks = round_.text.blocks if round_.text is not None else None  # optional text blocks
    assert blocks is not None
    assert "".join(r.text for r in blocks[0].runs) == "Boxed"
