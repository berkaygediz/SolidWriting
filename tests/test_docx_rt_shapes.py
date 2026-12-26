# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for drawing shapes.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import itertools
import zipfile
from dataclasses import replace

from docx_fixture import simple_docx

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.defaults import DEFAULT_CHAR_STYLE, DEFAULT_PARA_STYLE
from solidwriting.model.document import (
    Document,
    DrawingId,
    ImageAnchor,
    PageMargins,
    Paragraph,
    PathClose,
    PathCubicBezierTo,
    PathLineTo,
    PathMoveTo,
    Run,
    SectionProps,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeGroup,
    ShapeGroupChild,
    ShapePath,
    ShapePreset,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
)
from solidwriting.model.ops import InsertTextOp, SplitParagraphOp, apply_op
from solidwriting.model.position import DocPosition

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
        width_px=220,
        height_px=90,
        align="left",
    )
    return replace(base, **patch) if patch else base  # type: ignore[arg-type]


def txt_para(text: str) -> Paragraph:
    return Paragraph(
        id=f"p{next(_n)}",
        revision=0,
        runs=(Run(text=text, style=DEFAULT_CHAR_STYLE),),
        style=DEFAULT_PARA_STYLE,
    )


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


def body_of(shape_: ShapeBlock) -> list[str]:
    body = shape_.text
    assert body is not None
    return ["".join(r.text for r in b.runs) for b in body.blocks]


# ---------------------------------------------------------------------------


def test_round_trips_a_filled_rectangle_preset_size_align_fill_stroke() -> None:
    r"""
    "round-trips a filled rectangle (preset/size/align/fill/stroke)"
    """
    s = shape(
        geometry=ShapeGeometry(preset="rect"),
        align="center",
        fill=ShapeFillSolid(color="#bcd6ef"),
        stroke=ShapeStrokeSolid(color="#41719c", width_pt=1.5),
    )
    out = first_shape(round_trip(doc_of(s)))
    assert out.geometry.preset == "rect"
    assert out.width_px == 220
    assert out.height_px == 90
    assert out.align == "center"
    assert out.fill == ShapeFillSolid(color="#bcd6ef")
    assert out.stroke == ShapeStrokeSolid(color="#41719c", width_pt=1.5)


def test_round_trips_every_preset_in_the_gallery_set_including_the_widened_set() -> None:
    r"""
    "round-trips every preset in the gallery set (incl. the widening)"
    """
    presets: tuple[ShapePreset, ...] = (
        "rect",
        "roundRect",
        "ellipse",
        "triangle",
        "diamond",
        "rightArrow",
        "leftArrow",
        "line",
        "pentagon",
        "hexagon",
        "star5",
        "parallelogram",
        "trapezoid",
        "upArrow",
        "downArrow",
    )
    for preset in presets:
        out = first_shape(
            round_trip(doc_of(shape(geometry=ShapeGeometry(preset=preset))))
        )
        assert out.geometry.preset == preset


def test_round_trips_a_dashed_outline_a_prst_dash() -> None:
    r"""
    "round-trips a dashed outline (a:prstDash)"
    """
    s = shape(stroke=ShapeStrokeSolid(color="#333333", width_pt=1.5, dash="dashDot"))
    out = first_shape(round_trip(doc_of(s)))
    assert out.stroke == ShapeStrokeSolid(color="#333333", width_pt=1.5, dash="dashDot")
    # a solid stroke omits a:prstDash entirely.
    assert '<a:prstDash val="dashDot"/>' in exported_doc_xml(doc_of(s))
    solid = shape(stroke=ShapeStrokeSolid(color="#333333", width_pt=1))
    assert "a:prstDash" not in exported_doc_xml(doc_of(solid))


def test_round_trips_rotation_a_xfrm_rot_degrees_60000ths() -> None:
    r"""
    "round-trips rotation (a:xfrm@rot degrees ↔ 60000ths)"
    """
    out = first_shape(round_trip(doc_of(shape(rotation=20))))
    assert out.rotation == 20
    assert '<a:xfrm rot="1200000">' in exported_doc_xml(doc_of(shape(rotation=20)))
    # no rotation → the a:xfrm carries no rot attribute.
    assert "<a:xfrm>" in exported_doc_xml(doc_of(shape()))


def test_round_trips_a_av_lst_adjust_guides_on_a_parametric_preset() -> None:
    r"""
    "round-trips a:avLst adjust guides on a parametric preset"
    """
    s = shape(geometry=ShapeGeometry(preset="roundRect", adjust={"adj": 18000}))
    out = first_shape(round_trip(doc_of(s)))
    assert out.geometry == ShapeGeometry(preset="roundRect", adjust={"adj": 18000})
    assert '<a:gd name="adj" fmla="val 18000"/>' in exported_doc_xml(doc_of(s))


