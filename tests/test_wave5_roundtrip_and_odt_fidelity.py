# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests for DOCX schema/round-trip overrides and ODT drawing/layout parity."""

from __future__ import annotations

import io
import zipfile

from solidwriting.formats.docx.pipeline import run_import as run_docx_import
from solidwriting.formats.docx.settings_xml import SettingsXmlOptions, settings_xml
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.formats.odt import run_odt_import, write_odt
from solidwriting.model.document import (
    CharStyle,
    ColumnsSpec,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionBreak,
    SectionPatch,
    SectionProps,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    TabStop,
)
from solidwriting.model.stylesheet import NamedStyle, Stylesheet


def _odt_zip(content_xml: str, styles_xml: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        zf.writestr("content.xml", content_xml)
        zf.writestr("styles.xml", styles_xml)
    return buf.getvalue()


def _char() -> CharStyle:
    return CharStyle(
        font_family="Calibri",
        font_size_px=14.0,
        bold=False,
        italic=False,
        underline=False,
        strikethrough=False,
        color="#000000",
    )


def _para(pid: str, text: str, **pkw: object) -> Paragraph:
    base: dict[str, object] = {
        "align": "left",
        "line_height": 1.15,
        "space_before_px": 0.0,
        "space_after_px": 0.0,
        "indent_first_line_px": 0.0,
        "indent_left_px": 0.0,
    }
    base.update(pkw)
    return Paragraph(
        id=pid,
        revision=0,
        runs=(Run(text=text, style=_char()),),
        style=ParaStyle(**base),  # type: ignore[arg-type]
    )


def test_docx_settings_xml_never_emits_non_guid_in_w15_doc_id() -> None:
    xml_hex = settings_xml(SettingsXmlOptions(even_and_odd=False, doc_id="64EAA2AF"))
    assert "w15:docId" not in xml_hex
    assert 'w14:docId w14:val="64EAA2AF"' in xml_hex

    # If captured extra XML already carries w14:docId, do not duplicate it.
    xml_dup = settings_xml(
        SettingsXmlOptions(
            even_and_odd=False,
            doc_id="64EAA2AF",
            settings_extra_xml=('<w14:docId w14:val="64EAA2AF"></w14:docId>',),
        )
    )
    assert "w15:docId" not in xml_dup
    assert xml_dup.count("<w14:docId") == 1

    guid = "{61CB089A-8158-40FD-8294-D45E980DB31E}"
    xml_guid = settings_xml(SettingsXmlOptions(even_and_odd=False, doc_id=guid))
    assert f'w15:docId w15:val="{guid}"' in xml_guid


def test_docx_ptab_always_emits_required_w_leader_attribute() -> None:
    doc = Document(
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(top=72.0, right=72.0, bottom=72.0, left=72.0),
            header=(_para("h1", "Left\x02Center\x03Right"),),
        ),
        blocks=(_para("p1", "Body"),),
    )
    blob = write_docx(doc).bytes
    with zipfile.ZipFile(io.BytesIO(blob)) as zf:
        hdr = zf.read("word/header1.xml").decode("utf-8")
    assert 'w:relativeTo="margin" w:alignment="center" w:leader="none"' in hdr
    assert 'w:relativeTo="margin" w:alignment="right" w:leader="none"' in hdr


def test_docx_export_emits_explicit_zero_overrides_for_inherited_keep_next_and_indent() -> None:
    doc = Document(
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(top=72.0, right=72.0, bottom=72.0, left=72.0),
        ),
        stylesheet=Stylesheet(
            default_style_id="Normal",
            styles=(
                NamedStyle(
                    id="Normal",
                    name="Normal",
                    type="paragraph",
                    char={},
                    para={"indent_first_line_px": 37.8},
                ),
                NamedStyle(
                    id="Heading1",
                    name="heading 1",
                    type="paragraph",
                    based_on="Normal",
                    char={},
                    para={"keep_with_next": True},
                ),
            ),
            doc_defaults_xml=(
                "<w:docDefaults><w:pPrDefault><w:pPr>"
                '<w:ind w:firstLine="567"/>'
                "</w:pPr></w:pPrDefault></w:docDefaults>"
            ),
        ),
        blocks=(
            _para("p1", "Cleared indent", indent_first_line_px=0.0),
            _para(
                "p2",
                "Cleared keepNext",
                named_style="Heading1",
                keep_with_next=None,
                indent_first_line_px=0.0,
            ),
        ),
    )
    reopened = run_docx_import(write_docx(doc).bytes).doc
    p1, p2 = reopened.blocks[0], reopened.blocks[1]
    assert isinstance(p1, Paragraph) and isinstance(p2, Paragraph)
    assert p1.style.indent_first_line_px == 0.0
    assert not p2.style.keep_with_next
    assert p2.style.indent_first_line_px == 0.0


