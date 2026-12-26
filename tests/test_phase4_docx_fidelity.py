# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for OOXML/DOCX visual, table, typography, and chart fidelity."""

from __future__ import annotations

import base64

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import RunImportOpts
from solidwriting.formats.export_measure_host import install_measure_host
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.pdf.font_resolver import register_builtin_fonts
from solidwriting.formats.pdf.measure_context import PdfMeasureContext
from solidwriting.layout.clones import clone_family_for
from solidwriting.layout.metrics import swap_measure_context
from solidwriting.layout.prepare_cache import apply_case_transforms
from solidwriting.model.document import (
    CharStyle,
    Paragraph,
    Run,
    RunLang,
    ShapeBlock,
    TableBlock,
)
from tests.docx_fixture import (
    CONTENT_TYPES_XML,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
)

# Valid 1x1 red PNG
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)


def test_phase4_grouped_wpg_imports_nested_pic_members() -> None:
    body = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="2743200" cy="914400"/><wp:docPr id="1" name="Group"/>
        <a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingGroup">
          <wpg:wgp>
            <wpg:cNvGrpSpPr/>
            <wpg:grpSpPr><a:xfrm>
              <a:off x="0" y="0"/><a:ext cx="2743200" cy="914400"/>
              <a:chOff x="0" y="0"/><a:chExt cx="2743200" cy="914400"/>
            </a:xfrm></wpg:grpSpPr>
            <pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
              <pic:nvPicPr><pic:cNvPr id="2" name="Bg"/><pic:cNvPicPr/></pic:nvPicPr>
              <pic:blipFill>
                <a:blip r:embed="rId4" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
                  <a:extLst><a:ext uri="{28A0092B-C50C-407E-A947-70E740481C1C}"/></a:extLst>
                </a:blip>
                <a:srcRect/><a:stretch><a:fillRect/></a:stretch>
              </pic:blipFill>
              <pic:spPr>
                <a:xfrm><a:off x="0" y="0"/><a:ext cx="1371600" cy="914400"/></a:xfrm>
                <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
              </pic:spPr>
            </pic:pic>
            <wpg:grpSp>
              <wpg:cNvGrpSpPr/>
              <wpg:grpSpPr><a:xfrm>
                <a:off x="1371600" y="0"/><a:ext cx="1371600" cy="914400"/>
                <a:chOff x="0" y="0"/><a:chExt cx="1371600" cy="914400"/>
              </a:xfrm></wpg:grpSpPr>
              <pic:pic xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture">
                <pic:nvPicPr><pic:cNvPr id="3" name="Icon"/><pic:cNvPicPr/></pic:nvPicPr>
                <pic:blipFill>
                  <a:blip r:embed="rId4" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"/>
                  <a:stretch><a:fillRect/></a:stretch>
                </pic:blipFill>
                <pic:spPr>
                  <a:xfrm><a:off x="0" y="0"/><a:ext cx="685800" cy="457200"/></a:xfrm>
                  <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
                </pic:spPr>
              </pic:pic>
            </wpg:grpSp>
          </wpg:wgp>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    source = make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId4", type=REL_TYPES.image, target="media/img1.png")]
            ),
            "word/media/img1.png": _TINY_PNG,
        }
    )
    res = run_import(source, opts=RunImportOpts(collect_media_bytes=True))
    assert not any(w.code == "shape-group-picture-dropped" for w in res.warnings)
    shape = next(b for b in res.doc.blocks if isinstance(b, ShapeBlock))
    assert shape.group is not None
    assert len(shape.group.children) == 2
    assert shape.group.children[0].shape.fill_image_src is not None
    assert shape.group.children[0].shape.fill_image_stretch is True
    nested = shape.group.children[1].shape.group
    assert nested is not None and len(nested.children) == 1
    assert nested.children[0].shape.fill_image_src is not None
    assert nested.children[0].shape.fill_image_stretch is True


