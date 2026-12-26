# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for the DOCX parse layer.

Topics covered (checkpoint list): paragraph/run formatting, off-toggles, the
complex/simple field machine, content controls (block/inline/unwrap/id space),
section properties, table vMerge/gridSpan/row props, VML shapes + pictures,
list numbering (sparse levels), OMML→MathML (display + inline), the §17.7.3
style-cascade toggle XOR, and the w:background page-color mutation site."""

from __future__ import annotations

import pytest
from docx_fixture import document_xml, footer_part_xml, header_part_xml
from unified_libs.math.layout.equation_layout import EQUATION_DISPLAY_PX
from unified_libs.math.math_ast import MathIdent, MathNumber, MathOperator, MathRow

from solidwriting.formats.docx.document_parser import (
    parse_document_xml,
    parse_endnotes_xml,
    parse_footnotes_xml,
    parse_header_footer_xml,
)
from solidwriting.formats.docx.numbering import parse_numbering_xml
from solidwriting.formats.docx.styles import create_style_resolver, parse_styles_xml
from solidwriting.formats.docx.theme import EMPTY_THEME
from solidwriting.formats.docx.types import (
    BandRefs,
    IRColumns,
    IRInlineBreak,
    IRInlineMath,
    IRInlineRun,
    IRInlineShape,
    IRLineNumbering,
    IRListLevel,
    IRMath,
    IRPageBorderEdge,
    IRParagraph,
    IRRunProps,
    IRShapeFillNone,
    IRShapeStrokeSolid,
    IRTable,
    WarningSink,
)
from solidwriting.formats.docx.types import (
    ImportError as DocxImportError,
)
from solidwriting.formats.docx.units import TwipsBox, half_points_to_px

W_NS = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'


def _parse(body: str, warnings: WarningSink | None = None) -> object:
    """Parse a body fragment through the document entry point."""
    sink = WarningSink() if warnings is None else warnings
    return parse_document_xml(document_xml(body), "word/document.xml", sink)


def _para(doc: object, index: int = 0) -> IRParagraph:
    """The ``index``-th block, asserted to be a paragraph."""
    block = doc.blocks[index]  # type: ignore[attr-defined]
    assert isinstance(block, IRParagraph)  
    return block


def _run(inline: object) -> IRInlineRun:
    assert isinstance(inline, IRInlineRun)  
    return inline


# ---------------------------------------------------------------------------
# Paragraph / run formatting


def test_paragraph_and_run_formatting_decode_to_ir():
    """Paragraph props + run text/bold land on IRParagraph/IRInlineRun."""
    body = (
        "<w:p><w:pPr><w:jc w:val=\"center\"/></w:pPr>"
        "<w:r><w:rPr><w:b/></w:rPr><w:t>Hello</w:t></w:r></w:p>"
    )
    doc = _parse(body)
    p = _para(doc)
    # - decode_para_props(pPr, ctx.warnings)
    assert p.props.align == "center"
    # - - one w:r → one run, props via decode_run_propsps
    assert len(p.inlines) == 1
    run = _run(p.inlines[0])
    assert run.text == "Hello"  # - (w:t accumulates)
    assert run.props.bold is True  # (onOff: bare <w:b/> = true)
    # - no custom field open → field_id stays unset
    assert p.field_id is None


def test_off_toggles_decode_as_explicit_false_not_absent():
    """w:val="0"/"false" must read False (an OFF override survives the cascade)."""
    body = (
        "<w:p><w:r><w:rPr><w:b w:val=\"0\"/><w:i w:val=\"false\"/><w:caps w:val=\"0\"/>"
        "</w:rPr><w:t>x</w:t></w:r></w:p>"
    )
    p = _para(_parse(body))
    props = _run(p.inlines[0]).props
    # (decode_run_props); onOff - the
    # "0"/"false" spellings are DEFINED falses, not absent keys.
    assert props.bold is False
    assert props.italic is False
    assert props.caps is False


def test_breaks_flush_the_pending_text_and_keep_their_type():
    """w:br splits the run; w:type=page/column picks the break flavor."""
    body = (
        "<w:p>"
        "<w:r><w:t>a</w:t><w:br/><w:t>b</w:t></w:r>"
        "<w:r><w:br w:type=\"page\"/><w:br w:type=\"column\"/><w:br/></w:r>"
        "</w:p>"
    )
    p = _para(_parse(body))
    inlines = p.inlines
    # - - flush then emit the typed break
    assert len(inlines) == 6
    assert _run(inlines[0]).text == "a"
    assert isinstance(inlines[1], IRInlineBreak)
    assert inlines[1].props is not None
    assert _run(inlines[2]).text == "b"
    assert isinstance(inlines[3], IRInlineBreak) and inlines[3].page is True
    assert isinstance(inlines[4], IRInlineBreak) and inlines[4].column is True
    assert isinstance(inlines[5], IRInlineBreak) and inlines[5].props is not None


# ---------------------------------------------------------------------------
# Field machine


def test_body_custom_field_registers_and_stamps_its_result_blocks():
    """A non-built-in complex field becomes doc.fields["field0"] + fieldId."""
    body = (
        "<w:p>"
        "<w:r><w:fldChar w:fldCharType=\"begin\"/></w:r>"
        "<w:r><w:instrText> SHOWPARTS \"A\" </w:instrText></w:r>"
        "<w:r><w:fldChar w:fldCharType=\"separate\"/></w:r>"
        "<w:r><w:t>cached</w:t></w:r>"
        "</w:p>"
        "<w:p><w:r><w:t>next</w:t></w:r></w:p>"
        "<w:p><w:r><w:fldChar w:fldCharType=\"end\"/></w:r></w:p>"
    )
    doc = _parse(body)
    # - decideCustomField at `separate`
    assert doc.fields is not None  # -
    field = doc.fields["field0"]
    # - - non-built-in instruction → kind "custom"
    assert field.kind == "custom"
    assert field.name == "SHOWPARTS"
    assert "SHOWPARTS" in field.instruction
    # + - markBlock stamps the block being built
    # (the opening paragraph, every paragraph while open, and the closing one).
    for i in range(3):
        assert _para(doc, i).field_id == "field0"
    # - - one w:r still yields a single run
    assert _run(_para(doc, 0).inlines[-1]).text == "cached"


def test_header_complex_page_field_becomes_a_live_page_token():
    """Bands turn a complex PAGE field into {page}; the cached result is dropped."""
    hdr = header_part_xml(
        "<w:p>"
        "<w:r><w:fldChar w:fldCharType=\"begin\"/></w:r>"
        "<w:r><w:instrText> PAGE </w:instrText></w:r>"
        "<w:r><w:fldChar w:fldCharType=\"separate\"/></w:r>"
        "<w:r><w:t>7</w:t></w:r>"
        "<w:r><w:fldChar w:fldCharType=\"end\"/></w:r>"
        "</w:p>"
    )
    blocks = parse_header_footer_xml(hdr, "word/header1.xml", WarningSink())
    p = _para(type("D", (), {"blocks": blocks})())
    # - - fieldTokens mode: emit {page}, suppress
    # the cached result (it would duplicate the live token).
    assert len(p.inlines) == 1
    run = _run(p.inlines[0])
    assert run.text == "{page}"  # - fieldToken
    # - bands run with trackFields:false → no field_id
    assert run.field_id is None


def test_header_fldsimple_numpages_field_becomes_a_pages_token():
    """w:fldSimple NUMPAGES → {pages}, styled like the field's first run."""
    ftr = footer_part_xml(
        "<w:p><w:fldSimple w:instr=\" NUMPAGES \">"
        "<w:r><w:rPr><w:b/></w:rPr><w:t>300</w:t></w:r>"
        "</w:fldSimple></w:p>"
    )
    blocks = parse_header_footer_xml(ftr, "word/footer1.xml", WarningSink())
    p = _para(type("D", (), {"blocks": blocks})())
    # - - token replaces the cached content
    assert len(p.inlines) == 1
    run = _run(p.inlines[0])
    assert run.text == "{pages}"  # NUMPAGES precedes PAGE -
    assert run.props.bold is True  # - firstRunProps (first w:r's rPr)


