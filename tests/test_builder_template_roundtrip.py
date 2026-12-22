# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for builder template roundtrip."""

from __future__ import annotations

from typing import Any

from solidwriting.formats.builder import (
    CreateOptions,
    DocumentBuilder,
    NamedStyle,
    TableOptions,
    TemplateOptions,
)
from solidwriting.formats.builder.document_builder import Margins
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export


def _para(block: Any) -> Any:
    return block


def _make_template() -> bytes:
    """
    A "company template": custom style, custom page setup, branded header,
    and one body paragraph (which fromTemplate should discard by default).
    """
    doc = (
        DocumentBuilder.create(
            CreateOptions(id_seed="tpl", page_size="A4", margins=Margins(top=72, bottom=72))
        )
        .style(
            NamedStyle(
                id="BrandHeading",
                name="Brand Heading",
                char={"color": "#aa0000"},
                para={"space_before_px": 0},
                based_on="Heading1",
            )
        )
        .header(lambda h: h.paragraph("Acme Corp").align("right"))
        .footer(lambda f: f.paragraph("Page {page} of {pages}").align("center"))
        .paragraph("Template body placeholder — should be discarded")
        .with_style("BrandHeading")
        .build()
    )
    return run_export(doc, "docx").bytes




def test_carries_the_templates_stylesheet_section_and_bands_discards_the_body() -> None:
    """
    "carries the template's stylesheet, section, and bands; discards the body"
    """
    template = _make_template()
    b = DocumentBuilder.from_template(template, TemplateOptions(id_seed="gen"))

    # Body discarded, geometry + bands kept.
    assert "".join(r.text for blk in b.build().blocks for r in _para(blk).runs) == ""
    built = b.build()
    assert built.section.page_width_px == 794  # A4 from the template
    assert built.section.margin_px.top == 72
    assert _para(built.section.header[0]).runs[0].text == "Acme Corp"
    assert _para(built.section.footer[0]).runs[0].text == "Page {page} of {pages}"

    # The template's custom style resolves for new content.
    doc = (
        b.paragraph("Generated title")
        .with_style("BrandHeading")
        .paragraph("Body line")
        .table([["Item", "Qty"], ["Widget", "3"]], TableOptions(header_row=True))
        .bullet_list(["alpha", "beta"])
        .build()
    )
    title = _para(doc.blocks[0])
    assert title.style.named_style == "BrandHeading"
    assert title.runs[0].style.color == "#aa0000"
    assert title.runs[0].style.bold is True  # inherited via basedOn → Heading1

    # Builder ids live in their own namespace - disjoint from template-derived ids.
    assert all(blk.id.startswith("gen-") for blk in doc.blocks)


def test_keep_body_appends_after_the_templates_content() -> None:
    """
    "keepBody appends after the template's content"
    """
    template = _make_template()
    b = DocumentBuilder.from_template(template, TemplateOptions(keep_body=True))
    doc = b.paragraph("appended").build()
    assert len(doc.blocks) >= 2
    assert "Template body placeholder" in "".join(
        r.text for r in _para(doc.blocks[0]).runs
    )
    assert _para(doc.blocks[-1]).runs[0].text == "appended"


def test_the_built_document_survives_export_re_import() -> None:
    """
    "the built document survives export → re-import"
    """
    template = _make_template()
    b = DocumentBuilder.from_template(template)
    doc = (
        b.paragraph("Round trip")
        .with_style("BrandHeading")
        .paragraph("Plain text")
        .table([["a", "b"], ["c", "d"]])
        .numbered_list(["one", "two"])
        .build()
    )

    docx = run_export(doc, "docx")
    assert docx.bytes[0] == 0x50  # PK

    reimported = run_import(docx.bytes).doc
    assert len(reimported.blocks) == len(doc.blocks)
    heading = _para(reimported.blocks[0])
    assert heading.runs[0].text == "Round trip"
    assert heading.style.named_style == "BrandHeading"
    assert heading.runs[0].style.bold is True
    assert reimported.blocks[2].kind == "table"
    assert _para(reimported.blocks[3]).style.list is not None
    assert _para(reimported.section.header[0]).runs[0].text == "Acme Corp"