def test_phase4_table_unwraps_cell_and_row_sdt_wrappers() -> None:
    body = """<w:tbl>
      <w:tblGrid><w:gridCol w:w="2000"/><w:gridCol w:w="2000"/><w:gridCol w:w="4000"/></w:tblGrid>
      <w:tr>
        <w:sdt><w:sdtPr><w:alias w:val="Title"/></w:sdtPr><w:sdtContent>
          <w:tc><w:tcPr><w:gridSpan w:val="2"/></w:tcPr>
            <w:p><w:r><w:t>Banner</w:t></w:r></w:p>
          </w:tc>
        </w:sdtContent></w:sdt>
        <w:tc><w:p><w:r><w:t>RightCol</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:sdt><w:sdtContent>
        <w:tr>
          <w:tc><w:p><w:r><w:t>A</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>B</w:t></w:r></w:p></w:tc>
          <w:tc><w:p><w:r><w:t>C</w:t></w:r></w:p></w:tc>
        </w:tr>
      </w:sdtContent></w:sdt>
    </w:tbl>"""
    res = run_import(make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(body),
    }))
    tbl = next(b for b in res.doc.blocks if isinstance(b, TableBlock))
    assert len(tbl.rows) == 2
    assert len(tbl.rows[0].cells) == 2
    assert tbl.rows[0].cells[0].col_span == 2
    first_para = tbl.rows[0].cells[0].blocks[0]
    second_para = tbl.rows[0].cells[1].blocks[0]
    assert isinstance(first_para, Paragraph)
    assert isinstance(second_para, Paragraph)
    assert "".join(r.text for r in first_para.runs) == "Banner"
    assert "".join(r.text for r in second_para.runs) == "RightCol"
    assert len(tbl.rows[1].cells) == 3


def _char(**kw: object) -> CharStyle:
    base: dict[str, object] = {
        "font_family": "Calibri, serif",
        "font_size_px": 14.67,
        "bold": False,
        "italic": False,
        "underline": False,
        "strikethrough": False,
        "color": "#000000",
    }
    base.update(kw)
    return CharStyle(**base)  # type: ignore[arg-type]


def test_phase4_turkic_caps_and_small_caps_preserve_dotted_i() -> None:
    tr_run = Run(
        text="bilgi",
        style=_char(caps=True, lang=RunLang(val="tr-TR")),
    )
    bidi_tr_run = Run(
        text="tarih",
        style=_char(caps=True, lang=RunLang(val=None, bidi="tr-TR")),
    )
    en_run = Run(
        text="info",
        style=_char(caps=True, lang=RunLang(val="en-US")),
    )
    sc_tr_run = Run(
        text="Kimden",
        style=_char(small_caps=True, lang=RunLang(val="tr-TR")),
    )
    out = apply_case_transforms([tr_run, bidi_tr_run, en_run])
    assert [r.text for r in out] == ["BİLGİ", "TARİH", "INFO"]

    sc_out = apply_case_transforms([sc_tr_run])
    assert "".join(r.text for r in sc_out) == "KİMDEN"
    assert len(sc_out) == 2
    assert sc_out[1].style.font_size_px < sc_out[0].style.font_size_px


def test_phase4_modern_font_stacks_avoid_serif_fallback() -> None:
    assert clone_family_for("Calibri Light, serif") == ("Carlito", False)
    assert clone_family_for("Century Gothic, serif") == ("Inter", False)
    assert clone_family_for("Segoe UI Light, serif") == ("Arimo", False)
    assert clone_family_for("Cambria Math, serif") == ("Caladea", False)
    assert clone_family_for("Corbel, serif") == ("Carlito", False)