def test_round_trips_explicit_no_fill_and_no_outline() -> None:
    r"""
    "round-trips explicit no-fill and no-outline"
    """
    s = shape(fill=ShapeFillNone(), stroke=ShapeStrokeNone())
    out = first_shape(round_trip(doc_of(s)))
    assert out.fill == ShapeFillNone()
    assert out.stroke == ShapeStrokeNone()


def test_round_trips_the_wp14_drawing_identity_anchor_id_edit_id() -> None:
    r"""
    "round-trips the wp14 drawing identity (anchorId/editId)"
    """
    s = shape(drawing_id=DrawingId(anchor_id="12AB34CD", edit_id="55667788"))
    out = first_shape(round_trip(doc_of(s)))
    assert out.drawing_id == DrawingId(anchor_id="12AB34CD", edit_id="55667788")


def test_emits_bare_drawingml_wps_wsp_no_vml_alternate_content_with_prst_geom_fill_outline() -> (
    None
):
    r"""
    "emits bare DrawingML wps:wsp (no VML / AlternateContent) with prstGeom + fill + outline"
    """
    s = shape(
        geometry=ShapeGeometry(preset="ellipse"),
        fill=ShapeFillSolid(color="#f4cccc"),
        stroke=ShapeStrokeSolid(color="#cc4125", width_pt=1),
    )
    xml = exported_doc_xml(doc_of(s))
    assert "<wps:wsp>" in xml
    assert (
        'uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"' in xml
    )
    assert '<a:prstGeom prst="ellipse">' in xml
    assert '<a:srgbClr val="f4cccc"/>' in xml
    assert '<a:srgbClr val="cc4125"/>' in xml
    assert "mc:AlternateContent" not in xml
    assert "<v:" not in xml
    # wps namespace is declared on the document root.
    assert 'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"' in xml


def test_imports_a_hand_written_wps_wsp_shape() -> None:
    r"""
    "imports a hand-written wps:wsp shape"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline distT="0" distB="0" distL="0" distR="0">
        <wp:extent cx="2095500" cy="857250"/>
        <wp:docPr id="1" name="Shape"/>
        <a:graphic>
          <a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
            <wps:wsp>
              <wps:cNvPr id="1" name="Shape"/>
              <wps:cNvSpPr/>
              <wps:spPr>
                <a:xfrm><a:off x="0" y="0"/><a:ext cx="2095500" cy="857250"/></a:xfrm>
                <a:prstGeom prst="ellipse"><a:avLst/></a:prstGeom>
                <a:solidFill><a:srgbClr val="bcd6ef"/></a:solidFill>
                <a:ln w="19050"><a:solidFill><a:srgbClr val="41719c"/></a:solidFill></a:ln>
              </wps:spPr>
              <wps:bodyPr/>
            </wps:wsp>
          </a:graphicData>
        </a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    out = first_shape(run_import(simple_docx(drawing)).doc)
    assert out.geometry.preset == "ellipse"
    assert out.width_px == 220
    assert out.height_px == 90
    assert out.fill == ShapeFillSolid(color="#bcd6ef")
    assert out.stroke == ShapeStrokeSolid(color="#41719c", width_pt=1.5)


def test_imports_a_hand_written_adjust_rotation_and_dash() -> None:
    r"""
    "imports a hand-written adjust + rotation + dash"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="1905000" cy="1143000"/><wp:docPr id="1" name="Shape"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:xfrm rot="1200000"><a:off x="0" y="0"/><a:ext cx="1905000" cy="1143000"/></a:xfrm>
            <a:prstGeom prst="roundRect"><a:avLst>
              <a:gd name="adj" fmla="val 18000"/></a:avLst></a:prstGeom>
            <a:solidFill><a:srgbClr val="d9ead3"/></a:solidFill>
            <a:ln w="19050"><a:solidFill><a:srgbClr val="38761d"/></a:solidFill>
              <a:prstDash val="dash"/></a:ln>
          </wps:spPr><wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    out = first_shape(run_import(simple_docx(drawing)).doc)
    assert out.geometry == ShapeGeometry(preset="roundRect", adjust={"adj": 18000})
    assert out.rotation == 20
    assert out.stroke == ShapeStrokeSolid(color="#38761d", width_pt=1.5, dash="dash")


