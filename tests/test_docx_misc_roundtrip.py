# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Round-trip tests for miscellaneous DOCX features.

No Qt, no I/O beyond in-memory zip read/write through :mod:`zipfile`."""

from __future__ import annotations

import io
import itertools
import zipfile
from collections.abc import Mapping
from dataclasses import replace

import pytest
from docx_fixture import (
    CONTENT_TYPES_XML,
    PNG_1PX,
    REL_TYPES,
    RelSpec,
    document_xml,
    make_docx,
    rels_xml,
    simple_docx,
)

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    CompatSetting,
    Document,
    DrawingId,
    ImageAnchor,
    ImageBlock,
    ImageCrop,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    SymbolGlyph,
    TableBlock,
    TableCell,
    TableRow,
)
from solidwriting.model.sdt import SdtProps, SdtSymbol

CHAR = CharStyle(
    font_family="Times New Roman, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.5,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)
SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)

_n = itertools.count()


def run(text: str, patch: Mapping[str, object] | None = None) -> Run:
    return Run(text=text, style=replace(CHAR, **dict(patch or {})))


def para(runs: tuple[Run, ...]) -> Paragraph:
    return Paragraph(id=f"p{next(_n)}", revision=0, runs=runs, style=PARA)


def round_trip(doc: Document, images: Mapping[str, bytes] | None = None) -> Document:
    return run_import(write_docx(doc, images).bytes).doc


def exported_doc_xml(doc: Document, images: Mapping[str, bytes] | None = None) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc, images).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def exported_settings_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/settings.xml").decode("utf-8")


def exported_rels_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/_rels/document.xml.rels").decode("utf-8")


def first_para(d: Document) -> Paragraph:
    found = next((b for b in d.blocks if isinstance(b, Paragraph)), None)
    assert found is not None
    return found


def first_image(d: Document) -> ImageBlock:
    found = next((b for b in d.blocks if isinstance(b, ImageBlock)), None)
    assert found is not None
    return found


def first_table(d: Document) -> TableBlock:
    found = next((b for b in d.blocks if isinstance(b, TableBlock)), None)
    assert found is not None
    return found


def _near(expected: float, digits: int) -> pytest.approx:
    """Approximate equality: |diff| < 0.5 * 10^-digits."""
    return pytest.approx(expected, rel=0.0, abs=0.5 * 10.0**-digits)


# ── w:sym (symbol-font glyphs) ───────────────────────────────────────────────


def test_parses_w_sym_into_a_run_carrying_the_font_and_code_point() -> None:
    r"""
    "parses w:sym into a run carrying the font + code point (text = the decoded glyph)"
    """
    r = run_import(
        simple_docx('<w:p><w:r><w:sym w:font="Wingdings" w:char="F0E0"/></w:r></w:p>')
    ).doc
    run0 = next(x for x in first_para(r).runs if x.style.symbol is not None)
    assert run0.style.symbol == SymbolGlyph(font="Wingdings", char="F0E0")
    assert run0.text == chr(0xF0E0)  # code point U+F0E0
    # the font is set so the glyph paints in the symbol face, not body text
    assert "Wingdings" in run0.style.font_family


def test_emits_w_sym_not_w_t_on_export() -> None:
    r"""
    "emits w:sym (not w:t) on export"
    """
    doc = Document(
        section=SECTION,
        blocks=(
            para(
                (
                    run(
                        "x",
                        {
                            "font_family": "Wingdings, sans-serif",
                            "symbol": SymbolGlyph(font="Wingdings", char="F04A"),
                        },
                    ),
                )
            ),
        ),
    )
    assert '<w:sym w:font="Wingdings" w:char="F04A"/>' in exported_doc_xml(doc)


def test_falls_back_to_the_replacement_glyph_above_the_unicode_max() -> None:
    r"""
    "falls back to the replacement glyph for a code point above the Unicode max (no throw)"
    """
    # 0x110000 > 0x10FFFF is not a valid code point - import must survive.
    r = run_import(
        simple_docx('<w:p><w:r><w:sym w:font="Wingdings" w:char="110000"/></w:r></w:p>')
    ).doc
    run0 = next(x for x in first_para(r).runs if x.style.symbol is not None)
    assert run0.text == "�"
    assert run0.style.symbol == SymbolGlyph(font="Wingdings", char="110000")


def test_symbol_survives_a_model_export_re_import_round_trip() -> None:
    r"""
    "survives a model → export → re-import round-trip"
    """
    glyph = chr(0xF04A)
    doc = Document(
        section=SECTION,
        blocks=(
            para(
                (
                    run("before "),
                    run(
                        glyph,
                        {
                            "font_family": "Wingdings, sans-serif",
                            "symbol": SymbolGlyph(font="Wingdings", char="F04A"),
                        },
                    ),
                    run(" after"),
                )
            ),
        ),
    )
    out = first_para(round_trip(doc))
    sym = next(x for x in out.runs if x.style.symbol is not None)
    assert sym.style.symbol == SymbolGlyph(font="Wingdings", char="F04A")
    assert sym.text == glyph
    # the symbol run must NOT merge with the surrounding plain text
    assert len([x for x in out.runs if x.style.symbol is not None]) == 1


# ── a:srcRect (image crop) ───────────────────────────────────────────────────


def docx_with_image(body: str) -> bytes:
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml(body),
            "word/_rels/document.xml.rels": rels_xml(
                [RelSpec(id="rId10", type=REL_TYPES.image, target="media/img.png")]
            ),
            "word/media/img.png": PNG_1PX,
        }
    )


def cropped_drawing(left: int, top: int, right: int, bottom: int) -> str:
    return (
        '<w:drawing><wp:inline><wp:extent cx="914400" cy="914400"/>'
        '<a:graphic><a:graphicData><pic:pic><pic:blipFill><a:blip r:embed="rId10"/>'
        f'<a:srcRect l="{left}" t="{top}" r="{right}" b="{bottom}"/>'
        '<a:stretch><a:fillRect/></a:stretch></pic:blipFill></pic:pic>'
        "</a:graphicData></a:graphic></wp:inline></w:drawing>"
    )


def test_parses_a_src_rect_into_crop_fractions() -> None:
    r"""
    "parses a:srcRect (1/1000 percent) into 0..1 crop fractions"
    """
    r = run_import(
        docx_with_image(f"<w:p><w:r>{cropped_drawing(10000, 5000, 12500, 0)}</w:r></w:p>")
    ).doc
    assert first_image(r).crop == ImageCrop(left=0.1, top=0.05, right=0.125, bottom=0)


def test_ignores_a_degenerate_or_empty_src_rect() -> None:
    r"""
    "ignores a degenerate / empty srcRect (no crop)"
    """
    r = run_import(docx_with_image(f"<w:p><w:r>{cropped_drawing(0, 0, 0, 0)}</w:r></w:p>")).doc
    assert first_image(r).crop is None


def test_emits_a_src_rect_on_export_and_round_trips_the_crop() -> None:
    r"""
    "emits a:srcRect on export and round-trips the crop"
    """
    img = ImageBlock(
        id="img0",
        revision=0,
        src="img1",
        width_px=120,
        height_px=90,
        align="left",
        crop=ImageCrop(left=0.1, top=0.2, right=0.05, bottom=0.15),
    )
    doc = Document(section=SECTION, blocks=(img,))
    assert (
        '<a:srcRect l="10000" t="20000" r="5000" b="15000"/>'
        in exported_doc_xml(doc, {"img1": PNG_1PX})
    )
    back = first_image(round_trip(doc, {"img1": PNG_1PX}))
    assert back.crop == ImageCrop(left=0.1, top=0.2, right=0.05, bottom=0.15)


# ── image rotation - pic spPr a:xfrm@rot ─────────────────────────


def rotated_drawing(rot: int) -> str:
    return (
        '<w:drawing><wp:inline><wp:extent cx="914400" cy="914400"/>'
        '<a:graphic><a:graphicData><pic:pic><pic:blipFill>'
        '<a:blip r:embed="rId10"/><a:stretch><a:fillRect/></a:stretch></pic:blipFill>'
        f'<pic:spPr><a:xfrm rot="{rot}"><a:off x="0" y="0"/>'
        '<a:ext cx="914400" cy="914400"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr>'
        "</pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing>"
    )


def test_parses_pic_sp_pr_a_xfrm_rot_into_degrees() -> None:
    r"""
    "parses pic spPr a:xfrm@rot (60000ths) into degrees"
    """
    r = run_import(docx_with_image(f"<w:p><w:r>{rotated_drawing(1200000)}</w:r></w:p>")).doc
    assert first_image(r).rotation == 20


def test_ignores_rot_zero() -> None:
    r"""
    "ignores rot=0 (no rotation)"
    """
    r = run_import(docx_with_image(f"<w:p><w:r>{rotated_drawing(0)}</w:r></w:p>")).doc
    assert first_image(r).rotation is None


def test_emits_a_xfrm_rot_on_export_and_round_trips_the_rotation() -> None:
    r"""
    "emits a:xfrm@rot on export and round-trips the rotation (degrees ↔ 60000ths)"
    """
    img = ImageBlock(
        id="img0", revision=0, src="img1", width_px=120, height_px=90, align="left", rotation=20
    )
    doc = Document(section=SECTION, blocks=(img,))
    assert '<a:xfrm rot="1200000">' in exported_doc_xml(doc, {"img1": PNG_1PX})
    assert first_image(round_trip(doc, {"img1": PNG_1PX})).rotation == 20


def test_omits_the_rot_attribute_when_unrotated() -> None:
    r"""
    "omits the rot attribute when the image is unrotated"
    """
    img = ImageBlock(id="img0", revision=0, src="img1", width_px=120, height_px=90, align="left")
    xml = exported_doc_xml(Document(section=SECTION, blocks=(img,)), {"img1": PNG_1PX})
    assert "<a:xfrm>" in xml
    assert "<a:xfrm rot=" not in xml


def test_round_trips_a_rotated_image_inside_a_table_cell() -> None:
    r"""
    "round-trips a rotated image inside a table cell"
    """
    cell_img = ImageBlock(
        id="ci0", revision=0, src="img1", width_px=96, height_px=48, align="left", rotation=30
    )
    tbl = TableBlock(
        id="T0",
        revision=0,
        col_fractions=(1,),
        rows=(TableRow(cells=(TableCell(id="c0", blocks=(cell_img,)),)),),
    )
    out = first_table(round_trip(Document(section=SECTION, blocks=(tbl,)), {"img1": PNG_1PX}))
    img = next(b for b in out.rows[0].cells[0].blocks if isinstance(b, ImageBlock))
    assert img.rotation == 30


# ── inline image paragraph spacing ────────────────────────────────────


def test_pins_the_image_paragraph_to_zero_spacing_and_single_line() -> None:
    r"""
    "pins the image paragraph to zero before/after and single (auto) line spacing"
    """
    # The editor lays an image out at exactly heightPx with no paragraph spacing, so
    # consecutive images render flush. Without an explicit spacing override the image
    # w:p inherits Normal's space-after + line multiplier and OOXML opens an unclickable
    # gap around the image; pinning it keeps OOXML flush with the canvas.
    inline_image = ImageBlock(
        id="img0", revision=0, src="img1", width_px=150, height_px=110, align="left"
    )
    doc = Document(section=SECTION, blocks=(inline_image,))
    xml = exported_doc_xml(doc, {"img1": PNG_1PX})
    assert '<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>' in xml
    # w:spacing must precede w:jc in the CT_PPr schema sequence.
    assert xml.index("<w:spacing") < xml.index("<w:jc")
    # it is an inline drawing (no floating anchor), so the spacing applies to flow.
    assert "wp:inline" in xml


def test_still_round_trips_the_image_itself() -> None:
    r"""
    "still round-trips the image itself"
    """
    inline_image = ImageBlock(
        id="img0", revision=0, src="img1", width_px=150, height_px=110, align="left"
    )
    out = first_image(
        round_trip(Document(section=SECTION, blocks=(inline_image,)), {"img1": PNG_1PX})
    )
    assert out.width_px == _near(150, 0)
    assert out.height_px == _near(110, 0)


# ── anchored (floating) images inside a table cell ───────────────────────────

ANCHORED_DRAWING = (
    '<w:drawing><wp:anchor behindDoc="0" relativeHeight="2">'
    '<wp:positionH relativeFrom="column"><wp:posOffset>91440</wp:posOffset></wp:positionH>'
    '<wp:positionV relativeFrom="paragraph"><wp:posOffset>45720</wp:posOffset></wp:positionV>'
    '<wp:extent cx="914400" cy="457200"/><wp:wrapNone/>'
    '<a:graphic><a:graphicData><pic:pic><pic:blipFill><a:blip r:embed="rId10"/></pic:blipFill>'
    "</pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing>"
)


def test_keeps_an_anchored_image_inside_a_table_cell() -> None:
    r"""
    "keeps an anchored image inside a table cell (not dropped)"
    """
    body = (
        '<w:tbl><w:tblGrid><w:gridCol w:w="5000"/></w:tblGrid>'
        "<w:tr><w:tc><w:p><w:r><w:t>caption</w:t></w:r></w:p>"
        f"<w:p><w:r>{ANCHORED_DRAWING}</w:r></w:p></w:tc></w:tr></w:tbl>"
    )
    cell = first_table(run_import(docx_with_image(body)).doc).rows[0].cells[0]
    img = next((b for b in cell.blocks if isinstance(b, ImageBlock)), None)
    assert img is not None  # "the anchored in-cell image should survive import"
    assert img.anchor is not None
    assert img.anchor.behind is False


def test_round_trips_an_anchored_in_cell_image_through_export() -> None:
    r"""
    "round-trips an anchored in-cell image through export"
    """
    cell_img = ImageBlock(
        id="ci0",
        revision=0,
        src="img1",
        width_px=96,
        height_px=48,
        align="left",
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=10,
            offset_y_px=5,
            rel_from_h="column",
            rel_from_v="paragraph",
            z=2,
        ),
    )
    tcell = TableCell(id="tc0", blocks=(para((run("caption"),)), cell_img))
    tbl = TableBlock(id="T0", revision=0, col_fractions=(1,), rows=(TableRow(cells=(tcell,)),))
    out = first_table(round_trip(Document(section=SECTION, blocks=(tbl,)), {"img1": PNG_1PX}))
    img = next(b for b in out.rows[0].cells[0].blocks if isinstance(b, ImageBlock))
    assert img is not None  # "the anchored in-cell image should survive the round-trip"
    assert img.anchor is not None
    assert img.anchor.rel_from_h == "column"


# ── settings.xml: w:defaultTabStop + w:compat ────────────────────────────────


def docx_with_settings(settings: str) -> bytes:
    return make_docx(
        {
            "[Content_Types].xml": CONTENT_TYPES_XML,
            "word/document.xml": document_xml("<w:p><w:r><w:t>hi</w:t></w:r></w:p>"),
            "word/settings.xml": (
                '<?xml version="1.0"?>'
                '<w:settings xmlns:w="http://schemas.openxmlformats.org/'
                'wordprocessingml/2006/main">'
                f"{settings}</w:settings>"
            ),
        }
    )


def test_parses_a_non_default_tab_stop_and_round_trips_compat_settings() -> None:
    r"""
    "parses a non-default w:defaultTabStop into px and round-trips compat settings"
    """
    compat = (
        '<w:compat><w:compatSetting w:name="compatibilityMode" '
        'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/></w:compat>'
    )
    r = run_import(docx_with_settings(f'<w:defaultTabStop w:val="1440"/>{compat}')).doc
    assert r.default_tab_stop_px == _near(96, 1)  # 1440 twips = 1in = 96px
    assert r.compat_settings == (
        CompatSetting(
            name="compatibilityMode",
            uri="http://schemas.microsoft.com/office/word",
            val="15",
        ),
    )


def test_treats_the_720_twip_default_as_no_override() -> None:
    r"""
    "treats OOXML's 720-twip default as 'no override' (keeps the model field absent)"
    """
    r = run_import(docx_with_settings('<w:defaultTabStop w:val="720"/>')).doc
    assert r.default_tab_stop_px is None


def test_does_not_emit_settings_a_re_import_would_discard() -> None:
    r"""
    "does NOT emit settings a re-import would discard (empty-name compat / non-positive tab stop)"
    """
    doc = Document(
        section=SECTION,
        blocks=(para((run("hi"),)),),
        default_tab_stop_px=0,  # non-positive → must be skipped (matches the importer)
        compat_settings=(CompatSetting(name="", uri="u", val="1"),),  # empty name → filtered
    )
    xml = exported_settings_xml(doc)
    assert "w:defaultTabStop" not in xml
    assert "w:compatSetting" not in xml


def test_emits_tab_stop_and_compat_setting_on_export_and_round_trips() -> None:
    r"""
    "emits w:defaultTabStop + w:compatSetting on export and round-trips them"
    """
    doc = Document(
        section=SECTION,
        blocks=(para((run("hi"),)),),
        default_tab_stop_px=72,
        compat_settings=(
            CompatSetting(
                name="compatibilityMode",
                uri="http://schemas.microsoft.com/office/word",
                val="15",
            ),
        ),
    )
    xml = exported_settings_xml(doc)
    assert '<w:defaultTabStop w:val="1080"/>' in xml  # 72px = 0.75in = 1080 twips
    assert '<w:compatSetting w:name="compatibilityMode"' in xml
    out = round_trip(doc)
    assert out.default_tab_stop_px == _near(72, 1)
    assert out.compat_settings == (
        CompatSetting(
            name="compatibilityMode",
            uri="http://schemas.microsoft.com/office/word",
            val="15",
        ),
    )


def test_preserves_w15_doc_id_accepting_the_w14_variant_too() -> None:
    r"""
    "preserves w15:docId (accepting the w14 variant too)"
    """
    guid = "{2E7A3C41-9B0D-4F1E-8A2B-1C3D4E5F6071}"
    r15 = run_import(docx_with_settings(f'<w15:docId w15:val="{guid}"/>')).doc
    assert r15.doc_id == guid
    # Older producers emit it under w14 - still accepted.
    r14 = run_import(docx_with_settings(f'<w14:docId w14:val="{guid}"/>')).doc
    assert r14.doc_id == guid
    # Export re-emits it (declaring the w15 namespace) and it round-trips.
    doc = Document(section=SECTION, blocks=(para((run("hi"),)),), doc_id=guid)
    xml = exported_settings_xml(doc)
    assert 'xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml"' in xml
    assert f'<w15:docId w15:val="{guid}"/>' in xml
    assert round_trip(doc).doc_id == guid


def test_round_trips_w_documentprotection_so_a_forms_lock_survives_a_save() -> None:
    r"""
    "round-trips w:documentProtection verbatim, so a forms lock survives a save"
    """
    guard = (
        '<w:documentProtection w:edit="forms" w:enforcement="1" '
        'w:cryptProviderType="rsaAES" w:cryptAlgorithmSid="14" '
        'w:cryptSpinCount="100000"/>'
    )
    r = run_import(docx_with_settings(guard)).doc
    # Kept verbatim - OOXML's password attributes are a hash this implementation cannot
    # verify, so they are copied, never re-decoded.
    kept = r.document_protection_xml
    assert kept is not None and kept.startswith("<w:documentProtection")
    for piece in ('w:edit="forms"', 'w:enforcement="1"', 'w:cryptSpinCount="100000"'):
        assert piece in kept
    # The part is regenerated on export, so the lock has to be written back.
    xml = exported_settings_xml(r)
    for piece in (
        "<w:documentProtection",
        'w:edit="forms"',
        'w:enforcement="1"',
        'w:cryptAlgorithmSid="14"',
        'w:cryptSpinCount="100000"',
    ):
        assert piece in xml
    # A file with no lock stays unlocked on both sides (none is invented).
    plain = run_import(docx_with_settings("")).doc
    assert plain.document_protection_xml is None
    assert "w:documentProtection" not in exported_settings_xml(plain)


# ── w14:paraId / w14:textId - persistent paragraph identity ──────────────────


def test_parses_w14_para_id_and_text_id_and_re_emits_them() -> None:
    r"""
    "parses w14:paraId/textId onto the paragraph and re-emits them"
    """
    r = run_import(
        simple_docx(
            '<w:p w14:paraId="12AB34CD" w14:textId="77777777">'
            "<w:r><w:t>hi</w:t></w:r></w:p>"
        )
    ).doc
    p = first_para(r)
    assert p.para_id == "12AB34CD"
    assert p.text_id == "77777777"
    xml = exported_doc_xml(r)
    assert 'w14:paraId="12AB34CD"' in xml
    assert 'w14:textId="77777777"' in xml
    assert first_para(round_trip(r)).para_id == "12AB34CD"


def test_a_paragraph_without_an_id_emits_no_w14_para_id() -> None:
    r"""
    "a paragraph without an id emits no w14:paraId"
    """
    doc = Document(section=SECTION, blocks=(para((run("plain"),)),))
    assert "w14:paraId" not in exported_doc_xml(doc)


def test_de_dups_a_para_id_shared_by_two_blocks() -> None:
    r"""
    "de-dups a paraId shared by two blocks (copy/paste clone) - emits it once"
    """
    a = replace(para((run("first"),)), para_id="AAAA0001")
    b = replace(para((run("clone"),)), para_id="AAAA0001")
    xml = exported_doc_xml(Document(section=SECTION, blocks=(a, b)))
    assert xml.count('w14:paraId="AAAA0001"') == 1


# ── w14:checkedState / w14:uncheckedState - checkbox glyph round-trip ──────────


def _cb_doc() -> Document:
    return Document(
        section=SECTION,
        sdts={
            "cb": SdtProps(
                type="checkbox",
                checked=True,
                checked_symbol=SdtSymbol(font="MS Gothic", val="2612"),
                unchecked_symbol=SdtSymbol(font="MS Gothic", val="2610"),
            )
        },
        blocks=(para((run("☒", {"sdt_path": ("cb",)}),)),),
    )


def test_emits_both_checkbox_states_inside_w14_checkbox_and_round_trips() -> None:
    r"""
    "emits both states inside w14:checkbox and round-trips them"
    """
    xml = exported_doc_xml(_cb_doc())
    assert '<w14:checkedState w14:font="MS Gothic" w14:val="2612"/>' in xml
    assert '<w14:uncheckedState w14:font="MS Gothic" w14:val="2610"/>' in xml
    back = round_trip(_cb_doc())
    props = next(s for s in (back.sdts or {}).values() if s.type == "checkbox")
    assert props.checked_symbol == SdtSymbol(font="MS Gothic", val="2612")
    assert props.unchecked_symbol == SdtSymbol(font="MS Gothic", val="2610")


def test_upper_cases_a_lowercase_hex_code_point_on_import() -> None:
    r"""
    "upper-cases a lowercase hex code point on import"
    """
    cb = (
        "<w14:checkbox><w14:checked w14:val=\"1\"/>"
        '<w14:checkedState w14:font="Wingdings" w14:val="f0fe"/></w14:checkbox>'
    )
    body = (
        f'<w:p><w:sdt><w:sdtPr><w:tag w:val="c"/>{cb}</w:sdtPr>'
        "<w:sdtContent><w:r><w:t>☒</w:t></w:r></w:sdtContent></w:sdt></w:p>"
    )
    doc = run_import(simple_docx(body)).doc
    props = next(s for s in (doc.sdts or {}).values() if s.type == "checkbox")
    assert props.checked_symbol == SdtSymbol(font="Wingdings", val="F0FE")


# ── linked ("Link to File") images - a:blip r:link + External rel ────────────

LINKED_URL = "https://example.com/linked.png"


def _linked_img() -> ImageBlock:
    return ImageBlock(
        id="lnk0",
        revision=0,
        src=LINKED_URL,
        external_src=LINKED_URL,
        width_px=120,
        height_px=90,
        align="left",
    )


def test_emits_blip_r_link_and_an_external_rel_without_packed_bytes() -> None:
    r"""
    "emits a:blip r:link + a TargetMode=External rel (no packed bytes)"
    """
    doc = Document(section=SECTION, blocks=(_linked_img(),))
    # No images map entry needed - a linked image carries no bytes.
    xml = exported_doc_xml(doc)
    assert "r:link=" in xml
    assert "r:embed=" not in xml
    rels = exported_rels_xml(doc)
    assert f'Target="{LINKED_URL}"' in rels
    assert 'TargetMode="External"' in rels


def test_round_trips_the_external_url_through_export_and_re_import() -> None:
    r"""
    "round-trips the external URL through export → re-import"
    """
    doc = Document(section=SECTION, blocks=(_linked_img(),))
    back = first_image(round_trip(doc))
    assert back.src == LINKED_URL
    assert back.external_src == LINKED_URL


# ── wp14 anchored-drawing round-trip ──────────────────────────────
# (2) wp14:anchorId/editId (drawing identity) round-trip, with export de-dup.

WP14_POSITIONED_DRAWING = (
    '<w:drawing><wp:anchor behindDoc="0" relativeHeight="5">'
    '<wp:positionH relativeFrom="page"><mc:AlternateContent>'
    '<mc:Choice Requires="wp14"><wp14:pctPosHOffset>25000</wp14:pctPosHOffset></mc:Choice>'
    "<mc:Fallback><wp:posOffset>1905000</wp:posOffset></mc:Fallback>"
    "</mc:AlternateContent></wp:positionH>"
    '<wp:positionV relativeFrom="paragraph"><mc:AlternateContent>'
    '<mc:Choice Requires="wp14"><wp14:pctPosVOffset>10000</wp14:pctPosVOffset></mc:Choice>'
    "<mc:Fallback><wp:posOffset>914400</wp:posOffset></mc:Fallback>"
    "</mc:AlternateContent></wp:positionV>"
    '<wp:extent cx="914400" cy="457200"/><wp:wrapNone/>'
    '<a:graphic><a:graphicData><pic:pic><pic:blipFill><a:blip r:embed="rId10"/></pic:blipFill>'
    "</pic:pic></a:graphicData></a:graphic></wp:anchor></w:drawing>"
)


def test_recovers_the_mc_fallback_pos_offset_for_a_percent_positioned_float() -> None:
    r"""
    "recovers the mc:Fallback wp:posOffset for a wp14 percent-positioned float (was 0)"
    """
    r = run_import(docx_with_image(f"<w:p><w:r>{WP14_POSITIONED_DRAWING}</w:r></w:p>")).doc
    img = first_image(r)
    assert img.anchor is not None
    # 1905000 EMU = 200px, 914400 EMU = 96px - both read as 0 before the fix.
    assert img.anchor.offset_x_px == _near(200, 0)
    assert img.anchor.offset_y_px == _near(96, 0)


def test_parses_wp14_anchor_id_and_edit_id_off_an_inline_image() -> None:
    r"""
    "parses wp14:anchorId/editId off an inline image"
    """
    drawing = (
        '<w:drawing><wp:inline wp14:anchorId="12AB34CD" wp14:editId="55667788">'
        '<wp:extent cx="914400" cy="914400"/>'
        '<a:graphic><a:graphicData><pic:pic><pic:blipFill><a:blip r:embed="rId10"/>'
        "</pic:blipFill></pic:pic></a:graphicData></a:graphic></wp:inline></w:drawing>"
    )
    r = run_import(docx_with_image(f"<w:p><w:r>{drawing}</w:r></w:p>")).doc
    assert first_image(r).drawing_id == DrawingId(anchor_id="12AB34CD", edit_id="55667788")


def test_emits_wp14_anchor_id_and_edit_id_and_round_trips_them() -> None:
    r"""
    "emits wp14:anchorId/editId (+ namespace) and round-trips them"
    """
    id_img = ImageBlock(
        id="di0",
        revision=0,
        src="img1",
        width_px=96,
        height_px=96,
        align="left",
        drawing_id=DrawingId(anchor_id="12AB34CD", edit_id="55667788"),
    )
    doc = Document(section=SECTION, blocks=(id_img,))
    xml = exported_doc_xml(doc, {"img1": PNG_1PX})
    assert 'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing"' in xml
    assert 'wp14:anchorId="12AB34CD"' in xml
    assert 'wp14:editId="55667788"' in xml
    back = first_image(round_trip(doc, {"img1": PNG_1PX}))
    assert back.drawing_id == DrawingId(anchor_id="12AB34CD", edit_id="55667788")


def test_de_dups_a_drawing_anchor_id_shared_by_two_images() -> None:
    r"""
    "de-dups a drawing anchorId shared by two images (copy/paste clone) - emits it once"
    """
    id_img = ImageBlock(
        id="di0",
        revision=0,
        src="img1",
        width_px=96,
        height_px=96,
        align="left",
        drawing_id=DrawingId(anchor_id="12AB34CD", edit_id="55667788"),
    )
    a = replace(id_img, id="a")
    b = replace(id_img, id="b")
    xml = exported_doc_xml(Document(section=SECTION, blocks=(a, b)), {"img1": PNG_1PX})
    assert xml.count('wp14:anchorId="12AB34CD"') == 1