def test_phase4_table_conditional_first_row_applies_bold_and_theme_font() -> None:
    styles_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:docDefaults><w:rPrDefault><w:rPr>
        <w:rFonts w:ascii="Cambria" w:hAnsi="Cambria"/><w:sz w:val="22"/>
      </w:rPr></w:rPrDefault></w:docDefaults>
      <w:style w:type="table" w:styleId="GridAccent">
        <w:name w:val="Grid Accent"/>
        <w:tblStylePr w:type="firstRow">
          <w:rPr><w:rFonts w:asciiTheme="majorHAnsi" w:hAnsiTheme="majorHAnsi"/><w:b/></w:rPr>
        </w:tblStylePr>
      </w:style>
    </w:styles>"""
    theme_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <a:theme xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" name="T">
      <a:themeElements>
        <a:clrScheme name="C">
          <a:dk1><a:srgbClr val="000000"/></a:dk1>
          <a:lt1><a:srgbClr val="FFFFFF"/></a:lt1>
        </a:clrScheme>
        <a:fontScheme name="F">
          <a:majorFont><a:latin typeface="Calibri"/></a:majorFont>
          <a:minorFont><a:latin typeface="Cambria"/></a:minorFont>
        </a:fontScheme>
        <a:fmtScheme name="S">
          <a:fillStyleLst/><a:lnStyleLst/><a:effectStyleLst/><a:bgFillStyleLst/>
        </a:fmtScheme>
      </a:themeElements>
    </a:theme>"""
    body = """<w:tbl>
      <w:tblPr>
        <w:tblStyle w:val="GridAccent"/>
        <w:tblLook w:firstRow="1" w:noHBand="1" w:noVBand="1"/>
      </w:tblPr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Header</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:rPr><w:b w:val="0"/></w:rPr><w:t>ExplicitUnbold</w:t></w:r></w:p></w:tc>
      </w:tr>
      <w:tr>
        <w:tc><w:p><w:r><w:t>Body</w:t></w:r></w:p></w:tc>
        <w:tc><w:p><w:r><w:t>Body2</w:t></w:r></w:p></w:tc>
      </w:tr>
    </w:tbl>"""
    source = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(body),
        "word/styles.xml": styles_xml,
        "word/theme/theme1.xml": theme_xml,
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec(id="rId1", type=REL_TYPES.styles, target="styles.xml"),
            RelSpec(
                id="rId2",
                type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme",
                target="theme/theme1.xml",
            ),
        ]),
    })
    res = run_import(source)
    tbl = next(b for b in res.doc.blocks if isinstance(b, TableBlock))
    hdr_p0 = tbl.rows[0].cells[0].blocks[0]
    hdr_p1 = tbl.rows[0].cells[1].blocks[0]
    body_p0 = tbl.rows[1].cells[0].blocks[0]
    assert isinstance(hdr_p0, Paragraph)
    assert isinstance(hdr_p1, Paragraph)
    assert isinstance(body_p0, Paragraph)
    assert hdr_p0.runs[0].style.bold is True
    assert hdr_p0.runs[0].style.font_family == "Calibri, serif"
    assert hdr_p1.runs[0].style.bold is False
    assert body_p0.runs[0].style.bold is False