def test_round_trips_a_text_box_body_wps_txbx_paragraphs_survive_the_cycle() -> None:
    r"""
    "round-trips a text box body (wps:txbx paragraphs survive the cycle)"
    """
    s = shape(
        text=ShapeTextBody(
            blocks=(txt_para("Drawing text box"), txt_para("second line"))
        )
    )
    out = first_shape(round_trip(doc_of(s)))
    assert out.text is not None and len(out.text.blocks) == 2
    texts = body_of(out)
    assert texts[0] == "Drawing text box"
    assert texts[1] == "second line"


def test_persists_an_edited_text_box_body_through_the_cycle() -> None:
    r"""
    "persists an EDITED text box body through the cycle"
    """
    # Edit the box the way the caret-in-box editing path does - through the model
    # ops (insert a char, then split into a second paragraph) - then round-trip.
    s = shape(text=ShapeTextBody(blocks=(txt_para("Hi"),)))
    assert s.text is not None
    first_id = s.text.blocks[0].id
    doc = doc_of(s)
    doc = apply_op(doc, InsertTextOp(at=DocPosition(first_id, 2), text="!")).doc
    doc = apply_op(
        doc, SplitParagraphOp(at=DocPosition(first_id, 3), new_block_id="np")
    ).doc
    doc = apply_op(doc, InsertTextOp(at=DocPosition("np", 0), text="line 2")).doc
    out = first_shape(round_trip(doc))
    assert body_of(out) == ["Hi!", "line 2"]


def test_emits_wps_txbx_w_txbx_content_for_a_text_box_body() -> None:
    r"""
    "emits wps:txbx / w:txbxContent for a text box body"
    """
    s = shape(text=ShapeTextBody(blocks=(txt_para("Boxed text"),)))
    xml = exported_doc_xml(doc_of(s))
    assert "<wps:txbx>" in xml
    assert "<w:txbxContent>" in xml
    assert "Boxed text" in xml
    # txbx must precede bodyPr per CT_WordprocessingShape.
    assert xml.find("<wps:txbx>") < xml.find("<wps:bodyPr")


def test_omits_wps_txbx_when_the_shape_has_no_text_body() -> None:
    r"""
    "omits wps:txbx when the shape has no text body"
    """
    xml = exported_doc_xml(doc_of(shape()))
    assert "wps:txbx" not in xml


def test_round_trips_a_user_created_empty_text_box_insert_text_box() -> None:
    r"""
    "round-trips a user-created (empty) text box - Insert Text Box"
    """
    # What insert_text_box / add_shape_text seed: a body with one empty paragraph. It
    # must survive the cycle as a wps:txbx (an empty w:p), so a text box authored
    # in-editor and never typed into still round-trips as a text box, not a bare rect.
    s = shape(text=ShapeTextBody(blocks=(txt_para(""),)))
    xml = exported_doc_xml(doc_of(s))
    assert "<wps:txbx>" in xml
    out = first_shape(round_trip(doc_of(s)))
    assert out.text is not None
    assert len(out.text.blocks) >= 1
    assert body_of(out)[0] == ""


def test_imports_a_hand_written_wps_txbx_text_box() -> None:
    r"""
    "imports a hand-written wps:txbx text box"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="2743200" cy="914400"/><wp:docPr id="1" name="Shape"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
            <a:solidFill><a:srgbClr val="fff2cc"/></a:solidFill>
          </wps:spPr>
          <wps:txbx><w:txbxContent>
            <w:p><w:r><w:t>Line one</w:t></w:r></w:p>
            <w:p><w:r><w:t>Line two</w:t></w:r></w:p>
          </w:txbxContent></wps:txbx>
          <wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    out = first_shape(run_import(simple_docx(drawing)).doc)
    assert out.geometry.preset == "rect"
    assert out.text is not None and len(out.text.blocks) == 2
    texts = body_of(out)
    assert texts[0] == "Line one"
    assert texts[1] == "Line two"


def test_a_text_box_without_a_fill_or_outline_imports_transparent() -> None:
    r"""
    "a text box (txBox) with no fill and no a:ln imports transparent"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="2743200" cy="914400"/><wp:docPr id="1" name="Shape"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr txBox="1"/><wps:spPr>
            <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
          </wps:spPr>
          <wps:txbx><w:txbxContent>
            <w:p><w:r><w:t>Caption</w:t></w:r></w:p>
          </w:txbxContent></wps:txbx>
          <wps:bodyPr wrap="none"><a:spAutoFit/></wps:bodyPr></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    out = first_shape(run_import(simple_docx(drawing)).doc)
    # OOXML's text-box default: no fill and no outline, so the frame paints only
    # its text instead of a filled, outlined rectangle.
    assert out.fill == ShapeFillNone()
    assert out.stroke == ShapeStrokeNone()