def test_odt_import_canonicalizes_legacy_xsl_fo_namespace_for_page_size() -> None:
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-styles '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:fo="http://www.w3.org/1999/XSL/Format">'
        "<office:automatic-styles>"
        '<style:page-layout style:name="pm1">'
        '<style:page-layout-properties fo:page-width="21cm" fo:page-height="29.7cm" '
        'fo:margin-top="2cm" fo:margin-bottom="2cm" fo:margin-left="2cm" fo:margin-right="2cm"/>'
        "</style:page-layout></office:automatic-styles>"
        '<office:master-styles>'
        '<style:master-page style:name="Standard" style:page-layout-name="pm1"/>'
        "</office:master-styles></office:document-styles>"
    )
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        "<office:body><office:text><text:p>A4 legacy</text:p></office:text></office:body>"
        "</office:document-content>"
    )
    doc = run_odt_import(_odt_zip(content, styles)).doc
    assert abs(doc.section.page_width_px - (21.0 * 96.0 / 2.54)) < 0.5
    assert abs(doc.section.page_height_px - (29.7 * 96.0 / 2.54)) < 0.5


def test_odt_import_applies_first_table_master_page_landscape() -> None:
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-styles '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0">'
        "<office:automatic-styles>"
        '<style:page-layout style:name="P1">'
        '<style:page-layout-properties fo:page-width="8.5in" fo:page-height="11in"/>'
        "</style:page-layout>"
        '<style:page-layout style:name="P2">'
        '<style:page-layout-properties fo:page-width="11in" fo:page-height="8.5in"/>'
        "</style:page-layout></office:automatic-styles>"
        "<office:master-styles>"
        '<style:master-page style:name="Standard" style:page-layout-name="P1"/>'
        '<style:master-page style:name="MP0" style:page-layout-name="P2"/>'
        "</office:master-styles></office:document-styles>"
    )
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0">'
        "<office:automatic-styles>"
        '<style:style style:name="TblLand" style:family="table" style:master-page-name="MP0"/>'
        "</office:automatic-styles>"
        "<office:body><office:text>"
        '<table:table table:style-name="TblLand"><table:table-column/>'
        "<table:table-row><table:table-cell><text:p>Wide</text:p></table:table-cell></table:table-row>"
        "</table:table></office:text></office:body></office:document-content>"
    )
    doc = run_odt_import(_odt_zip(content, styles)).doc
    assert abs(doc.section.page_width_px - 1056.0) < 0.5
    assert abs(doc.section.page_height_px - 816.0) < 0.5


