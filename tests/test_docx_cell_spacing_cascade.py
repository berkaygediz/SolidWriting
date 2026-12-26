# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Table paragraph spacing respects document, table and paragraph styles."""

import pytest
from docx_fixture import styled_docx, styles_part_xml

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Paragraph, TableBlock


@pytest.mark.parametrize(
    ("table_after", "paragraph_after", "direct_after", "expected"),
    [(None, None, None, 8), (0, None, None, 0), (5, None, None, 5),
     (0, 4, None, 4), (0, 4, 3, 3)],
)
def test_docx_cell_spacing_uses_table_style_cascade(
    table_after: int | None, paragraph_after: int | None, direct_after: int | None, expected: int
) -> None:
    def spacing(value: int | None) -> str:
        return "" if value is None else f'<w:pPr><w:spacing w:after="{value * 20}"/></w:pPr>'

    table_spacing = spacing(table_after)
    para_spacing = spacing(paragraph_after)
    direct = spacing(direct_after)
    styles = styles_part_xml(
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        f"{para_spacing}</w:style>"
        '<w:style w:type="table" w:styleId="Base">'
        f"{table_spacing}</w:style>"
        '<w:style w:type="table" w:styleId="Child"><w:basedOn w:val="Base"/></w:style>',
        '<w:docDefaults><w:pPrDefault><w:pPr><w:spacing w:after="160"/>'
        "</w:pPr></w:pPrDefault></w:docDefaults>",
    )
    body = (
        '<w:tbl><w:tblPr><w:tblStyle w:val="Child"/></w:tblPr>'
        f"<w:tr><w:tc><w:p>{direct}<w:r><w:t>text</w:t></w:r></w:p>"
        "</w:tc></w:tr></w:tbl>"
    )
    table = run_import(styled_docx(body, styles)).doc.blocks[0]
    assert isinstance(table, TableBlock)
    paragraph = table.rows[0].cells[0].blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.style.space_after_px == pytest.approx(expected * 4 / 3, abs=0.01)


@pytest.mark.parametrize(
    ("table_line", "paragraph_line", "direct_line", "expected_height", "expected_rule"),
    [
        # No table style line: the 1.15 document default still reaches the cell.
        (None, None, None, 1.15, None),
        # A table style's single spacing is what OOXML applies inside its cells,
        # even though the document default is the 1.15 multiple.
        ((240, "auto"), None, None, 1.0, None),
        # Paragraph style and direct formatting both outrank the table style.
        ((240, "auto"), (276, "auto"), None, 1.15, None),
        ((240, "auto"), None, (276, "auto"), 1.15, None),
        # A fixed rule wins and turns into pixels (360 twips = 24 px).
        ((240, "auto"), None, (360, "exact"), None, "exact"),
    ],
)
def test_docx_cell_line_spacing_uses_table_style_cascade(
    table_line: tuple[int, str] | None,
    paragraph_line: tuple[int, str] | None,
    direct_line: tuple[int, str] | None,
    expected_height: float | None,
    expected_rule: str | None,
) -> None:
    def spacing(value: tuple[int, str] | None) -> str:
        if value is None:
            return ""
        line, rule = value
        return f'<w:pPr><w:spacing w:line="{line}" w:lineRule="{rule}"/></w:pPr>'

    styles = styles_part_xml(
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        f"{spacing(paragraph_line)}</w:style>"
        '<w:style w:type="table" w:styleId="Base">'
        f"{spacing(table_line)}</w:style>"
        '<w:style w:type="table" w:styleId="Child"><w:basedOn w:val="Base"/></w:style>',
        '<w:docDefaults><w:pPrDefault><w:pPr>'
        '<w:spacing w:line="276" w:lineRule="auto"/>'
        "</w:pPr></w:pPrDefault></w:docDefaults>",
    )
    body = (
        '<w:tbl><w:tblPr><w:tblStyle w:val="Child"/></w:tblPr>'
        f"<w:tr><w:tc><w:p>{spacing(direct_line)}<w:r><w:t>text</w:t></w:r></w:p>"
        "</w:tc></w:tr></w:tbl>"
    )
    table = run_import(styled_docx(body, styles)).doc.blocks[0]
    assert isinstance(table, TableBlock)
    paragraph = table.rows[0].cells[0].blocks[0]
    assert isinstance(paragraph, Paragraph)
    style = paragraph.style
    if expected_height is None:
        # An exact rule carries its own pixel height instead of a multiplier.
        assert style.line_rule == "exact"
        assert style.line_height_px == pytest.approx(24.0, abs=0.01)
    else:
        assert style.line_height == pytest.approx(expected_height, abs=0.001)
        assert style.line_rule == expected_rule
        assert style.line_height_px is None


def test_docx_whole_table_style_paragraph_indent_overrides_normal_indent() -> None:
    styles = styles_part_xml(
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal">'
        '<w:pPr><w:ind w:firstLine="567"/></w:pPr></w:style>'
        '<w:style w:type="table" w:styleId="Grid">'
        '<w:tblStylePr w:type="wholeTable"><w:pPr>'
        '<w:ind w:firstLine="0"/></w:pPr></w:tblStylePr></w:style>'
    )
    body = (
        '<w:tbl><w:tblPr><w:tblStyle w:val="Grid"/></w:tblPr>'
        '<w:tr><w:tc><w:p><w:r><w:t>table text</w:t></w:r></w:p>'
        '</w:tc></w:tr></w:tbl>'
    )
    table = run_import(styled_docx(body, styles)).doc.blocks[0]
    assert isinstance(table, TableBlock)
    paragraph = table.rows[0].cells[0].blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert paragraph.style.indent_first_line_px == pytest.approx(0.0)