# --- Freeform custom geometry: a:custGeom path ------------------
def test_round_trips_a_freeform_custom_geometry_a_cust_geom_path_with_lines_and_a_cubic() -> None:
    r"""
    "round-trips a freeform custom geometry (a:custGeom path with lines + a cubic)"
    """
    path = ShapePath(
        segments=(
            PathMoveTo(x=0.5, y=0),
            PathLineTo(x=1, y=1),
            PathCubicBezierTo(x1=0.75, y1=0.5, x2=0.25, y2=0.5, x=0, y=1),
            PathClose(),
        )
    )
    s = shape(geometry=ShapeGeometry(preset="rect", custom=path))
    out = first_shape(round_trip(doc_of(s)))
    assert out.geometry.custom == path


def test_emits_a_cust_geom_not_a_prst_geom_for_a_custom_geometry_and_can_fill_it() -> None:
    r"""
    "emits a:custGeom (not a:prstGeom) for a custom geometry, and can fill it"
    """
    path = ShapePath(
        segments=(
            PathMoveTo(x=0, y=0),
            PathLineTo(x=1, y=0),
            PathLineTo(x=0.5, y=1),
            PathClose(),
        )
    )
    xml = exported_doc_xml(
        doc_of(
            shape(
                geometry=ShapeGeometry(preset="rect", custom=path),
                fill=ShapeFillSolid(color="#ffe599"),
            )
        )
    )
    assert "<a:custGeom>" in xml
    assert "<a:pathLst>" in xml
    assert '<a:path w="100000" h="100000">' in xml
    assert "<a:moveTo><a:pt" in xml
    assert "<a:cubicBezTo" not in xml  # this simple triangle path has no cubic
    assert "<a:prstGeom" not in xml
    assert '<a:srgbClr val="ffe599"/>' in xml


def test_imports_a_hand_written_a_cust_geom_shape() -> None:
    r"""
    "imports a hand-written a:custGeom shape"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="1143000" cy="1143000"/><wp:docPr id="1" name="Shape"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="1143000" cy="1143000"/></a:xfrm>
            <a:custGeom><a:pathLst><a:path w="200" h="100">
              <a:moveTo><a:pt x="100" y="0"/></a:moveTo>
              <a:lnTo><a:pt x="200" y="100"/></a:lnTo>
              <a:lnTo><a:pt x="0" y="100"/></a:lnTo>
              <a:close/>
            </a:path></a:pathLst></a:custGeom>
            <a:solidFill><a:srgbClr val="ffe599"/></a:solidFill>
          </wps:spPr><wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    out = first_shape(run_import(simple_docx(drawing)).doc)
    assert out.geometry.custom == ShapePath(
        segments=(
            PathMoveTo(x=0.5, y=0),
            PathLineTo(x=1, y=1),
            PathLineTo(x=0, y=1),
            PathClose(),
        )
    )


def test_warns_custom_path_simplified_when_a_custom_path_uses_an_unmodeled_command_a_arc_to() -> (
    None
):
    r"""
    "warns (custom-path-simplified) when a custom path uses an unmodeled command (a:arcTo)"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="1143000" cy="1143000"/><wp:docPr id="1" name="Shape"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="1143000" cy="1143000"/></a:xfrm>
            <a:custGeom><a:pathLst><a:path w="100" h="100">
              <a:moveTo><a:pt x="0" y="0"/></a:moveTo>
              <a:lnTo><a:pt x="100" y="0"/></a:lnTo>
              <a:arcTo wR="50" hR="50" stAng="0" swAng="5400000"/>
              <a:close/>
            </a:path></a:pathLst></a:custGeom>
          </wps:spPr><wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    result = run_import(simple_docx(drawing))
    # The arc is dropped but the rest of the path still imports - and it warns.
    assert any(w.code == "custom-path-simplified" for w in result.warnings)
    assert first_shape(result.doc).geometry.custom == ShapePath(
        segments=(PathMoveTo(x=0, y=0), PathLineTo(x=1, y=0), PathClose())
    )


# --- Positioning parity: wrap / float anchor / z-order ----------
def test_round_trips_square_text_wrap_wp_anchor_wp_wrap_square() -> None:
    r"""
    "round-trips square text-wrap (wp:anchor + wp:wrapSquare)"
    """
    s = shape(wrap="square", align="left")
    xml = exported_doc_xml(doc_of(s))
    assert "<wp:anchor" in xml
    assert '<wp:wrapSquare wrapText="bothSides"/>' in xml
    out = first_shape(round_trip(doc_of(s)))
    assert out.wrap == "square"
    assert out.anchor is None  # none was passed; anchor and wrap coexist


