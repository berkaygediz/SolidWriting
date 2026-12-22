# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Tests for inline fields.

No Qt, no I/O beyond in-memory zip write + re-import."""

from __future__ import annotations

from dataclasses import replace

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.write_docx import write_docx
from solidwriting.model.document import (
    CharStyle,
    Document,
    FieldDef,
    FieldSpecDate,
    FieldSpecPage,
    PageMargins,
    Paragraph,
    ParaStyle,
    Run,
    SectionProps,
)

CHAR = CharStyle(
    font_family="Georgia, serif",
    font_size_px=16,
    bold=False,
    italic=False,
    underline=False,
    strikethrough=False,
    color="#000",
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

PAGE_DEF = FieldDef(
    kind="builtin",
    id="f1",
    instruction=" PAGE \\* MERGEFORMAT ",
    name="PAGE",
    spec=FieldSpecPage(),
)
DATE_DEF = FieldDef(
    kind="builtin",
    id="f2",
    instruction=' DATE \\@ "M/d/yyyy" ',
    name="DATE",
    spec=FieldSpecDate(format="M/d/yyyy"),
)

DOC = Document(
    section=SECTION,
    fields={"f1": PAGE_DEF, "f2": DATE_DEF},
    blocks=(
        Paragraph(
            id="p1",
            revision=0,
            style=replace(PARA),
            runs=(
                Run(text="Page ", style=replace(CHAR)),
                Run(text="{page}", style=replace(CHAR, field_id="f1")),
                Run(text=" \u00b7 ", style=replace(CHAR)),
                Run(text="1/1/2026", style=replace(CHAR, field_id="f2")),
            ),
        ),
    ),
)


# ---------------------------------------------------------------------------


def test_reconstructs_page_token_and_date_materialized_field_objects_after_export_import() -> None:
    r"""
    "reconstructs PAGE (token) and DATE (materialized) field objects after export→import"
    """
    bytes_ = write_docx(DOC).bytes
    back = run_import(bytes_).doc

    defs = list((back.fields or {}).values())
    page = next((d for d in defs if d.name == "PAGE"), None)
    date = next((d for d in defs if d.name == "DATE"), None)
    assert page is not None and page.kind == "builtin"
    assert page.spec == FieldSpecPage()
    assert date is not None
    assert date.spec == FieldSpecDate(format="M/d/yyyy")

    p = back.blocks[0]
    assert isinstance(p, Paragraph)
    page_run = next((r for r in p.runs if r.text == "{page}"), None)
    date_run = next((r for r in p.runs if r.text == "1/1/2026"), None)
    assert page_run is not None and page_run.style.field_id == page.id  # PAGE result re-tagged
    # DATE cached result re-tagged:
    assert date_run is not None and date_run.style.field_id == date.id