def test_phase4_explicit_list_indent_override_not_clamped() -> None:
    numbering_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <w:numbering xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:abstractNum w:abstractNumId="0">
        <w:lvl w:ilvl="0">
          <w:start w:val="1"/><w:numFmt w:val="none"/><w:lvlText w:val=""/>
          <w:pPr><w:ind w:left="792" w:hanging="432"/></w:pPr>
        </w:lvl>
      </w:abstractNum>
      <w:num w:numId="1"><w:abstractNumId w:val="0"/></w:num>
    </w:numbering>"""
    body = """<w:p>
      <w:pPr>
        <w:numPr><w:ilvl w:val="0"/><w:numId w:val="1"/></w:numPr>
        <w:ind w:left="0" w:hanging="432"/>
      </w:pPr>
      <w:r><w:t>Heading Override</w:t></w:r>
    </w:p>"""
    source = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(body),
        "word/numbering.xml": numbering_xml,
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec(id="rId1", type=REL_TYPES.numbering, target="numbering.xml"),
        ]),
    })
    res = run_import(source)
    para = next(b for b in res.doc.blocks if isinstance(b, Paragraph))
    assert para.style.list is not None
    lvl_indent = res.doc.lists["1"].levels[0].indent_left_px
    assert round(para.style.indent_left_px + lvl_indent, 2) == 0.0


def test_phase4_drawingml_chart_and_smartart_import_and_export_pdf() -> None:
    chart_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
                  xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
      <c:chart>
        <c:title><c:tx><c:rich>
          <a:bodyPr/><a:lstStyle/><a:p><a:r><a:t>Revenue</a:t></a:r></a:p>
        </c:rich></c:tx></c:title>
        <c:plotArea>
          <c:barChart><c:barDir val="col"/><c:grouping val="clustered"/>
            <c:ser>
              <c:idx val="0"/><c:tx><c:v>2026</c:v></c:tx>
              <c:spPr><a:solidFill><a:srgbClr val="004586"/></a:solidFill></c:spPr>
              <c:cat><c:strLit>
                <c:ptCount val="2"/>
                <c:pt idx="0"><c:v>Jan</c:v></c:pt><c:pt idx="1"><c:v>Feb</c:v></c:pt>
              </c:strLit></c:cat>
              <c:val><c:numLit>
                <c:ptCount val="2"/>
                <c:pt idx="0"><c:v>4.5</c:v></c:pt><c:pt idx="1"><c:v>8.2</c:v></c:pt>
              </c:numLit></c:val>
            </c:ser>
          </c:barChart>
        </c:plotArea>
        <c:legend><c:legendPos val="r"/></c:legend>
      </c:chart>
    </c:chartSpace>"""
    smartart_drawing_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
    <dsp:drawing xmlns:dsp="http://schemas.microsoft.com/office/drawing/2008/diagram"
                 xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
      <dsp:spTree>
        <dsp:sp>
          <dsp:spPr>
            <a:xfrm><a:off x="0" y="0"/><a:ext cx="1828800" cy="914400"/></a:xfrm>
            <a:prstGeom prst="roundRect"><a:avLst/></a:prstGeom>
            <a:solidFill><a:srgbClr val="4472C4"/></a:solidFill>
          </dsp:spPr>
          <dsp:txBody><a:p><a:r><a:rPr sz="1200"/><a:t>Step One</a:t></a:r></a:p></dsp:txBody>
        </dsp:sp>
      </dsp:spTree>
    </dsp:drawing>"""
    body = """<w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="4572000" cy="2743200"/><wp:docPr id="1" name="Chart 1"/>
        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/chart">
          <c:chart xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart"
                   xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                   r:id="rId10"/>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>
    <w:p><w:r><w:drawing>
      <wp:inline><wp:extent cx="3657600" cy="1828800"/><wp:docPr id="2" name="Diagram 1"/>
        <a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/diagram">
          <dgm:relIds xmlns:dgm="http://schemas.openxmlformats.org/drawingml/2006/diagram"
                      xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"
                      r:dm="rId11" r:lo="rId12" r:qs="rId13" r:cs="rId14"/>
        </a:graphicData></a:graphic>
      </wp:inline>
    </w:drawing></w:r></w:p>"""
    source = make_docx({
        "[Content_Types].xml": CONTENT_TYPES_XML,
        "word/document.xml": document_xml(body),
        "word/charts/chart1.xml": chart_xml,
        "word/diagrams/data1.xml": (
            "<dgm:dataModel xmlns:dgm='http://schemas.openxmlformats.org/drawingml/2006/diagram'/>"
        ),
        "word/diagrams/drawing1.xml": smartart_drawing_xml,
        "word/_rels/document.xml.rels": rels_xml([
            RelSpec(
                id="rId10",
                type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/chart",
                target="charts/chart1.xml",
            ),
            RelSpec(
                id="rId11",
                type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/diagramData",
                target="diagrams/data1.xml",
            ),
        ]),
    })
    res = run_import(source)
    assert not any(w.code == "chart-skipped" for w in res.warnings)
    shapes = [b for b in res.doc.blocks if isinstance(b, ShapeBlock)]
    assert len(shapes) == 2
    assert shapes[0].group is not None and len(shapes[0].group.children) >= 5
    assert shapes[1].group is not None and len(shapes[1].group.children) == 1

    register_builtin_fonts()
    install_measure_host()
    swap_measure_context(PdfMeasureContext())
    pdf = run_export(res.doc, "pdf")
    assert pdf.bytes.startswith(b"%PDF")