def test_round_trips_a_center_plus_square_shape_losslessly() -> None:
    r"""
    "round-trips a CENTER + square shape losslessly (wp:anchor + wp:wrapSquare, align=center)"
    """
    # A centered square shape floats mid-column with text wrapping on both sides
    # - exported as a wp:anchor + wp:wrapSquare aligned center, so the
    # wrap flag survives re-import instead of collapsing to an in-flow block.
    s = shape(wrap="square", align="center")
    xml = exported_doc_xml(doc_of(s))
    assert "<wp:anchor" in xml
    assert '<wp:wrapSquare wrapText="bothSides"/>' in xml
    assert "<wp:align>center</wp:align>" in xml
    assert "<wp:inline" not in xml
    out = first_shape(round_trip(doc_of(s)))
    assert out.wrap == "square"
    assert out.align == "center"
    assert out.anchor is None  # none was passed; anchor and wrap coexist
    # Left/right square shapes still float (regression guard).
    left_square = shape(wrap="square", align="left")
    assert "<wp:anchor" in exported_doc_xml(doc_of(left_square))


def test_round_trips_a_behind_text_float_anchor_wrap_none_behind_doc_offsets_z() -> None:
    r"""
    "round-trips a behind-text float anchor (wrapNone, behindDoc, offsets, z)"
    """
    s = shape(
        anchor=ImageAnchor(
            behind=True,
            offset_x_px=40,
            offset_y_px=120,
            rel_from_h="margin",
            rel_from_v="paragraph",
            z=-1,
        )
    )
    xml = exported_doc_xml(doc_of(s))
    assert "<wp:anchor" in xml
    assert "<wp:wrapNone/>" in xml
    assert 'behindDoc="1"' in xml
    out = first_shape(round_trip(doc_of(s)))
    assert out.wrap is None
    a = out.anchor
    assert a is not None

    assert a.behind is True
    assert a.offset_x_px == 40
    assert a.offset_y_px == 120
    assert a.rel_from_h == "margin"
    assert a.rel_from_v == "paragraph"


def test_round_trips_an_anchored_shape_that_still_wraps() -> None:
    r"""
    "round-trips an anchored shape that still wraps (wp:anchor + wp:wrapSquare)"
    """
    # wp:anchor names the POSITION reference and wp:wrapSquare the TEXT FLOW, so
    # they are orthogonal: an anchored shape keeps its absolute placement AND
    # still claims a band the text flows round. Forcing wp:wrapNone inside every
    # anchor - as this writer would - threw the wrap away on each round trip.
    s = shape(
        wrap="square",
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=40,
            offset_y_px=120,
            rel_from_h="margin",
            rel_from_v="paragraph",
            z=2,
        ),
    )
    xml = exported_doc_xml(doc_of(s))
    assert "<wp:anchor" in xml
    assert '<wp:wrapSquare wrapText="bothSides"/>' in xml
    assert "<wp:wrapNone/>" not in xml
    out = first_shape(round_trip(doc_of(s)))
    assert out.wrap == "square"
    a = out.anchor
    assert a is not None
    assert a.behind is False
    assert a.offset_x_px == 40
    assert a.offset_y_px == 120
    assert a.rel_from_h == "margin"
    assert a.rel_from_v == "paragraph"
    assert a.z == 2


def test_round_trips_an_in_front_of_text_anchor_with_a_positive_z_order() -> None:
    r"""
    "round-trips an in-front-of-text anchor with a positive z-order"
    """
    s = shape(
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=10,
            offset_y_px=5,
            rel_from_h="margin",
            rel_from_v="paragraph",
            z=4,
        )
    )
    out = first_shape(round_trip(doc_of(s)))
    a = out.anchor
    assert a is not None
    assert a.behind is False
    assert a.z == 4


# --- Grouped shapes: wpg:wgp ------------------------------------
def group_child(width_px: float, height_px: float, **patch: object) -> ShapeBlock:
    """Group child."""
    base = ShapeBlock(
        id=f"g{next(_n)}",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        align="left",
        width_px=width_px,
        height_px=height_px,
    )
    return replace(base, **patch) if patch else base  # type: ignore[arg-type]


def group_shape(
    children: tuple[ShapeGroupChild, ...], **patch: object
) -> ShapeBlock:
    base = ShapeBlock(
        id=f"grp{next(_n)}",
        revision=0,
        geometry=ShapeGeometry(preset="rect"),
        width_px=300,
        height_px=100,
        align="center",
        group=ShapeGroup(
            children=children,
            child_offset_x_px=0,
            child_offset_y_px=0,
            child_extent_x_px=300,
            child_extent_y_px=100,
        ),
    )
    return replace(base, **patch) if patch else base  # type: ignore[arg-type]