def test_toc_field_instruction_surfaces_on_the_paragraph():
    """The verbatim TOC instrText rides on IRParagraph.toc_field (TOC is builtin)."""
    body = (
        "<w:p>"
        "<w:r><w:fldChar w:fldCharType=\"begin\"/></w:r>"
        r"<w:r><w:instrText>TOC \o &quot;1-3&quot; \h \z \u</w:instrText></w:r>"
        "<w:r><w:fldChar w:fldCharType=\"separate\"/></w:r>"
        "<w:r><w:t>Heading</w:t></w:r>"
        "<w:r><w:fldChar w:fldCharType=\"end\"/></w:r>"
        "</w:p>"
    )
    doc = _parse(body)
    p = _para(doc)
    # - first TOC instrText is captured verbatim;
    # - surfaced as para.tocField. &quot; decodes to `"` in the text node.
    assert p.toc_field == r'TOC \o "1-3" \h \z \u'
    # TOC is a BUILTIN field name (solidwriting.model.fields BUILTIN_FIELDS) →
    # decideCustomField  never opens a registry slot.
    assert doc.fields is None  # - (only if non-empty)
    assert _run(p.inlines[-1]).text == "Heading"  # - skipped (not BUILTIN_INLINE)


# ---------------------------------------------------------------------------
# Content controls (w:sdt)