def test_odt_import_unwraps_draw_group_svg_metadata_lists_and_fill_transparency() -> None:
    styles = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-styles '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0">'
        "<office:styles>"
        '<style:default-style style:family="graphic">'
        '<style:graphic-properties draw:fill="solid" draw:fill-color="#4472c4"/>'
        "</style:default-style></office:styles></office:document-styles>"
    )
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:style="urn:oasis:names:tc:opendocument:xmlns:style:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:draw="urn:oasis:names:tc:opendocument:xmlns:drawing:1.0" '
        'xmlns:fo="urn:oasis:names:tc:opendocument:xmlns:xsl-fo-compatible:1.0" '
        'xmlns:svg="urn:oasis:names:tc:opendocument:xmlns:svg-compatible:1.0">'
        "<office:automatic-styles>"
        '<style:style style:name="gr1" style:family="graphic">'
        '<style:graphic-properties style:horizontal-pos="from-left" '
        'style:horizontal-rel="paragraph" style:vertical-pos="from-top" '
        'style:vertical-rel="paragraph" style:wrap="run-through"/>'
        "</style:style>"
        '<style:style style:name="frTrans" style:family="graphic">'
        '<style:graphic-properties fo:background-color="transparent"/>'
        "</style:style>"
        '<style:style style:name="frOpaque" style:family="graphic">'
        '<style:graphic-properties fo:background-color="#44546a" '
        'draw:fill="solid" draw:fill-color="#44546a"/>'
        "</style:style>"
        '<text:list-style style:name="L1">'
        '<text:list-level-style-bullet text:level="1" text:bullet-char="•">'
        '<style:list-level-properties text:list-level-position-and-space-mode="label-alignment">'
        '<style:list-level-label-alignment fo:margin-left="0.5in" fo:text-indent="-0.25in"/>'
        "</style:list-level-properties></text:list-level-style-bullet></text:list-style>"
        "</office:automatic-styles>"
        "<office:body><office:text><text:p>"
        '<draw:g text:anchor-type="char" draw:style-name="gr1">'
        '<draw:frame draw:style-name="frTrans" svg:x="1in" svg:y="1in" '
        'svg:width="2in" svg:height="1in">'
        '<draw:text-box><text:list text:style-name="L1">'
        "<text:list-item><text:p>Card Item</text:p></text:list-item>"
        "</text:list></draw:text-box>"
        "<svg:title>Card</svg:title><svg:desc>Metadata</svg:desc>"
        "</draw:frame>"
        '<draw:frame draw:style-name="frOpaque" svg:x="1in" svg:y="2in" '
        'svg:width="2in" svg:height="1in">'
        "<draw:text-box><text:p>Header Box</text:p></draw:text-box>"
        "</draw:frame>"
        "</draw:g></text:p></office:text></office:body></office:document-content>"
    )
    doc = run_odt_import(_odt_zip(content, styles)).doc
    shapes = [b for b in doc.blocks if isinstance(b, ShapeBlock)]
    assert len(shapes) == 2
    assert isinstance(shapes[0].fill, ShapeFillNone)
    assert shapes[0].text is not None and shapes[0].text.blocks[0].runs[0].text == "Card Item"
    assert isinstance(shapes[1].fill, ShapeFillSolid) and shapes[1].fill.color == "#44546a"
    # Verify ODF 1.2 label-alignment list margins were parsed (0.5in = 48px, hanging = 24px).
    assert doc.lists is not None
    lvl = next(iter(doc.lists.values())).levels[0]
    assert abs(lvl.indent_left_px - 48.0) < 0.5
    assert abs(lvl.hanging_px - 24.0) < 0.5


def test_odt_roundtrip_preserves_tab_stops_and_multi_column_section() -> None:
    doc = Document(
        section=SectionProps(
            page_width_px=816.0,
            page_height_px=1056.0,
            margin_px=PageMargins(top=72.0, right=72.0, bottom=72.0, left=72.0),
        ),
        blocks=(
            _para(
                "p1",
                "Title\t2026",
                tab_stops=(TabStop(pos_px=480.0, align="right", leader="dot"),),
                section_break=SectionBreak(type="continuous", props=SectionPatch()),
            ),
            _para("p2", "Col A"),
            _para(
                "p3",
                "Col B",
                section_break=SectionBreak(
                    type="continuous",
                    props=SectionPatch(columns=ColumnsSpec(count=2, gap_px=24.0)),
                ),
            ),
        ),
    )
    reopened = run_odt_import(write_odt(doc).bytes).doc
    p1 = reopened.blocks[0]
    assert isinstance(p1, Paragraph)
    assert p1.style.tab_stops is not None and len(p1.style.tab_stops) == 1
    assert abs(p1.style.tab_stops[0].pos_px - 480.0) < 0.5
    assert p1.style.tab_stops[0].align == "right"
    assert p1.style.tab_stops[0].leader == "dot"
    p3 = reopened.blocks[2]
    assert isinstance(p3, Paragraph)
    assert p3.style.section_break is not None
    assert p3.style.section_break.props.columns is not None
    assert p3.style.section_break.props.columns.count == 2