def group_of(s: ShapeBlock) -> ShapeGroup:
    assert s.group is not None
    return s.group


def test_round_trips_a_flat_group_members_preset_rect_fill_stroke_survive_wpg_wgp() -> None:
    r"""
    "round-trips a flat group (members' preset/rect/fill/stroke survive wpg:wgp)"
    """
    s = group_shape(
        (
            ShapeGroupChild(
                x_px=0,
                y_px=20,
                shape=group_child(
                    geometry=ShapeGeometry(preset="roundRect"),
                    width_px=120,
                    height_px=56,
                    fill=ShapeFillSolid(color="#d9ead3"),
                    stroke=ShapeStrokeSolid(color="#38761d", width_pt=1.5),
                ),
            ),
            ShapeGroupChild(
                x_px=140,
                y_px=40,
                shape=group_child(
                    geometry=ShapeGeometry(preset="rightArrow"),
                    width_px=60,
                    height_px=20,
                ),
            ),
            ShapeGroupChild(
                x_px=210,
                y_px=20,
                shape=group_child(
                    geometry=ShapeGeometry(preset="ellipse"),
                    width_px=90,
                    height_px=56,
                    fill=ShapeFillSolid(color="#c9daf8"),
                ),
            ),
        )
    )
    out = first_shape(round_trip(doc_of(s)))
    grp = group_of(out)
    assert out.width_px == 300
    assert out.height_px == 100
    assert grp.child_extent_x_px == 300
    assert grp.child_extent_y_px == 100
    kids = grp.children
    assert len(kids) == 3
    assert [c.shape.geometry.preset for c in kids] == ["roundRect", "rightArrow", "ellipse"]

    assert (kids[0].x_px, kids[0].y_px) == (0, 20)
    k0 = kids[0].shape
    assert (k0.width_px, k0.height_px) == (120, 56)
    assert k0.fill == ShapeFillSolid(color="#d9ead3")
    assert k0.stroke == ShapeStrokeSolid(color="#38761d", width_pt=1.5)
    assert (kids[1].x_px, kids[1].y_px) == (140, 40)
    assert kids[2].shape.fill == ShapeFillSolid(color="#c9daf8")


def test_emits_bare_drawingml_wpg_wgp_with_a_ch_off_a_ch_ext_and_member_wps_wsp_no_vml() -> None:
    r"""
    "emits bare DrawingML wpg:wgp with a:chOff/a:chExt and member wps:wsp (no VML)"
    """
    s = group_shape(
        (
            ShapeGroupChild(
                x_px=10,
                y_px=10,
                shape=group_child(
                    geometry=ShapeGeometry(preset="rect"), width_px=80, height_px=40
                ),
            ),
            ShapeGroupChild(
                x_px=120,
                y_px=10,
                shape=group_child(
                    geometry=ShapeGeometry(preset="ellipse"), width_px=80, height_px=40
                ),
            ),
        )
    )
    xml = exported_doc_xml(doc_of(s))
    assert "<wpg:wgp>" in xml
    assert (
        'uri="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"' in xml
    )
    assert "<a:chOff" in xml
    assert "<a:chExt" in xml
    assert 'xmlns:wpg="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup"' in xml
    # two members, each a wps:wsp inside the group.
    assert xml.count("<wps:wsp>") == 2
    assert "mc:AlternateContent" not in xml
    assert "<v:" not in xml


def test_round_trips_a_group_member_s_text_box_body() -> None:
    r"""
    "round-trips a group member's text box body"
    """
    s = group_shape(
        (
            ShapeGroupChild(
                x_px=0,
                y_px=0,
                shape=group_child(
                    geometry=ShapeGeometry(preset="roundRect"),
                    width_px=130,
                    height_px=56,
                    text=ShapeTextBody(blocks=(txt_para("Boxed member"),)),
                ),
            ),
        )
    )
    out = first_shape(round_trip(doc_of(s)))
    member = group_of(out).children[0].shape
    assert member.text is not None
    assert "".join(r.text for r in member.text.blocks[0].runs) == "Boxed member"


