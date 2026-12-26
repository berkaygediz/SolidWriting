# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regression tests: a DOCX export with a live TOC must ask OOXML to update fields."""

from __future__ import annotations

import io
import zipfile
from dataclasses import replace

from solidwriting.formats.export_pipeline import run_export, run_export_to_path
from solidwriting.model.document import (
    CharStyle,
    Document,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
    TocEntry,
)

SECTION = SectionProps(
    page_width_px=816,
    page_height_px=1056,
    margin_px=PageMargins(top=96, right=96, bottom=96, left=96),
)
CHAR = CharStyle(
    font_family="Georgia",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
)
PARA = ParaStyle(
    align="left",
    line_height=1.2,
    space_before_px=0,
    space_after_px=0,
    indent_first_line_px=0,
    indent_left_px=0,
)


def para(id: str, text: str, style: ParaStyle | None = None) -> Paragraph:
    return Paragraph(
        id=id,
        revision=0,
        runs=(Run(text=text, style=CHAR),),
        style=style if style is not None else PARA,
    )


def toc_doc() -> Document:
    return Document(
        section=SECTION,
        blocks=(
            para(
                "t1",
                "Intro",
                replace(PARA, toc_entry=TocEntry(target_id="h1", level=1)),
            ),
            para("h1", "Intro", replace(PARA, named_style="heading1")),
        ),
    )


def plain_doc() -> Document:
    return Document(
        section=SECTION,
        blocks=(para("p0", "plain body paragraph"),),
    )


def settings_xml_bytes(result_bytes: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(result_bytes)) as zf:
        return zf.read("word/settings.xml").decode("utf-8")


def test_live_toc_docx_export_writes_update_fields_true_in_settings_xml() -> None:
    xml = settings_xml_bytes(run_export(toc_doc(), "docx").bytes)
    assert '<w:updateFields w:val="true"/>' in xml


def test_plain_docx_export_does_not_write_update_fields() -> None:
    xml = settings_xml_bytes(run_export(plain_doc(), "docx").bytes)
    assert "<w:updateFields" not in xml


def test_live_toc_docx_to_path_export_writes_update_fields(tmp_path) -> None:
    target = tmp_path / "toc.docx"
    run_export_to_path(toc_doc(), "docx", target)
    xml = zipfile.ZipFile(target).read("word/settings.xml").decode("utf-8")
    assert '<w:updateFields w:val="true"/>' in xml