def test_block_sdt_registers_and_stamps_the_sdt_path():
    """A block-level control lands in doc.sdts and wraps its blocks' sdtPath."""
    body = (
        "<w:sdt><w:sdtPr><w:alias w:val=\"Picker\"/><w:tag w:val=\"pick\"/></w:sdtPr>"
        "<w:sdtContent><w:p><w:r><w:t>in</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    )
    doc = _parse(body)
    # - - id allocated, props registered
    assert list(doc.sdts) == ["sdt0"]
    assert doc.sdts["sdt0"].alias == "Picker"  # -
    assert doc.sdts["sdt0"].tag == "pick"
    assert doc.sdts["sdt0"].type == "richText"  # default when no w:text
    p = _para(doc)
    # - block stack stamped at the w:p emit site
    assert p.sdt_path == ("sdt0",)
    # - INLINE stack is separate and still empty here
    assert _run(p.inlines[0]).sdt_path is None


def test_sdt_without_properties_unwraps_with_a_warning():
    """A bare w:sdt wrapper is transparent: unwrap + warn, no registry entry."""
    sink = WarningSink()
    body = "<w:sdt><w:sdtContent><w:p><w:r><w:t>plain</w:t></w:r></w:p></w:sdtContent></w:sdt>"
    doc = _parse(body, sink)
    # - - no usable w:sdtPr → walk through
    assert doc.sdts == {}
    assert _para(doc).sdt_path is None
    assert sink.list[0].code == "sdt-unwrapped"  


def test_inline_sdt_path_snapshots_onto_the_runs_it_wraps():
    """Inline controls stamp sdtPath on their runs only (not the trailing run)."""
    body = (
        "<w:p>"
        "<w:sdt><w:sdtPr><w:alias w:val=\"Chip\"/></w:sdtPr>"
        "<w:sdtContent><w:r><w:t>x</w:t></w:r></w:sdtContent></w:sdt>"
        "<w:r><w:t>y</w:t></w:r>"
        "</w:p>"
    )
    doc = _parse(body)
    p = _para(doc)
    assert list(doc.sdts) == ["sdt0"]  # - (inline push)
    assert len(p.inlines) == 2
    assert _run(p.inlines[0]).sdt_path == ("sdt0",)  
    assert _run(p.inlines[1]).sdt_path is None  


def test_band_sdt_registry_joins_the_body_id_space():
    """Header parsing seeds nextSdt from the inherited registry size (no clash)."""
    doc = _parse(
        "<w:sdt><w:sdtPr><w:alias w:val=\"One\"/></w:sdtPr>"
        "<w:sdtContent><w:p/></w:sdtContent></w:sdt>"
    )
    hdr = header_part_xml(
        "<w:sdt><w:sdtPr><w:alias w:val=\"Two\"/></w:sdtPr>"
        "<w:sdtContent><w:p/></w:sdtContent></w:sdt>"
    )
    blocks = parse_header_footer_xml(hdr, "word/header1.xml", WarningSink(), sdts=doc.sdts)
    # - body counter starts at 0
    assert list(doc.sdts)[0] == "sdt0"
    # - band counter seeds at the number of document controls,
    # and the shared registry dict is mutated in place (same object).
    assert doc.sdts["sdt1"].alias == "Two"
    p = _para(type("D", (), {"blocks": blocks})())
    assert p.sdt_path == ("sdt1",)  


# ---------------------------------------------------------------------------
# Section properties


def test_body_sect_pr_decodes_geometry_bands_columns_and_borders():
    body = (
        "<w:p/>"
        "<w:sectPr>"
        "<w:headerReference w:type=\"default\" r:id=\"rId2\"/>"
        "<w:headerReference w:type=\"first\" r:id=\"rId5\"/>"
        "<w:footerReference w:type=\"even\" r:id=\"rId9\"/>"
        "<w:type w:val=\"evenPage\"/>"
        "<w:pgSz w:w=\"12240\" w:h=\"15840\"/>"
        "<w:pgMar w:top=\"1440\" w:right=\"1440\" w:bottom=\"1440\" w:left=\"1440\""
        " w:header=\"720\" w:footer=\"720\"/>"
        "<w:cols w:num=\"2\" w:space=\"720\" w:sep=\"1\"/>"
        "<w:pgNumType w:start=\"3\"/>"
        "<w:pgBorders w:offsetFrom=\"text\">"
        "<w:top w:val=\"single\" w:sz=\"24\" w:space=\"24\" w:color=\"FF0000\"/>"
        "</w:pgBorders>"
        "<w:lnNumType w:countBy=\"1\" w:restart=\"newPage\" w:distance=\"360\"/>"
        "<w:titlePg/>"
        "</w:sectPr>"
    )
    doc = _parse(body)
    sec = doc.section
    assert sec is not None  # - (body w:sectPr)
    assert sec.page_width_twips == 12240  # -
    assert sec.page_height_twips == 15840  # -
    assert sec.margin_twips == TwipsBox(top=1440, right=1440, bottom=1440, left=1440)  # -
    assert sec.header_dist_twips == 720  # -
    assert sec.footer_dist_twips == 720  # -
    assert sec.header_refs == BandRefs(default="rId2", first="rId5")  # -, -
    assert sec.footer_refs == BandRefs(even="rId9")  # -
    assert sec.title_pg is True  
    # No w:col children + w:num=2 → count/space/sep only
    assert sec.columns == IRColumns(count=2, space_twips=720, sep=True)
    assert sec.page_number_start == 3  # -
    borders = sec.page_borders
    assert borders is not None and borders.offset_from == "text"  # -
    assert borders.top == IRPageBorderEdge(  # -
        style="single", sz=24, space=24, color="FF0000"
    )
    assert sec.line_numbering == IRLineNumbering(  # -
        count_by=1, restart="newPage", distance_twips=360
    )
    assert sec.break_type == "evenPage"  # -


# ---------------------------------------------------------------------------
# Tables: gridSpan / vMerge / row props


def test_table_cells_carry_grid_span_vmerge_and_row_props():
    body = (
        "<w:tbl>"
        "<w:tr><w:trPr><w:trHeight w:val=\"400\" w:hRule=\"atLeast\"/>"
        "<w:cantSplit/><w:tblHeader/></w:trPr>"
        "<w:tc><w:tcPr><w:gridSpan w:val=\"2\"/></w:tcPr>"
        "<w:p><w:r><w:t>span</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr>"
        "<w:tc><w:tcPr><w:vMerge/></w:tcPr><w:p><w:r><w:t>c</w:t></w:r></w:p></w:tc>"
        "<w:tc><w:tcPr><w:vMerge w:val=\"restart\"/></w:tcPr>"
        "<w:p><w:r><w:t>r</w:t></w:r></w:p></w:tc>"
        "</w:tr>"
        "</w:tbl>"
    )
    doc = _parse(body)
    block = doc.blocks[0]
    assert isinstance(block, IRTable)  # -
    assert len(block.rows) == 2
    row0, row1 = block.rows
    # - - hRule atLeast/cantSplit/tblHeader kept;
    # an "auto" rule would be dropped (only enforceable rules pin height).
    assert row0.props is not None
    assert row0.props.height_twips == 400
    assert row0.props.height_rule == "atLeast"
    assert row0.props.cant_split is True
    assert row0.props.tbl_header is True
    assert row1.props is None  # - (no w:trPr → None)
    # - gridSpan defaults to 1, else numAttr
    assert row0.cells[0].grid_span == 2
    assert row1.cells[0].grid_span == 1
    # - - bare w:vMerge means "continue";
    # w:val="restart" is the START cell (not a continuation).
    assert row1.cells[0].v_merge_continue is True
    assert row1.cells[1].v_merge_continue is False
    # - - cell content is a full block story
    cell_p = row0.cells[0].blocks[0]
    assert isinstance(cell_p, IRParagraph)
    assert _run(cell_p.inlines[0]).text == "span"


def test_trheight_without_h_rule_imports_as_word_default_at_least():
    """An absent w:hRule means OOXML's default atLeast.

    Measured via reference engine on a reference OOXML document: every trHeight
    without an hRule attribute reports wdRowHeightAtLeast (10/10 such rows);
    an explicit ``w:hRule="auto"`` stays a dropped content-only hint."""
    body = (
        "<w:tbl>"
        "<w:tr><w:trPr><w:trHeight w:val=\"407\"/></w:trPr>"
        "<w:tc><w:p><w:r><w:t>a</w:t></w:r></w:p></w:tc></w:tr>"
        "<w:tr><w:trPr><w:trHeight w:val=\"500\" w:hRule=\"auto\"/></w:trPr>"
        "<w:tc><w:p><w:r><w:t>b</w:t></w:r></w:p></w:tc></w:tr>"
        "</w:tbl>"
    )
    doc = _parse(body)
    block = doc.blocks[0]
    assert isinstance(block, IRTable)
    props0 = block.rows[0].props
    assert props0 is not None
    assert props0.height_twips == 407
    assert props0.height_rule == "atLeast"
    # explicit auto → pure hint → dropped, leaving no row props
    assert block.rows[1].props is None


# ---------------------------------------------------------------------------
# VML (legacy w:pict)


def test_vml_rect_shape_parses_geometry_fill_and_stroke():
    body = (
        "<w:p><w:r><w:pict>"
        "<v:rect style=\"position:absolute;margin-left:0pt;width:72pt;height:36pt\""
        " filled=\"f\" strokecolor=\"#FF0000\"/>"
        "</w:pict></w:r></w:p>"
    )
    p = _para(_parse(body))
    inline = p.inlines[0]
    assert isinstance(inline, IRInlineShape)  # -
    assert inline.preset == "rect"  # - (v:rect)
    # - - "72pt" → 72 × 12700 EMU (bare = pt)
    assert inline.width_emu == 72 * 12700
    assert inline.height_emu == 36 * 12700
    assert inline.fill == IRShapeFillNone()  # filled="f" - - vmlBool
    # strokecolor → lowercase hex; no strokeweight → the synthesized 0.75pt
    # default outline ( -, -).
    assert inline.stroke == IRShapeStrokeSolid(color="#ff0000", width_pt=0.75)


def test_vml_picture_with_imagedata_maps_to_an_image():
    body = (
        "<w:p><w:r><w:pict>"
        "<v:shape style=\"width:50pt;height:25pt\">"
        "<v:imagedata r:id=\"rId4\"/>"
        "</v:shape>"
        "</w:pict></w:r></w:p>"
    )
    p = _para(_parse(body))
    inline = p.inlines[0]
    # - - v:imagedata wins over the shape path
    from solidwriting.formats.docx.types import IRInlineImage

    assert isinstance(inline, IRInlineImage)
    assert inline.rel_id == "rId4"
    assert inline.anchored is False  # w:pict images are inline, not anchors
    assert inline.width_emu == 50 * 12700
    assert inline.height_emu == 25 * 12700


# ---------------------------------------------------------------------------
# OMML → MathML


def test_display_equation_converts_omml_and_carries_align_and_scale():
    body = (
        "<w:p><w:pPr><w:rPr><w:sz w:val=\"32\"/></w:rPr></w:pPr>"
        "<m:oMathPara><m:oMathParaPr><m:jc m:val=\"centerGroup\"/></m:oMathParaPr>"
        "<m:oMath><m:r><m:t>x</m:t></m:r><m:r><m:t>+</m:t></m:r>"
        "<m:r><m:t>1</m:t></m:r></m:oMath></m:oMathPara></w:p>"
    )
    doc = _parse(body)
    block = doc.blocks[0]
    assert isinstance(block, IRMath)  # - (w:p math para)
    assert block.display is True
    assert block.align == "center"  # centerGroup → center - -
    # sz=32 half-points → px, relative to the 22px display base;
    # |scale-1| >= 0.02 so the field IS recorded.
    assert block.scale == half_points_to_px(32) / EQUATION_DISPLAY_PX

    assert block.root == MathRow(
        children=(MathIdent(text="x"), MathOperator(text="+"), MathNumber(text="1"))
    )


def test_equation_paragraph_at_the_default_size_carries_no_scale():
    body = (
        "<w:p><w:pPr><w:rPr><w:sz w:val=\"33\"/></w:rPr></w:pPr>"
        "<m:oMathPara><m:oMath><m:r><m:t>y</m:t></m:r></m:oMath></m:oMathPara></w:p>"
    )
    block = _parse(body).blocks[0]
    assert isinstance(block, IRMath)
    # 33 half-points = 22px = EQUATION_DISPLAY_PX → scale ≈ 1 → omitted
    # (abs(scale - 1) < 0.02 → None).
    assert block.scale is None


def test_inline_equation_becomes_a_math_inline_run():
    body = "<w:p><m:oMath><m:r><m:t>y</m:t></m:r></m:oMath></w:p>"
    p = _para(_parse(body))
    inline = p.inlines[0]
    # - - inline m:oMath → mathInline
    assert isinstance(inline, IRInlineMath)
    assert inline.root == MathRow(children=(MathIdent(text="y"),))


# ---------------------------------------------------------------------------
# Style cascade (§17.7.3 toggle XOR)

_XOR_STYLES = (
    f"<w:styles {W_NS}>"
    "<w:style w:type=\"paragraph\" w:styleId=\"A\">"
    "<w:name w:val=\"A\"/><w:rPr><w:b/><w:i/></w:rPr></w:style>"
    "<w:style w:type=\"character\" w:styleId=\"B\">"
    "<w:name w:val=\"B\"/><w:rPr><w:b/></w:rPr></w:style>"
    "</w:styles>"
)


def test_style_toggles_xor_across_levels():
    """Paragraph-style bold + character-style bold = NOT bold (§17.7.3)."""
    data = parse_styles_xml(_XOR_STYLES, WarningSink())
    resolver = create_style_resolver(data, EMPTY_THEME)
    merged = resolver.run("A", IRRunProps(style_id="B"))
    # - - out[t] is whether the paragraph and run booleans differ from the base
    # with RUN_TOGGLES : bold True from BOTH levels cancels…
    assert merged.bold is False
    # …while a single-level true (italic: paragraph style only) stays on.
    assert merged.italic is True


def test_direct_formatting_is_absolute_over_the_xor():
    """Direct w:b wins over the cascade either way; None highlight clears too."""
    data = parse_styles_xml(_XOR_STYLES, WarningSink())
    resolver = create_style_resolver(data, EMPTY_THEME)
    # - direct formatting is absolute (§17.7.3 exempts it)
    assert resolver.run("A", IRRunProps(bold=False)).bold is False
    assert resolver.run("A", IRRunProps(bold=True)).bold is True
    # The XOR'd layer said False; a direct True still wins (absolute).
    assert resolver.run("A", IRRunProps(style_id="B", bold=True)).bold is True
    # Tri-state: an explicit None (highlight clear) overrides the cascade's MISSING
    # (mergeRun copies defined keys - - - and keeps it).
    assert resolver.run("A", IRRunProps(highlight=None)).highlight is None


# ---------------------------------------------------------------------------


def _parse_with_background(color: str) -> object:
    xml = (
        f'<?xml version="1.0"?><w:document {W_NS}>'
        f'<w:background w:color="{color}"/>'
        "<w:body><w:p><w:r><w:t>hi</w:t></w:r></w:p></w:body></w:document>"
    )
    return parse_document_xml(xml, "word/document.xml", WarningSink())


def test_page_color_is_read_off_the_document_root():
    """w:background/@w:color lands on IRDocument.page_color_hex."""
    doc = _parse_with_background("FF0000")
    # - - document-global sibling of w:body
    assert doc.page_color_hex == "FF0000"
    # the post-literal assignment (
    # collect-then-freeze site) …
    auto = _parse_with_background("auto")
    # … while "auto" is explicitly excluded at, so the field stays unset.
    assert auto.page_color_hex is None
    plain = _parse("<w:p><w:r><w:t>x</w:t></w:r></w:p>")
    assert plain.page_color_hex is None  # - (absent)


def test_malformed_document_raises_import_error():
    """No w:document/w:body root → ImportError MALFORMED_XML naming the part."""
    with pytest.raises(DocxImportError) as exc:
        parse_document_xml("<w:oops/>", "word/document.xml", WarningSink())
    # -
    assert exc.value.code == "MALFORMED_XML"
    assert "word/document.xml" in str(exc.value)


def test_truncated_body_raises_import_error():
    """A body that never closes is malformed, not an empty document."""
    with pytest.raises(DocxImportError) as exc:
        parse_document_xml(
            "<w:document><w:body><w:p/>", "word/document.xml", WarningSink()
        )
    assert exc.value.code == "MALFORMED_XML"
    assert "word/document.xml" in str(exc.value)


# ---------------------------------------------------------------------------
# Footnotes / endnotes


def test_footnotes_skip_pseudo_notes_and_key_real_ones_by_id():
    xml = (
        f"<w:footnotes {W_NS}>"
        "<w:footnote w:type=\"separator\" w:id=\"-1\"><w:p/></w:footnote>"
        "<w:footnote w:type=\"continuationSeparator\" w:id=\"0\"><w:p/></w:footnote>"
        "<w:footnote w:id=\"1\"><w:p><w:r><w:t>Note one</w:t></w:r></w:p></w:footnote>"
        "</w:footnotes>"
    )
    notes = parse_footnotes_xml(xml, "word/footnotes.xml", WarningSink())
    # - - any w:type marks a pseudo-note
    assert list(notes) == ["1"]
    blocks = notes["1"]
    # - - the note body walks as a block story
    assert len(blocks) == 1
    p = blocks[0]
    assert isinstance(p, IRParagraph)
    assert _run(p.inlines[0]).text == "Note one"


def test_endnotes_mirror_the_footnote_story():
    xml = (
        f"<w:endnotes {W_NS}>"
        "<w:endnote w:type=\"separator\" w:id=\"-1\"><w:p/></w:endnote>"
        "<w:endnote w:id=\"2\"><w:p><w:r><w:t>Done</w:t></w:r></w:p></w:endnote>"
        "</w:endnotes>"
    )
    notes = parse_endnotes_xml(xml, "word/endnotes.xml", WarningSink())
    # - - same type-skip as footnotes
    assert list(notes) == ["2"]
    p = notes["2"][0]
    assert isinstance(p, IRParagraph)
    assert _run(p.inlines[0]).text == "Done"


# ---------------------------------------------------------------------------
# Bookmarks - UTF-16 offsets


def test_bookmark_marker_offsets_count_utf16_code_units():
    body = (
        "<w:p><w:r><w:t>\U0001F600</w:t></w:r>"
        "<w:bookmarkStart w:id=\"1\" w:name=\"Anchor\"/>"
        "<w:r><w:t>z</w:t></w:r>"
        "<w:bookmarkEnd w:id=\"1\"/></w:p>"
    )
    p = _para(_parse(body))
    # - the bookmark NAME rides on the paragraph
    assert p.bookmarks == ("Anchor",)
    markers = p.bookmark_markers
    assert markers is not None and len(markers) == 2  
    start, end = markers
    # UTF-16: String length counts UTF-16 code units, so the astral emoji is
    # TWO units - inlineOffset  uses u16_len.
    assert start.kind == "start" and start.name == "Anchor"
    assert start.offset == 2  # (offset: inlineOffset(out))
    assert start.inline_index == 1  # out.length at push time
    assert end.kind == "end"
    assert end.offset == 3  # (end marker, same helper)
    assert end.inline_index == 2
    # Both markers share the pairing id from w:id.
    assert start.id == end.id == "1"


# ---------------------------------------------------------------------------
# List numbering (numbering.xml)


def test_numbering_levels_are_sparse_with_holes_for_skipped_ilvls():
    xml = (
        f"<w:numbering {W_NS}>"
        "<w:abstractNum w:abstractNumId=\"0\">"
        "<w:lvl w:ilvl=\"0\"><w:start w:val=\"1\"/><w:numFmt w:val=\"decimal\"/>"
        "<w:lvlText w:val=\"%1.\"/></w:lvl>"
        "<w:lvl w:ilvl=\"2\"><w:start w:val=\"5\"/><w:numFmt w:val=\"lowerLetter\"/>"
        "<w:lvlText w:val=\"%3.\"/></w:lvl>"
        "</w:abstractNum>"
        "<w:num w:numId=\"7\"><w:abstractNumId w:val=\"0\"/></w:num>"
        "</w:numbering>"
    )
    data = parse_numbering_xml(xml)
    assert list(data) == ["7"]  # (keyed by numId)
    definition = data["7"]
    assert definition.id == "7"
    # - - parseLevels fills skipped positions with holes

    assert len(definition.levels) == 3
    assert definition.levels[1] is None
    assert definition.levels[0] == IRListLevel(
        format="decimal", lvl_text="%1.", start=1, suffix="tab"
    )
    assert definition.levels[2] == IRListLevel(
        format="lowerLetter", lvl_text="%3.", start=5, suffix="tab"
    )


def test_ptab_margin_becomes_positioned_markers() -> None:
    """w:ptab (margin-relative) becomes C0 sentinels in the run text; the
    layout side resolves \\x02/\\x03 to margin-center/right positioned tabs
    (OOXML ignores the paragraph's stop chain for them)."""
    doc = _parse(
        "<w:p><w:r>"
        '<w:t xml:space="preserve">L</w:t>'
        '<w:ptab w:relativeTo="margin" w:alignment="center"/>'
        '<w:t xml:space="preserve">C</w:t>'
        '<w:ptab w:relativeTo="margin" w:alignment="right"/>'
        '<w:t xml:space="preserve">R</w:t>'
        "</w:r></w:p>"
    )
    inline = _run(_para(doc).inlines[0])
    assert inline.text == "L\x02C\x03R"


def test_ptab_indent_relative_degrades_to_tab() -> None:
    """Non-margin ptab has no margin anchor to emulate - it degrades to an
    ordinary tab (stop-chain/default-interval) instead of being dropped."""
    doc = _parse(
        "<w:p><w:r>"
        '<w:t xml:space="preserve">L</w:t>'
        '<w:ptab w:relativeTo="indent" w:alignment="center"/>'
        '<w:t xml:space="preserve">R</w:t>'
        "</w:r></w:p>"
    )
    inline = _run(_para(doc).inlines[0])
    assert inline.text == "L\tR"


def test_run_content_roundtrips_ptab_markers() -> None:
    """Export resolves the sentinels back to real w:ptab elements (and plain
    tabs to w:tab); C0 controls can never leak into serialized w:t text."""
    from solidwriting.formats.docx.document_xml import run_content

    xml = run_content("A\x02B\x03C\tD")
    assert "\x02" not in xml and "\x03" not in xml
    assert '<w:ptab w:relativeTo="margin" w:alignment="center" w:leader="none"/>' in xml
    assert '<w:ptab w:relativeTo="margin" w:alignment="right" w:leader="none"/>' in xml
    assert "<w:tab/>" in xml
    assert "<w:t>A</w:t>" in xml and "<w:t>B</w:t>" in xml
    assert "<w:t>C</w:t>" in xml and "<w:t>D</w:t>" in xml


def test_run_content_preserves_literal_line_feed_as_text() -> None:
    """Literal model newlines remain text; only the explicit break sentinel emits w:br."""
    from solidwriting.formats.docx.document_xml import run_content

    xml = run_content("Spans\n2 rows")
    assert "<w:t>Spans\n2 rows</w:t>" in xml
    assert "<w:br/>" not in xml
