# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for strict OOXML child order.

No Qt, no I/O."""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import replace

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.schema_order import (
    PPR_ORDER,
    RPR_ORDER,
    SECTPR_ORDER,
    TCPR_ORDER,
    order_children,
)
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CellBorder,
    CellBorders,
    CharStyle,
    Document,
    LineNumbering,
    PageMargins,
    ParaBorders,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TableBlock,
    TableCell,
    TableRow,
    TabStop,
)
from solidwriting.model.sample_doc import sample_doc

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=14,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#202124",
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

_n = [0]


def para(text: str, style: dict | None = None, char: dict | None = None) -> Paragraph:
    _n[0] += 1
    return Paragraph(
        id=f"p{_n[0]}",
        revision=0,
        runs=(Run(text=text, style=replace(CHAR, **(char or {}))),),
        style=replace(PARA, **(style or {})),
    )


def exported_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/document.xml").decode("utf-8")


def settings_xml(doc: Document) -> str:
    with zipfile.ZipFile(io.BytesIO(write_docx(doc).bytes)) as zf:
        return zf.read("word/settings.xml").decode("utf-8")


def expect_schema_order(container: str, order: tuple[str, ...]) -> None:
    r"""
    Assert the child element tags found in `container` XML appear in `order`'s
    sequence - i.e. the schema position of each child is non-decreasing.
    """
    rank = {t: i for i, t in enumerate(order)}
    tags = [
        m.group(1) for m in re.finditer(r"<([\w]+:[\w]+)[\s/>]", container) if m.group(1) in rank
    ]
    ranks = [rank[t] for t in tags]
    for i in range(1, len(ranks)):
        assert ranks[i] >= ranks[i - 1], (
            f"{tags[i - 1]} (schema #{ranks[i - 1]}) must not precede "
            f"{tags[i]} (schema #{ranks[i]})"
        )


def first_block(xml: str, tag: str) -> str:
    open_ = xml.find(f"<{tag}>")
    open_attr = open_ if open_ >= 0 else xml.find(f"<{tag} ")
    end = xml.find(f"</{tag}>", open_attr)
    return xml[open_attr:end] if open_attr >= 0 and end >= 0 else ""


# ---------------------------------------------------------------------------


def test_stably_reorders_to_the_given_schema_order() -> None:
    r"""
    "stably reorders to the given schema order"
    """
    # tabs(11) < bidi(19) < spacing(22) < jc(27): pushed out of order, sorted in.
    sorted_tags = order_children(["<w:jc/>", "<w:spacing/>", "<w:tabs/>", "<w:bidi/>"], PPR_ORDER)
    assert sorted_tags == ["<w:tabs/>", "<w:bidi/>", "<w:spacing/>", "<w:jc/>"]


def test_keeps_equal_rank_elements_in_insertion_order_stable() -> None:
    r"""
    "keeps equal-rank elements in insertion order (stable)"
    """
    a = '<w:headerReference w:type="default"/>'
    b = '<w:headerReference w:type="first"/>'
    assert order_children([b, a], SECTPR_ORDER) == [b, a]


def test_sorts_unrecognized_tags_to_the_end_preserving_order() -> None:
    r"""
    "sorts unrecognized tags to the end, preserving order"
    """
    assert order_children(["<w:zzz/>", "<w:jc/>", "<w:aaa/>"], PPR_ORDER) == [
        "<w:jc/>",
        "<w:zzz/>",
        "<w:aaa/>",
    ]


# ---------------------------------------------------------------------------


def test_w_ppr_tabs_shading_borders_precede_spacing_jc() -> None:
    r"""
    "w:pPr - tabs/shading/borders precede spacing/jc"
    """
    xml = exported_xml(
        Document(
            section=SECTION,
            blocks=(
                para(
                    "x",
                    {
                        "tab_stops": (TabStop(pos_px=96, align="left"),),
                        "shading": "#ffff00",
                        "borders": ParaBorders(
                            bottom=CellBorder(style="single", width_px=1, color="#000000")
                        ),
                        "keep_with_next": True,
                        "align": "center",
                    },
                ),
            ),
        )
    )
    expect_schema_order(first_block(xml, "w:pPr"), PPR_ORDER)
    # The specific violation OOXML rejected: w:tabs after w:spacing.
    ppr = first_block(xml, "w:pPr")
    assert ppr.find("<w:tabs") < ppr.find("<w:spacing")
    assert ppr.find("<w:shd") < ppr.find("<w:tabs")


def test_w_rpr_w_spacing_letter_w_sz_precede_w_u_effects_land_in_sequence() -> None:
    r"""
    "w:rPr - w:spacing(letter)/w:sz precede w:u; effects land in sequence"
    """
    xml = exported_xml(
        Document(
            section=SECTION,
            blocks=(
                para(
                    "x",
                    {},
                    {
                        "letter_spacing_px": 1,
                        "underline": True,
                        "double_strikethrough": True,
                        "kerning_min_px": 2,
                        "emphasis_mark": "dot",
                    },
                ),
            ),
        )
    )
    # First rPr is the run's.
    expect_schema_order(first_block(xml, "w:rPr"), RPR_ORDER)


def test_w_tcpr_w_tcborders_precedes_w_shd() -> None:
    r"""
    "w:tcPr - w:tcBorders precedes w:shd"
    """
    table = TableBlock(
        id="t1",
        revision=0,
        width_mode="fixed",
        rows=(
            TableRow(
                cells=(
                    TableCell(
                        id="cell1",
                        blocks=(para("c"),),
                        shading="#ff0000",
                        borders=CellBorders(
                            top=CellBorder(style="single", width_px=1, color="#000000")
                        ),
                    ),
                ),
            ),
        ),
    )
    xml = exported_xml(Document(section=SECTION, blocks=(table,)))
    tcpr = first_block(xml, "w:tcPr")
    expect_schema_order(tcpr, TCPR_ORDER)
    assert tcpr.find("<w:tcBorders") < tcpr.find("<w:shd")


def test_w_sectpr_w_type_precedes_w_pgsz_w_lnnumtype() -> None:
    r"""
    "w:sectPr - w:type precedes w:pgSz/w:lnNumType"
    """
    xml = exported_xml(
        Document(
            section=replace(
                SECTION, line_numbering=LineNumbering(count_by=1), break_type="evenPage"
            ),
            blocks=(para("x"),),
        )
    )
    sectpr = first_block(xml, "w:sectPr")
    expect_schema_order(sectpr, SECTPR_ORDER)
    assert sectpr.find("<w:type") < sectpr.find("<w:pgSz")
    assert sectpr.find("<w:pgSz") < sectpr.find("<w:lnNumType")


def test_settings_xml_w_defaulttabstop_precedes_w_evenandoddheadersandfooters() -> None:
    r"""
    "settings.xml - w:defaultTabStop precedes w:evenAndOddHeaders"
    """
    xml = settings_xml(
        Document(
            section=replace(SECTION, header_even=(para("e"),), header=(para("h"),)),
            blocks=(para("x"),),
            default_tab_stop_px=96,
        )
    )
    assert xml.find("<w:defaultTabStop") < xml.find("<w:evenAndOddHeaders")


def test_settings_xml_w_documentprotection_sits_between_margins_and_tabstop() -> None:
    r"""
    "settings.xml - w:documentProtection sits between w:mirrorMargins and w:defaultTabStop"
    """
    xml = settings_xml(
        Document(
            section=SECTION,
            blocks=(para("x"),),
            mirror_margins=True,
            default_tab_stop_px=96,
            document_protection_xml='<w:documentProtection w:edit="forms"/>',
        )
    )
    assert xml.find("<w:mirrorMargins") < xml.find("<w:documentProtection")
    assert xml.find("<w:documentProtection") < xml.find("<w:defaultTabStop")


def test_every_property_block_in_the_real_showcase_document_is_schema_ordered() -> None:
    r"""
    "every property block in the real showcase document is schema-ordered"
    """
    # The offline showcase example exports exactly
    # this document - the file the reporter could not open in OOXML. Scan
    # EVERY w:pPr / w:rPr / w:tcPr / w:sectPr in the output, not just crafted cases.
    xml = exported_xml(sample_doc())
    # Collapse nested blocks to a self-closing stub so a container is checked on its
    # OWN direct children only. A pPr embeds the paragraph-mark w:rPr and a section-
    # break w:sectPr, whose descendants (w:spacing, w:shd, …) also exist at pPr level
    # and would otherwise be misread as out-of-order pPr children.
    collapse = lambda s: re.sub(r"<w:rPr>[\s\S]*?</w:rPr>", "<w:rPr/>", re.sub(  # noqa: E731
        r"<w:sectPr[\s\S]*?</w:sectPr>", "<w:sectPr/>", s
    ))
    containers = [
        (re.compile(r"<w:pPr>[\s\S]*?</w:pPr>"), PPR_ORDER),
        (re.compile(r"<w:rPr>[\s\S]*?</w:rPr>"), RPR_ORDER),
        (re.compile(r"<w:tcPr>[\s\S]*?</w:tcPr>"), TCPR_ORDER),
        (re.compile(r"<w:sectPr[\s\S]*?</w:sectPr>"), SECTPR_ORDER),
    ]
    scanned = 0
    # pPr first: collapse its nested rPr/sectPr, then check. The other containers are
    # leaf-level (no same-name or overlapping-tag nesting) so are checked as-is.
    for m in containers[0][0].finditer(xml):
        expect_schema_order(collapse(m.group(0)), PPR_ORDER)
        scanned += 1
    for re_, order in containers[1:]:
        for m in re_.finditer(xml):
            expect_schema_order(m.group(0), order)
            scanned += 1
    assert scanned > 20  # sanity: the showcase is feature-rich


def test_the_full_sweep_still_re_imports_equal_order_change_is_lossless() -> None:
    r"""
    "the full sweep still re-imports equal (order change is lossless)"
    """
    doc = Document(
        section=SECTION,
        blocks=(
            para(
                "x",
                {
                    "tab_stops": (TabStop(pos_px=96, align="left"),),
                    "shading": "#ffff00",
                    "align": "center",
                },
            ),
        ),
    )
    re_ = run_import(write_docx(doc).bytes).doc
    p = re_.blocks[0]
    assert isinstance(p, Paragraph)
    assert p.style.align == "center"
    assert p.style.tab_stops is not None and p.style.tab_stops[0].pos_px == 96
    assert p.style.shading is not None and p.style.shading.lower() == "#ffff00"