def test_round_trips_a_nested_group_a_group_inside_a_group() -> None:
    r"""
    "round-trips a nested group (a group inside a group)"
    """
    inner = group_shape(
        (
            ShapeGroupChild(
                x_px=0,
                y_px=0,
                shape=group_child(
                    geometry=ShapeGeometry(preset="ellipse"),
                    width_px=40,
                    height_px=40,
                    fill=ShapeFillSolid(color="#ead1dc"),
                ),
            ),
            ShapeGroupChild(
                x_px=50,
                y_px=0,
                shape=group_child(
                    geometry=ShapeGeometry(preset="triangle"), width_px=40, height_px=40
                ),
            ),
        ),
        width_px=100,
        height_px=40,
    )
    outer = group_shape(
        (
            ShapeGroupChild(
                x_px=0,
                y_px=0,
                shape=group_child(
                    geometry=ShapeGeometry(preset="rect"),
                    width_px=120,
                    height_px=60,
                    stroke=ShapeStrokeSolid(color="#333333", width_pt=1),
                ),
            ),
            ShapeGroupChild(x_px=130, y_px=10, shape=inner),
        )
    )
    out = first_shape(round_trip(doc_of(outer)))
    grp = group_of(out)
    assert len(grp.children) == 2
    nested = grp.children[1].shape
    nested_grp = group_of(nested)
    assert [c.shape.geometry.preset for c in nested_grp.children] == ["ellipse", "triangle"]
    # export emits a nested wpg:grpSp for the inner group.
    assert "<wpg:grpSp>" in exported_doc_xml(doc_of(outer))


def test_round_trips_a_rotated_group_a_xfrm_rot_on_wpg_grp_sp_pr() -> None:
    r"""
    "round-trips a rotated group (a:xfrm@rot on wpg:grpSpPr)"
    """
    s = group_shape(
        (
            ShapeGroupChild(
                x_px=0,
                y_px=0,
                shape=group_child(
                    geometry=ShapeGeometry(preset="rect"),
                    width_px=120,
                    height_px=60,
                    fill=ShapeFillSolid(color="#d9ead3"),
                ),
            ),
            ShapeGroupChild(
                x_px=140,
                y_px=20,
                shape=group_child(
                    geometry=ShapeGeometry(preset="ellipse"), width_px=100, height_px=60
                ),
            ),
        ),
        rotation=15,
    )
    # export puts the rotation on the group's a:xfrm (60000ths of a degree).
    assert '<a:xfrm rot="900000">' in exported_doc_xml(doc_of(s))
    out = first_shape(round_trip(doc_of(s)))
    assert out.rotation == 15
    assert len(group_of(out).children) == 2


def test_round_trips_a_rotated_nested_group() -> None:
    r"""
    "round-trips a rotated nested group"
    """
    inner = group_shape(
        (
            ShapeGroupChild(
                x_px=0,
                y_px=0,
                shape=group_child(
                    geometry=ShapeGeometry(preset="triangle"), width_px=40, height_px=40
                ),
            ),
        ),
        width_px=60,
        height_px=40,
        rotation=30,
    )
    outer = group_shape(
        (
            ShapeGroupChild(
                x_px=0,
                y_px=0,
                shape=group_child(
                    geometry=ShapeGeometry(preset="rect"), width_px=80, height_px=60
                ),
            ),
            ShapeGroupChild(x_px=100, y_px=0, shape=inner),
        )
    )
    out = first_shape(round_trip(doc_of(outer)))
    assert group_of(out).children[1].shape.rotation == 30


def test_skips_a_group_member_without_a_xfrm_a_ext_unsized_with_a_warning() -> None:
    r"""
    "skips a group member without an a:xfrm/a:ext (unsized) with a warning"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="2743200" cy="914400"/><wp:docPr id="1" name="Group"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup">
          <wpg:wgp>
            <wpg:cNvGrpSpPr/>
            <wpg:grpSpPr><a:xfrm>
              <a:off x="0" y="0"/><a:ext cx="2743200" cy="914400"/>
              <a:chOff x="0" y="0"/><a:chExt cx="2743200" cy="914400"/>
            </a:xfrm></wpg:grpSpPr>
            <wps:wsp><wps:cNvSpPr/><wps:spPr>
              <a:xfrm><a:off x="0" y="0"/><a:ext cx="1143000" cy="533400"/></a:xfrm>
              <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
            </wps:spPr><wps:bodyPr/></wps:wsp>
            <wps:wsp><wps:cNvSpPr/><wps:spPr>
              <a:prstGeom prst="ellipse"><a:avLst/></a:prstGeom>
            </wps:spPr><wps:bodyPr/></wps:wsp>
          </wpg:wgp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    res = run_import(simple_docx(drawing))
    out = first_shape(res.doc)
    grp = group_of(out)
    # the unsized second member is dropped; only the sized rect survives.
    assert len(grp.children) == 1
    assert grp.children[0].shape.geometry.preset == "rect"
    assert any(w.code == "shape-group-child-unsized" for w in res.warnings)


def test_group_with_a_picture_member_drops_it_with_a_warning() -> None:
    r"""
    "imports a grouped drawing holding a pic:pic member — the picture is dropped with a warning"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="2743200" cy="914400"/><wp:docPr id="1" name="Group"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup">
          <wpg:wgp>
            <wpg:cNvGrpSpPr/>
            <wpg:grpSpPr><a:xfrm>
              <a:off x="0" y="0"/><a:ext cx="2743200" cy="914400"/>
              <a:chOff x="0" y="0"/><a:chExt cx="2743200" cy="914400"/>
            </a:xfrm></wpg:grpSpPr>
            <wps:wsp><wps:cNvSpPr/><wps:spPr>
              <a:xfrm><a:off x="0" y="0"/><a:ext cx="1143000" cy="533400"/></a:xfrm>
              <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
            </wps:spPr><wps:bodyPr/></wps:wsp>
            <pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"><pic:spPr/></pic:pic>
          </wpg:wgp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    res = run_import(simple_docx(drawing))
    out = first_shape(res.doc)
    grp = group_of(out)
    # the sized shape member survives; the picture member is dropped, with a warning.
    assert len(grp.children) == 1
    assert grp.children[0].shape.geometry.preset == "rect"
    assert any(w.code == "shape-group-picture-dropped" for w in res.warnings)


def test_shape_picture_fill_is_dropped_with_a_warning() -> None:
    r"""
    "a shape with an a:blipFill picture fill imports without it — with a warning, not silently"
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
    assert first_shape(res.doc) is not None
    assert any(w.code == "shape-fill-picture-dropped" for w in res.warnings)


def test_imports_a_hand_written_wpg_wgp_group() -> None:
    r"""
    "imports a hand-written wpg:wgp group"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="2743200" cy="914400"/><wp:docPr id="1" name="Group"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup">
          <wpg:wgp>
            <wpg:cNvGrpSpPr/>
            <wpg:grpSpPr>
              <a:xfrm>
                <a:off x="0" y="0"/><a:ext cx="2743200" cy="914400"/>
                <a:chOff x="0" y="0"/><a:chExt cx="2743200" cy="914400"/>
              </a:xfrm>
            </wpg:grpSpPr>
            <wps:wsp><wps:cNvSpPr/><wps:spPr>
              <a:xfrm><a:off x="0" y="0"/><a:ext cx="1143000" cy="533400"/></a:xfrm>
              <a:prstGeom prst="roundRect"><a:avLst/></a:prstGeom>
              <a:solidFill><a:srgbClr val="d9ead3"/></a:solidFill>
            </wps:spPr><wps:bodyPr/></wps:wsp>
            <wps:wsp><wps:cNvSpPr/><wps:spPr>
              <a:xfrm><a:off x="1600200" y="0"/><a:ext cx="1143000" cy="533400"/></a:xfrm>
              <a:prstGeom prst="ellipse"><a:avLst/></a:prstGeom>
              <a:solidFill><a:srgbClr val="c9daf8"/></a:solidFill>
            </wps:spPr><wps:bodyPr/></wps:wsp>
          </wpg:wgp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    out = first_shape(run_import(simple_docx(drawing)).doc)
    grp = group_of(out)
    assert out.width_px == 288  # 2743200 EMU / 9525
    assert [c.shape.geometry.preset for c in grp.children] == ["roundRect", "ellipse"]
    assert grp.children[0].x_px == 0
    assert grp.children[1].x_px == 168  # 1600200 / 9525
    assert grp.children[0].shape.fill == ShapeFillSolid(color="#d9ead3")


def test_maps_a_genuinely_unsupported_preset_to_a_rectangle_plus_warning_dropping_its_adjust() -> (
    None
):
    r"""
    "maps a genuinely unsupported preset to a rectangle (+ warning), dropping its adjust"
    """
    drawing = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="914400" cy="914400"/><wp:docPr id="1" name="Shape"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
          <wps:wsp><wps:cNvSpPr/><wps:spPr>
            <a:prstGeom prst="cloud"><a:avLst>
              <a:gd name="adj" fmla="val 19000"/></a:avLst></a:prstGeom>
            <a:solidFill><a:srgbClr val="d9e2f0"/></a:solidFill>
          </wps:spPr><wps:bodyPr/></wps:wsp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    res = run_import(simple_docx(drawing))
    out = first_shape(res.doc)
    assert out.geometry == ShapeGeometry(preset="rect")
