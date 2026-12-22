# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Regressions for the native OpenDocument export subset."""

from __future__ import annotations

import hashlib
from dataclasses import replace
from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

import pytest
from docx_fixture import PNG_1PX
from e2e_helpers import CHAR, PARA, SECTION, doc_of
from unified_libs.math.math_ast import MathEquation, MathIdent, MathRow

from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.odt.export_odt import (
    _DRAW,
    _FO,
    _MANIFEST,
    _OFFICE,
    _STYLE,
    _SVG,
    _TABLE,
    _TEXT,
    _q,
)
from solidwriting.model.document import (
    SOFT_LINE_BREAK,
    CellBorder,
    CellBorders,
    CellMargin,
    Document,
    ImageAnchor,
    ImageBlock,
    InlineImage,
    PageMargins,
    ParaBorders,
    Paragraph,
    ParaListRef,
    RowHeight,
    RowProps,
    Run,
    ShapeBlock,
    ShapeFillNone,
    ShapeFillSolid,
    ShapeGeometry,
    ShapeStrokeNone,
    ShapeStrokeSolid,
    ShapeTextBody,
    TableBlock,
    TableCell,
    TablePreferredWidth,
    TableRow,
)
from solidwriting.model.lists import bullet_list_definition, number_list_definition
from solidwriting.model.text import text_of_runs


def _sample_document() -> Document:
    heading = Paragraph(
        id="heading",
        revision=0,
        runs=(
            Run(
                "Café  heading",
                replace(CHAR, bold=True, font_size_px=24.0),
            ),
        ),
        style=replace(PARA, align="center", outline_level=1, space_after_px=8),
    )
    table = TableBlock(
        id="table",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(
                        id="cell",
                        blocks=(
                            Paragraph(
                                id="cell-p",
                                revision=0,
                                runs=(Run("Table text", CHAR),),
                                style=PARA,
                            ),
                        ),
                    ),
                )
            ),
        ),
    )
    header = Paragraph(
        id="header",
        revision=0,
        runs=(Run("Header", CHAR),),
        style=PARA,
    )
    footer = Paragraph(
        id="footer",
        revision=0,
        runs=(Run("Footer", CHAR),),
        style=PARA,
    )
    section = replace(
        SECTION,
        page_width_px=816,
        page_height_px=1056,
        margin_px=PageMargins(top=72, right=80, bottom=88, left=96),
        header_distance_px=34,
        footer_distance_px=42,
        header=(header,),
        footer=(footer,),
    )
    base = doc_of("body")
    return replace(base, section=section, blocks=(heading, base.blocks[0], table))


def test_odt_export_writes_a_valid_roundtrippable_package() -> None:
    """The generated ODT package exposes its subset through the public importer."""
    result = run_export(_sample_document(), "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        infos = archive.infolist()
        assert [info.filename for info in infos] == [
            "mimetype",
            "content.xml",
            "styles.xml",
            "META-INF/manifest.xml",
        ]
        assert infos[0].compress_type == ZIP_STORED
        assert archive.read("mimetype") == b"application/vnd.oasis.opendocument.text"
        content_root = ET.fromstring(archive.read("content.xml"))
        styles_root = ET.fromstring(archive.read("styles.xml"))
        manifest_root = ET.fromstring(archive.read("META-INF/manifest.xml"))
        assert content_root.tag == _q(_OFFICE, "document-content")
        assert styles_root.tag == _q(_OFFICE, "document-styles")
        assert manifest_root.tag == _q(_MANIFEST, "manifest")
        layout = styles_root.find(f".//{_q(_STYLE, 'page-layout')}")
        assert layout is not None
        layout_props = layout.find(f"{_q(_STYLE, 'page-layout-properties')}")
        assert layout_props is not None
        assert layout_props.get(_q(_FO, "margin-top")) == "0.89958333cm"
        assert layout_props.get(_q(_FO, "margin-bottom")) == "1.11125000cm"
        header_properties = layout.find(
            f"{_q(_STYLE, 'header-style')}/{_q(_STYLE, 'header-footer-properties')}"
        )
        assert header_properties is not None
        assert header_properties.get(_q(_FO, "min-height")) == "1.00541667cm"
        assert header_properties.get(_q(_FO, "margin-bottom")) == "25.50000000pt"
        assert header_properties.get(_q(_STYLE, "dynamic-spacing")) == "true"
        footer_properties = layout.find(
            f"{_q(_STYLE, 'footer-style')}/{_q(_STYLE, 'header-footer-properties')}"
        )
        assert footer_properties is not None
        assert footer_properties.get(_q(_FO, "min-height")) == "1.21708333cm"
        assert footer_properties.get(_q(_FO, "margin-top")) == "31.50000000pt"
        assert footer_properties.get(_q(_STYLE, "dynamic-spacing")) == "true"
        master = styles_root.find(f".//{_q(_STYLE, 'master-page')}")
        assert master is not None
        assert master.find(
            f"{_q(_STYLE, 'header-style')}/{_q(_STYLE, 'header-footer-properties')}"
        ) is None
        assert master.find(
            f"{_q(_STYLE, 'footer-style')}/{_q(_STYLE, 'header-footer-properties')}"
        ) is None

    imported = run_import(result.bytes).doc
    heading = imported.blocks[0]
    assert isinstance(heading, Paragraph)
    assert text_of_runs(heading.runs) == "Café  heading"
    assert heading.runs[0].style.bold
    assert heading.runs[0].style.font_size_px == 24.0
    assert heading.style.outline_level == 1
    assert heading.style.align == "center"
    assert imported.section.page_width_px == pytest.approx(816)
    assert imported.section.page_height_px == 1056
    assert imported.section.margin_px.top == pytest.approx(72)
    assert imported.section.margin_px.right == pytest.approx(80)
    assert imported.section.margin_px.bottom == pytest.approx(88)
    assert imported.section.margin_px.left == pytest.approx(96)
    assert imported.section.header_distance_px == 34
    assert imported.section.footer_distance_px == 42
    assert imported.section.header is not None
    assert text_of_runs(imported.section.header[0].runs) == "Header"
    assert imported.section.footer is not None
    assert text_of_runs(imported.section.footer[0].runs) == "Footer"
    table = imported.blocks[2]
    assert isinstance(table, TableBlock)
    assert text_of_runs(table.rows[0].cells[0].blocks[0].runs) == "Table text"


def test_odt_export_preserves_empty_paragraph_character_style() -> None:
    empty_style = replace(
        CHAR,
        font_family="Calibri",
        font_size_px=8.0,
        bold=True,
    )
    paragraph = Paragraph(
        id="empty-styled-paragraph",
        revision=0,
        runs=(Run("", empty_style),),
        style=PARA,
    )
    result = run_export(replace(doc_of(""), blocks=(paragraph,)), "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    paragraph_node = content.find(
        f"./{_q(_OFFICE, 'body')}/{_q(_OFFICE, 'text')}/{_q(_TEXT, 'p')}"
    )
    assert paragraph_node is not None
    paragraph_style_name = paragraph_node.get(_q(_TEXT, "style-name"))
    assert paragraph_style_name is not None
    paragraph_style = next(
        style
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "name")) == paragraph_style_name
    )
    text_properties = paragraph_style.find(_q(_STYLE, "text-properties"))
    assert text_properties is not None
    assert text_properties.get(_q(_STYLE, "font-name")) == "Calibri"
    assert text_properties.get(_q(_FO, "font-size")) == "6.00000000pt"
    assert text_properties.get(_q(_FO, "font-weight")) == "bold"

    imported = run_import(result.bytes).doc.blocks[0]
    assert isinstance(imported, Paragraph)
    assert imported.runs[0].style.font_family == "Calibri"
    assert imported.runs[0].style.font_size_px == pytest.approx(8.0)
    assert imported.runs[0].style.bold


def test_odt_export_maps_soft_line_break_to_odf_line_break() -> None:
    document = doc_of("")
    paragraph = document.blocks[0]
    assert isinstance(paragraph, Paragraph)
    document = replace(
        document,
        blocks=(
            replace(
                paragraph,
                runs=(Run(f"before{SOFT_LINE_BREAK}after", CHAR),),
            ),
        ),
    )

    result = run_export(document, "odt")
    imported = run_import(result.bytes).doc.blocks[0]
    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))

    assert isinstance(imported, Paragraph)
    assert text_of_runs(imported.runs) == f"before{SOFT_LINE_BREAK}after"
    assert len(content.findall(f".//{_q(_TEXT, 'line-break')}")) == 1


def test_odt_export_roundtrips_paragraph_break_controls() -> None:
    paragraphs = (
        Paragraph(
            id="page-break",
            revision=0,
            runs=(Run("Page break", CHAR),),
            style=replace(PARA, page_break_before=True),
        ),
        Paragraph(
            id="column-break",
            revision=0,
            runs=(Run("Column break", CHAR),),
            style=replace(PARA, column_break_before=True),
        ),
        Paragraph(
            id="keep-together",
            revision=0,
            runs=(Run("Keep together", CHAR),),
            style=replace(PARA, keep_lines_together=True),
        ),
        Paragraph(
            id="allow-split",
            revision=0,
            runs=(Run("Allow split", CHAR),),
            style=replace(PARA, keep_lines_together=False),
        ),
        Paragraph(
            id="conflicting-break",
            revision=0,
            runs=(Run("Conflict", CHAR),),
            style=replace(
                PARA,
                page_break_before=True,
                column_break_before=True,
            ),
        ),
    )
    document = replace(doc_of(""), blocks=paragraphs)

    result = run_export(document, "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    paragraphs_xml = content.findall(f".//{_q(_TEXT, 'p')}")
    style_definitions = {
        node.get(_q(_STYLE, "name")): node
        for node in content.findall(f".//{_q(_STYLE, 'style')}")
    }
    properties = [
        style_definitions[paragraph.get(_q(_TEXT, "style-name"))].find(
            _q(_STYLE, "paragraph-properties")
        )
        for paragraph in paragraphs_xml
    ]
    assert [props.get(_q(_FO, "break-before")) for props in properties] == [
        "page",
        "column",
        None,
        None,
        "page",
    ]
    assert [props.get(_q(_FO, "keep-together")) for props in properties] == [
        None,
        None,
        "always",
        "auto",
        None,
    ]
    assert any(
        warning.code == "odt-paragraph-break-conflict" for warning in result.warnings
    )
    assert not any(
        warning.code == "odt-paragraph-format-flattened"
        for warning in result.warnings
    )

    imported = run_import(result.bytes).doc
    imported_paragraphs = [
        block for block in imported.blocks if isinstance(block, Paragraph)
    ]
    assert [paragraph.style.page_break_before for paragraph in imported_paragraphs] == [
        True,
        None,
        None,
        None,
        True,
    ]
    assert [
        paragraph.style.column_break_before for paragraph in imported_paragraphs
    ] == [None, True, None, None, None]
    assert [
        paragraph.style.keep_lines_together for paragraph in imported_paragraphs
    ] == [None, None, True, False, None]


def test_odt_export_roundtrips_footnote_and_endnote_bodies() -> None:
    base = doc_of("Body")
    footnote = Paragraph(
        id="footnote-body",
        revision=0,
        runs=(Run("Footnote body", CHAR),),
        style=PARA,
    )
    endnote = Paragraph(
        id="endnote-body",
        revision=0,
        runs=(Run("Endnote body", CHAR),),
        style=PARA,
    )
    body = Paragraph(
        id="body-with-notes",
        revision=0,
        runs=(
            Run("Text ", CHAR),
            Run("1", replace(CHAR, footnote_ref="fn_foot", vertical_align="super")),
            Run(" and ", CHAR),
            Run("2", replace(CHAR, endnote_ref="en_end", vertical_align="super")),
        ),
        style=PARA,
    )
    doc = replace(
        base,
        blocks=(body,),
        footnotes={"fn_foot": (footnote,)},
        endnotes={"en_end": (endnote,)},
    )

    result = run_export(doc, "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    notes = content.findall(f".//{_q(_TEXT, 'note')}")
    assert len(notes) == 2
    assert [note.get(_q(_TEXT, "note-class")) for note in notes] == [
        "footnote",
        "endnote",
    ]
    assert [
        "".join(note.find(_q(_TEXT, "note-citation")).itertext())  # type: ignore[union-attr]
        for note in notes
    ] == ["1", "2"]
    assert all(
        note.find(f"{_q(_TEXT, 'note-body')}/{_q(_TEXT, 'p')}") is not None
        for note in notes
    )

    imported = run_import(result.bytes)
    imported_body = imported.doc.blocks[0]
    assert isinstance(imported_body, Paragraph)
    footnote_ref = next(
        run.style.footnote_ref
        for run in imported_body.runs
        if run.style.footnote_ref
    )
    endnote_ref = next(
        run.style.endnote_ref
        for run in imported_body.runs
        if run.style.endnote_ref
    )
    assert imported.doc.footnotes is not None
    assert imported.doc.endnotes is not None
    assert text_of_runs(imported.doc.footnotes[footnote_ref][0].runs) == "Footnote body"
    assert text_of_runs(imported.doc.endnotes[endnote_ref][0].runs) == "Endnote body"
    assert not any(
        warning.code in {"odt-notes-skipped", "odt-character-format-flattened"}
        for warning in result.warnings
    )


def test_odt_export_roundtrips_merged_table_cells() -> None:
    table = TableBlock(
        id="merged-table",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(
                        id="horizontal",
                        blocks=(
                            Paragraph(
                                id="horizontal-p",
                                revision=0,
                                runs=(Run("Horizontal", CHAR),),
                                style=PARA,
                            ),
                        ),
                        col_span=2,
                    ),
                    TableCell(
                        id="vertical",
                        blocks=(
                            Paragraph(
                                id="vertical-p",
                                revision=0,
                                runs=(Run("Vertical", CHAR),),
                                style=PARA,
                            ),
                        ),
                        row_span=2,
                    ),
                )
            ),
            TableRow(
                cells=tuple(
                    TableCell(
                        id=f"row-two-{name}",
                        blocks=(
                            Paragraph(
                                id=f"row-two-{name}-p",
                                revision=0,
                                runs=(Run(name, CHAR),),
                                style=PARA,
                            ),
                        ),
                    )
                    for name in ("Left", "Middle", "Right")
                )
            ),
        ),
    )

    result = run_export(replace(doc_of(""), blocks=(table,)), "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    table_node = content.find(f".//{_q(_TABLE, 'table')}")
    assert table_node is not None
    rows = table_node.findall(_q(_TABLE, "table-row"))
    first_row = list(rows[0])
    second_row = list(rows[1])
    assert [node.tag for node in first_row] == [
        _q(_TABLE, "table-cell"),
        _q(_TABLE, "covered-table-cell"),
        _q(_TABLE, "table-cell"),
    ]
    assert first_row[0].get(_q(_TABLE, "number-columns-spanned")) == "2"
    assert first_row[2].get(_q(_TABLE, "number-rows-spanned")) == "2"
    assert [node.tag for node in second_row] == [
        _q(_TABLE, "table-cell"),
        _q(_TABLE, "table-cell"),
        _q(_TABLE, "covered-table-cell"),
        _q(_TABLE, "table-cell"),
    ]
    assert not any(
        warning.code == "odt-table-merge-flattened" for warning in result.warnings
    )

    imported = run_import(result.bytes).doc
    imported_table = imported.blocks[0]
    assert isinstance(imported_table, TableBlock)
    assert [len(row.cells) for row in imported_table.rows] == [2, 3]
    assert imported_table.rows[0].cells[0].col_span == 2
    assert imported_table.rows[0].cells[1].row_span == 2


def test_odt_export_roundtrips_repeated_table_header_rows() -> None:
    def cell(cell_id: str, text: str) -> TableCell:
        return TableCell(
            id=cell_id,
            blocks=(
                Paragraph(
                    id=f"{cell_id}-p",
                    revision=0,
                    runs=(Run(text, CHAR),),
                    style=PARA,
                ),
            ),
        )

    table = TableBlock(
        id="repeated-header-table",
        revision=0,
        rows=(
            TableRow(
                cells=(cell("header-a", "Header A"), cell("header-b", "Header B")),
                props=RowProps(repeat_header=True),
            ),
            TableRow(
                cells=(cell("body-a", "Body A"), cell("body-b", "Body B")),
            ),
            TableRow(
                cells=(cell("body-c", "Body C"), cell("body-d", "Body D")),
            ),
        ),
    )

    result = run_export(replace(doc_of(""), blocks=(table,)), "odt")

    assert result.warnings == ()
    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    table_node = content.find(f".//{_q(_TABLE, 'table')}")
    assert table_node is not None
    header_group = table_node.find(_q(_TABLE, "table-header-rows"))
    assert header_group is not None
    header_rows = header_group.findall(_q(_TABLE, "table-row"))
    body_rows = table_node.findall(_q(_TABLE, "table-row"))
    assert len(header_rows) == 1
    assert len(body_rows) == 2
    table_children = list(table_node)
    header_index = table_children.index(header_group)
    first_body_index = next(
        index
        for index, child in enumerate(table_children)
        if child.tag == _q(_TABLE, "table-row")
    )
    assert header_index < first_body_index

    imported = run_import(result.bytes)
    imported_table = imported.doc.blocks[0]
    assert isinstance(imported_table, TableBlock)
    assert [
        row.props.repeat_header if row.props is not None else None
        for row in imported_table.rows
    ] == [True, None, None]
    assert imported.warnings == ()


def test_odt_export_declares_table_grid_columns() -> None:
    def cell(cell_id: str, text: str, col_span: int = 1) -> TableCell:
        return TableCell(
            id=cell_id,
            blocks=(
                Paragraph(
                    id=f"{cell_id}-p",
                    revision=0,
                    runs=(Run(text, CHAR),),
                    style=PARA,
                ),
            ),
            col_span=col_span,
        )

    plain_table = TableBlock(
        id="plain-table",
        revision=0,
        rows=(
            TableRow(
                cells=tuple(cell(f"plain-{name}", name) for name in ("A", "B", "C"))
            ),
        ),
    )
    merged_table = TableBlock(
        id="merged-table-grid",
        revision=0,
        rows=(TableRow(cells=(cell("merged-a", "A", 2), cell("merged-c", "C"))),),
    )

    result = run_export(
        replace(doc_of(""), blocks=(plain_table, merged_table)),
        "odt",
    )

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    tables = content.findall(f".//{_q(_TABLE, 'table')}")
    assert len(tables) == 2
    for table in tables:
        columns = table.findall(_q(_TABLE, "table-column"))
        assert len(columns) == 1
        assert columns[0].get(_q(_TABLE, "number-columns-repeated")) == "3"
        style_name = columns[0].get(_q(_TABLE, "style-name"))
        assert style_name is not None
        column_style = next(
            style
            for style in content.findall(f".//{_q(_STYLE, 'style')}")
            if style.get(_q(_STYLE, "name")) == style_name
        )
        assert column_style.get(_q(_STYLE, "family")) == "table-column"
        column_properties = column_style.find(
            _q(_STYLE, "table-column-properties")
        )
        assert column_properties is not None
        assert column_properties.get(_q(_STYLE, "rel-column-width")) == "1*"
        assert table[0].tag == _q(_TABLE, "table-column")


def test_odt_export_preserves_table_column_fractions() -> None:
    table = TableBlock(
        id="fractional-table",
        revision=0,
        rows=(
            TableRow(
                cells=tuple(
                    TableCell(
                        id=f"fraction-{name}",
                        blocks=(
                            Paragraph(
                                id=f"fraction-{name}-p",
                                revision=0,
                                runs=(Run(name, CHAR),),
                                style=PARA,
                            ),
                        ),
                    )
                    for name in ("A", "B", "C")
                )
            ),
        ),
        col_fractions=(0.4, 0.2, 0.4),
    )
    result = run_export(replace(doc_of(""), blocks=(table,)), "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    table_node = content.find(f".//{_q(_TABLE, 'table')}")
    assert table_node is not None
    columns = table_node.findall(_q(_TABLE, "table-column"))
    assert len(columns) == 3
    styles_by_name = {
        style.get(_q(_STYLE, "name")): style
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "family")) == "table-column"
    }
    relative_widths: list[str] = []
    for column in columns:
        style_name = column.get(_q(_TABLE, "style-name"))
        assert style_name is not None
        column_style = styles_by_name[style_name]
        properties = column_style.find(_q(_STYLE, "table-column-properties"))
        assert properties is not None
        relative_width = properties.get(_q(_STYLE, "rel-column-width"))
        assert relative_width is not None
        relative_widths.append(relative_width)
    assert relative_widths == ["2*", "1*", "2*"]


def test_odt_export_uses_absolute_columns_for_fixed_table_width() -> None:
    table = TableBlock(
        id="absolute-columns",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(id="absolute-a", blocks=()),
                    TableCell(id="absolute-b", blocks=()),
                )
            ),
        ),
        col_fractions=(0.25, 0.75),
        preferred_width=TablePreferredWidth("px", 900),
    )
    result = run_export(replace(doc_of(""), blocks=(table,)), "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    table_node = content.find(f".//{_q(_TABLE, 'table')}")
    assert table_node is not None
    columns = table_node.findall(_q(_TABLE, "table-column"))
    column_styles = {
        style.get(_q(_STYLE, "name")): style
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "family")) == "table-column"
    }
    widths = []
    for column in columns:
        style_name = column.get(_q(_TABLE, "style-name"))
        assert style_name is not None
        properties = column_styles[style_name].find(
            _q(_STYLE, "table-column-properties")
        )
        assert properties is not None
        widths.append(properties.get(_q(_STYLE, "column-width")))
        assert properties.get(_q(_STYLE, "rel-column-width")) is None
    assert widths == ["168.75000000pt", "506.25000000pt"]

    imported = run_import(result.bytes).doc.blocks[0]
    assert isinstance(imported, TableBlock)
    assert imported.col_fractions == pytest.approx((0.25, 0.75))


def test_odt_export_declares_font_faces_for_used_character_styles() -> None:
    paragraph = Paragraph(
        id="font-face-paragraph",
        revision=0,
        runs=(Run("font face", replace(CHAR, font_family="Calibri")),),
        style=PARA,
    )
    result = run_export(replace(doc_of(""), blocks=(paragraph,)), "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
        styles = ET.fromstring(archive.read("styles.xml"))

    for root in (content, styles):
        declarations = root.find(_q(_OFFICE, "font-face-decls"))
        assert declarations is not None
        faces = {
            face.get(_q(_STYLE, "name")): face.get(_q(_SVG, "font-family"))
            for face in declarations.findall(_q(_STYLE, "font-face"))
        }
        assert faces["Calibri"] == "Calibri"


def test_odt_export_frame_invalid_insets_preserves_shape() -> None:
    anchor = Paragraph(id="invalid-anchor", revision=0, runs=(Run("", CHAR),), style=PARA)
    body = Paragraph(id="invalid-body", revision=0, runs=(Run("Label", CHAR),), style=PARA)
    frame = ShapeBlock(
        id="invalid-frame", revision=0, geometry=ShapeGeometry("rect"),
        width_px=192, height_px=48, align="left",
        fill=ShapeFillNone(), stroke=ShapeStrokeNone(),
        text=ShapeTextBody((body,), insets_px=(-1, 0, float("inf"), 8)),
        anchor=ImageAnchor(
            behind=False, offset_x_px=0, offset_y_px=0,
            rel_from_h="character", rel_from_v="paragraph",
        ),
    )
    result = run_export(replace(doc_of(""), blocks=(anchor, frame)), "odt")
    assert "odt-text-frame-insets-flattened" in {
        warning.code for warning in result.warnings
    }
    assert "odt-object-skipped" not in {warning.code for warning in result.warnings}
    shapes = [block for block in run_import(result.bytes).doc.blocks
              if isinstance(block, ShapeBlock)]
    assert len(shapes) == 1
    assert shapes[0].text is not None
    assert shapes[0].text.insets_px == (None, 0, None, 8)
    assert shapes[0].text.blocks[0].runs[0].text == "Label"


def test_odt_export_frame_insets_style_cache() -> None:
    anchor = Paragraph(id="insets-anchor", revision=0, runs=(Run("", CHAR),), style=PARA)
    body = Paragraph(id="insets-body", revision=0, runs=(Run("Label", CHAR),), style=PARA)
    frame = ShapeBlock(
        id="insets-frame", revision=0, geometry=ShapeGeometry("rect"),
        width_px=192, height_px=48, align="left",
        fill=ShapeFillNone(), stroke=ShapeStrokeNone(),
        text=ShapeTextBody((body,), insets_px=(0, 4, None, 8)),
        anchor=ImageAnchor(
            behind=False, offset_x_px=0, offset_y_px=0,
            rel_from_h="character", rel_from_v="paragraph",
        ),
    )
    assert frame.text is not None
    other = replace(frame, id="other-insets", text=replace(
        frame.text, insets_px=(4, 0, None, 8),
    ))
    repeated = replace(frame, id="repeated-insets")
    result = run_export(
        replace(doc_of(""), blocks=(anchor, frame, other, repeated)), "odt",
    )
    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    frames = content.findall(f".//{_q(_DRAW, 'frame')}")
    names = [node.get(_q(_DRAW, "style-name")) for node in frames]
    assert len(names) == 3 and names[0] != names[1] and names[0] == names[2]
    style = next(
        node for node in content.findall(f".//{_q(_STYLE, 'style')}")
        if node.get(_q(_STYLE, "name")) == names[0]
    )
    props = style.find(_q(_STYLE, "graphic-properties"))
    assert props is not None
    assert props.get(_q(_FO, "padding-left")) == "0.00000000pt"
    assert props.get(_q(_FO, "padding-top")) == "3.00000000pt"
    assert props.get(_q(_FO, "padding-right")) is None
    assert props.get(_q(_FO, "padding-bottom")) == "6.00000000pt"
    imported = [block for block in run_import(result.bytes).doc.blocks
                if isinstance(block, ShapeBlock)]
    assert [shape.text.insets_px for shape in imported if shape.text is not None] == [
        (0, 4, None, 8), (4, 0, None, 8), (0, 4, None, 8),
    ]


def test_odt_export_roundtrips_anchored_text_frame() -> None:
    anchor_paragraph = Paragraph(
        id="frame-anchor",
        revision=0,
        runs=(Run("", CHAR),),
        style=PARA,
    )
    frame = ShapeBlock(
        id="text-frame",
        revision=0,
        geometry=ShapeGeometry("rect"),
        width_px=192,
        height_px=48,
        align="left",
        fill=ShapeFillNone(),
        stroke=ShapeStrokeNone(),
        text=ShapeTextBody(
            blocks=(
                Paragraph(
                    id="frame-body",
                    revision=0,
                    runs=(Run("Frame label", CHAR),),
                    style=PARA,
                ),
            )
        ),
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=24,
            offset_y_px=48,
            rel_from_h="character",
            rel_from_v="paragraph",
            z=4,
        ),
    )
    result = run_export(
        replace(doc_of(""), blocks=(anchor_paragraph, frame)),
        "odt",
    )

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    paragraph = content.find(
        f"./{_q(_OFFICE, 'body')}/{_q(_OFFICE, 'text')}/{_q(_TEXT, 'p')}"
    )
    assert paragraph is not None
    frame_node = paragraph.find(_q(_DRAW, "frame"))
    assert frame_node is not None
    assert frame_node.get(_q(_TEXT, "anchor-type")) == "char"
    assert frame_node.get(_q(_SVG, "x")) == "18.00000000pt"
    assert frame_node.get(_q(_SVG, "y")) == "36.00000000pt"
    assert frame_node.get(_q(_SVG, "width")) == "144.00000000pt"
    assert frame_node.get(_q(_SVG, "height")) == "36.00000000pt"
    text_box = frame_node.find(_q(_DRAW, "text-box"))
    assert text_box is not None
    text_paragraphs = text_box.findall(_q(_TEXT, "p"))
    assert len(text_paragraphs) == 1
    assert text_paragraphs[0].find(f".//{_q(_TEXT, 's')}") is not None

    imported_shapes = [
        block
        for block in run_import(result.bytes).doc.blocks
        if isinstance(block, ShapeBlock)
    ]
    assert len(imported_shapes) == 1
    imported = imported_shapes[0]
    assert imported.text is not None
    assert imported.text.blocks[0].runs[0].text == "Frame label"
    assert imported.anchor == frame.anchor
    assert result.warnings == ()


def test_odt_export_roundtrips_text_frame_fill_and_border() -> None:
    anchor_paragraph = Paragraph(
        id="decorated-frame-anchor",
        revision=0,
        runs=(Run("", CHAR),),
        style=PARA,
    )
    frame = ShapeBlock(
        id="decorated-text-frame",
        revision=0,
        geometry=ShapeGeometry("rect"),
        width_px=192,
        height_px=48,
        align="left",
        fill=ShapeFillSolid("#ffffff"),
        stroke=ShapeStrokeSolid("#000000", 0.7344),
        text=ShapeTextBody(
            blocks=(
                Paragraph(
                    id="decorated-frame-body",
                    revision=0,
                    runs=(Run("Decorated label", CHAR),),
                    style=PARA,
                ),
            )
        ),
        anchor=ImageAnchor(
            behind=True,
            offset_x_px=24,
            offset_y_px=48,
            rel_from_h="character",
            rel_from_v="paragraph",
            z=4,
        ),
    )
    result = run_export(
        replace(doc_of(""), blocks=(anchor_paragraph, frame)),
        "odt",
    )

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
        styles = ET.fromstring(archive.read("styles.xml"))
    frame_node = content.find(f".//{_q(_DRAW, 'frame')}")
    assert frame_node is not None
    style_name = frame_node.get(_q(_DRAW, "style-name"))
    assert style_name is not None
    style = next(
        node
        for node in content.findall(f".//{_q(_STYLE, 'style')}")
        if node.get(_q(_STYLE, "name")) == style_name
    )
    graphic = style.find(_q(_STYLE, "graphic-properties"))
    assert graphic is not None
    assert style.get(_q(_STYLE, "parent-style-name")) == (
        "SolidWritingTextFrameBase"
    )
    assert graphic.get(_q(_DRAW, "fill")) == "solid"
    assert graphic.get(_q(_DRAW, "fill-color")) == "#ffffff"
    assert graphic.get(_q(_DRAW, "opacity")) == "100%"
    assert graphic.get(_q(_FO, "background-color")) == "#ffffff"
    assert graphic.get(_q(_STYLE, "background-transparency")) == "0%"
    assert graphic.get(_q(_FO, "border")) == "0.73440000pt solid #000000"
    frame_base = next(
        node
        for node in styles.findall(f".//{_q(_STYLE, 'style')}")
        if node.get(_q(_STYLE, "name")) == "SolidWritingTextFrameBase"
    )
    assert frame_base.get(_q(_STYLE, "family")) == "graphic"

    imported_shapes = [
        block
        for block in run_import(result.bytes).doc.blocks
        if isinstance(block, ShapeBlock)
    ]
    assert len(imported_shapes) == 1
    assert imported_shapes[0].fill == frame.fill
    assert imported_shapes[0].stroke == frame.stroke
    assert result.warnings == ()


def test_odt_export_roundtrips_parallel_anchored_text_frame() -> None:
    anchor_paragraph = Paragraph(
        id="parallel-frame-anchor",
        revision=0,
        runs=(Run("", CHAR),),
        style=PARA,
    )
    frame = ShapeBlock(
        id="parallel-text-frame",
        revision=0,
        geometry=ShapeGeometry("rect"),
        width_px=192,
        height_px=48,
        align="left",
        fill=ShapeFillNone(),
        stroke=ShapeStrokeNone(),
        text=ShapeTextBody(
            blocks=(
                Paragraph(
                    id="parallel-frame-body",
                    revision=0,
                    runs=(Run("Parallel label", CHAR),),
                    style=PARA,
                ),
            )
        ),
        wrap="square",
        anchor=ImageAnchor(
            behind=True,
            offset_x_px=24,
            offset_y_px=48,
            rel_from_h="character",
            rel_from_v="paragraph",
            z=4,
        ),
    )
    result = run_export(
        replace(doc_of(""), blocks=(anchor_paragraph, frame)),
        "odt",
    )

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    frame_node = content.find(f".//{_q(_DRAW, 'frame')}")
    assert frame_node is not None
    style_name = frame_node.get(_q(_DRAW, "style-name"))
    assert style_name is not None
    style = next(
        node
        for node in content.findall(f".//{_q(_STYLE, 'style')}")
        if node.get(_q(_STYLE, "name")) == style_name
    )
    graphic = style.find(_q(_STYLE, "graphic-properties"))
    assert graphic is not None
    assert graphic.get(_q(_STYLE, "wrap")) == "parallel"
    assert graphic.get(_q(_STYLE, "run-through")) == "background"

    imported_shapes = [
        block
        for block in run_import(result.bytes).doc.blocks
        if isinstance(block, ShapeBlock)
    ]
    assert len(imported_shapes) == 1
    assert imported_shapes[0].wrap == "square"
    assert imported_shapes[0].anchor == frame.anchor
    assert result.warnings == ()


def test_odt_export_roundtrips_table_column_widths_and_row_heights() -> None:
    table = TableBlock(
        id="geometry-table",
        revision=0,
        rows=(
            TableRow(
                cells=tuple(
                    TableCell(
                        id=f"geometry-{name}",
                        blocks=(
                            Paragraph(
                                id=f"geometry-{name}-p",
                                revision=0,
                                runs=(Run(name, CHAR),),
                                style=PARA,
                            ),
                        ),
                    )
                    for name in ("A", "B")
                ),
                props=RowProps(height=RowHeight(80, "atLeast")),
            ),
        ),
        col_fractions=(0.25, 0.75),
    )
    result = run_export(replace(doc_of(""), blocks=(table,)), "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    table_node = content.find(f".//{_q(_TABLE, 'table')}")
    assert table_node is not None
    row_node = table_node.find(_q(_TABLE, "table-row"))
    assert row_node is not None
    row_style_name = row_node.get(_q(_TABLE, "style-name"))
    assert row_style_name is not None
    row_style = next(
        style
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "name")) == row_style_name
    )
    row_properties = row_style.find(_q(_STYLE, "table-row-properties"))
    assert row_properties is not None
    assert row_properties.get(_q(_STYLE, "min-row-height")) == "60.00000000pt"

    columns = table_node.findall(_q(_TABLE, "table-column"))
    column_styles = {
        style.get(_q(_STYLE, "name")): style
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "family")) == "table-column"
    }
    assert [
        column_styles[column.get(_q(_TABLE, "style-name"))]
        .find(_q(_STYLE, "table-column-properties"))
        .get(_q(_STYLE, "rel-column-width"))
        for column in columns
    ] == ["1*", "3*"]

    imported = run_import(result.bytes).doc.blocks[0]
    assert isinstance(imported, TableBlock)
    assert imported.col_fractions == pytest.approx((0.25, 0.75))
    assert imported.rows[0].props is not None
    assert imported.rows[0].props.height is not None
    assert imported.rows[0].props.height.rule == "atLeast"
    assert imported.rows[0].props.height.value == pytest.approx(80)


def test_odt_export_roundtrips_table_width_alignment_and_indent() -> None:
    table = TableBlock(
        id="table-properties",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(
                        id="table-properties-cell",
                        blocks=(
                            Paragraph(
                                id="table-properties-paragraph",
                                revision=0,
                                runs=(Run("Table", CHAR),),
                                style=PARA,
                            ),
                        ),
                    ),
                )
            ),
        ),
        preferred_width=TablePreferredWidth("px", 780),
        align="center",
        indent_px=-4.5,
    )
    result = run_export(replace(doc_of(""), blocks=(table,)), "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    table_node = content.find(f".//{_q(_TABLE, 'table')}")
    assert table_node is not None
    style_name = table_node.get(_q(_TABLE, "style-name"))
    assert style_name is not None
    table_style = next(
        style
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "name")) == style_name
    )
    properties = table_style.find(_q(_STYLE, "table-properties"))
    assert properties is not None
    assert properties.get(_q(_STYLE, "width")) == "585.00000000pt"
    assert properties.get(_q(_TABLE, "align")) == "center"
    assert properties.get(_q(_FO, "margin-left")) == "-3.37500000pt"

    imported = run_import(result.bytes).doc.blocks[0]
    assert isinstance(imported, TableBlock)
    assert imported.preferred_width == TablePreferredWidth(
        "px",
        pytest.approx(780),
    )
    assert imported.align == "center"
    assert imported.indent_px == pytest.approx(-4.5)


def test_odt_export_uses_centimeters_for_page_geometry() -> None:
    result = run_export(doc_of("page geometry"), "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        styles = ET.fromstring(archive.read("styles.xml"))
    page_layout = styles.find(f".//{_q(_STYLE, 'page-layout-properties')}")
    assert page_layout is not None
    assert page_layout.get(_q(_FO, "page-width")) == "21.59000000cm"
    assert page_layout.get(_q(_FO, "page-height")) == "27.94000000cm"
    assert page_layout.get(_q(_FO, "margin-top")) == "2.54000000cm"

    imported = run_import(result.bytes).doc
    assert imported.section.page_width_px == pytest.approx(SECTION.page_width_px)
    assert imported.section.page_height_px == pytest.approx(SECTION.page_height_px)


def test_odt_export_links_master_page_only_to_first_flow_paragraph() -> None:
    cell_paragraph = Paragraph(
        id="cell-paragraph",
        revision=0,
        runs=(Run("table cell", CHAR),),
        style=PARA,
    )
    table = TableBlock(
        id="first-table",
        revision=0,
        rows=(
            TableRow(
                cells=(
                    TableCell(
                        id="first-cell",
                        blocks=(cell_paragraph,),
                    ),
                )
            ),
        ),
    )
    first_flow = Paragraph(
        id="first-flow",
        revision=0,
        runs=(Run("first flow", CHAR),),
        style=PARA,
    )
    second_flow = Paragraph(
        id="second-flow",
        revision=0,
        runs=(Run("second flow", CHAR),),
        style=PARA,
    )
    document = replace(
        doc_of(""),
        blocks=(table, first_flow, second_flow),
    )
    result = run_export(document, "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    office_text = content.find(f"./{_q(_OFFICE, 'body')}/{_q(_OFFICE, 'text')}")
    assert office_text is not None
    flow_paragraphs = [
        child
        for child in office_text
        if child.tag in {_q(_TEXT, "p"), _q(_TEXT, "h")}
    ]
    assert len(flow_paragraphs) == 2
    first_style_name = flow_paragraphs[0].get(_q(_TEXT, "style-name"))
    second_style_name = flow_paragraphs[1].get(_q(_TEXT, "style-name"))
    assert first_style_name is not None
    assert second_style_name is not None
    assert first_style_name == second_style_name

    table_styles = {
        style.get(_q(_STYLE, "name")): style
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "family")) == "table"
    }
    table_node = office_text.find(_q(_TABLE, "table"))
    assert table_node is not None
    table_style_name = table_node.get(_q(_TABLE, "style-name"))
    assert table_style_name is not None
    assert (
        table_styles[table_style_name].get(_q(_STYLE, "master-page-name"))
        == "Default"
    )

    paragraph_styles = {
        style.get(_q(_STYLE, "name")): style
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "family")) == "paragraph"
    }
    first_style = paragraph_styles[first_style_name]
    second_style = paragraph_styles[second_style_name]
    assert first_style.get(_q(_STYLE, "master-page-name")) is None
    assert second_style.get(_q(_STYLE, "master-page-name")) is None

    cell_flow = content.find(f".//{_q(_TABLE, 'table-cell')}/{_q(_TEXT, 'p')}")
    assert cell_flow is not None
    cell_style_name = cell_flow.get(_q(_TEXT, "style-name"))
    assert cell_style_name is not None
    assert paragraph_styles[cell_style_name].get(
        _q(_STYLE, "master-page-name")
    ) is None


def test_odt_export_roundtrips_table_cell_style_properties() -> None:
    cell = TableCell(
        id="styled-cell",
        blocks=(
            Paragraph(
                id="styled-cell-p",
                revision=0,
                runs=(Run("styled cell", CHAR),),
                style=PARA,
            ),
        ),
        shading="#ffeecc",
        borders=CellBorders(
            top=CellBorder("#123456", 1.0, "single"),
            bottom=CellBorder("#abcdef", 2.0, "dashed"),
        ),
        margin=CellMargin(top=2.0, right=3.0, bottom=4.0, left=5.0),
        v_align="center",
    )
    table = TableBlock(
        id="styled-table",
        revision=0,
        rows=(TableRow(cells=(cell,)),),
    )
    document = replace(doc_of(""), blocks=(table,))

    result = run_export(document, "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    cell_node = content.find(f".//{_q(_TABLE, 'table-cell')}")
    assert cell_node is not None
    style_name = cell_node.get(_q(_TABLE, "style-name"))
    assert style_name is not None
    cell_style = next(
        (
            node
            for node in content.findall(f".//{_q(_STYLE, 'style')}")
            if node.get(_q(_STYLE, "name")) == style_name
        ),
        None,
    )
    assert cell_style is not None
    props = cell_style.find(_q(_STYLE, "table-cell-properties"))
    assert props is not None
    assert props.get(_q(_FO, "background-color")) == "#ffeecc"
    assert props.get(_q(_FO, "border-top")) == "0.75000000pt solid #123456"
    assert props.get(_q(_FO, "border-right")) == "none"
    assert props.get(_q(_FO, "border-bottom")) == "1.50000000pt dashed #abcdef"
    assert props.get(_q(_FO, "padding-top")) == "1.50000000pt"
    assert props.get(_q(_FO, "padding-right")) == "2.25000000pt"
    assert props.get(_q(_STYLE, "vertical-align")) == "middle"

    imported = run_import(result.bytes).doc
    imported_table = imported.blocks[0]
    assert isinstance(imported_table, TableBlock)
    imported_cell = imported_table.rows[0].cells[0]
    assert imported_cell.shading == cell.shading
    assert imported_cell.margin is not None
    assert imported_cell.margin.top == pytest.approx(2.0)
    assert imported_cell.margin.right == pytest.approx(3.0)
    assert imported_cell.margin.bottom == pytest.approx(4.0)
    assert imported_cell.margin.left == pytest.approx(5.0)
    assert imported_cell.v_align == cell.v_align
    assert imported_cell.borders is not None
    assert imported_cell.borders.top == cell.borders.top
    assert imported_cell.borders.right is None
    assert imported_cell.borders.bottom is not None
    assert imported_cell.borders.bottom.color == "#abcdef"
    assert imported_cell.borders.bottom.width_px == pytest.approx(2.0)
    assert imported_cell.borders.bottom.style == "dashed"
    assert not any(
        warning.code == "odt-table-cell-format-flattened"
        for warning in result.warnings
    )


def test_odt_export_roundtrips_vertical_cell_writing_mode() -> None:
    cell = TableCell(
        id="vertical-cell",
        blocks=(
            Paragraph(
                id="vertical-cell-p",
                revision=0,
                runs=(Run("vertical", CHAR),),
                style=PARA,
            ),
        ),
        text_direction="tbRl",
    )
    table = TableBlock(
        id="vertical-table",
        revision=0,
        rows=(TableRow(cells=(cell,)),),
    )
    document = replace(doc_of(""), blocks=(table,))

    result = run_export(document, "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    cell_node = content.find(f".//{_q(_TABLE, 'table-cell')}")
    assert cell_node is not None
    style_name = cell_node.get(_q(_TABLE, "style-name"))
    assert style_name is not None
    cell_style = next(
        node
        for node in content.findall(f".//{_q(_STYLE, 'style')}")
        if node.get(_q(_STYLE, "name")) == style_name
    )
    properties = cell_style.find(_q(_STYLE, "table-cell-properties"))
    assert properties is not None
    assert properties.get(_q(_STYLE, "writing-mode")) == "tb-rl"
    assert result.warnings == ()

    imported = run_import(result.bytes).doc.blocks[0]
    assert isinstance(imported, TableBlock)
    assert imported.rows[0].cells[0].text_direction == "tbRl"


def test_odt_export_roundtrips_single_level_bullet_and_number_lists() -> None:
    bullet_ref = ParaListRef(list_id="bullet-list", level=0)
    number_ref = ParaListRef(list_id="number-list", level=0)
    paragraphs = (
        Paragraph(
            id="bullet-one",
            revision=0,
            runs=(Run("Bullet one", CHAR),),
            style=replace(PARA, list=bullet_ref),
        ),
        Paragraph(
            id="bullet-two",
            revision=0,
            runs=(Run("Bullet two", CHAR),),
            style=replace(PARA, list=bullet_ref),
        ),
        Paragraph(
            id="number-one",
            revision=0,
            runs=(Run("Number one", CHAR),),
            style=replace(PARA, list=number_ref),
        ),
        Paragraph(
            id="number-two",
            revision=0,
            runs=(Run("Number two", CHAR),),
            style=replace(PARA, list=number_ref),
        ),
    )
    document = replace(
        doc_of(""),
        blocks=paragraphs,
        lists={
            "bullet-list": bullet_list_definition("bullet-list", "◦"),
            "number-list": number_list_definition(
                "number-list", "decimal", ")"
            ),
        },
    )

    result = run_export(document, "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    list_nodes = content.findall(f".//{_q(_TEXT, 'list')}")
    assert len(list_nodes) == 2
    assert [
        len(node.findall(_q(_TEXT, "list-item"))) for node in list_nodes
    ] == [2, 2]
    style_nodes = content.findall(f".//{_q(_TEXT, 'list-style')}")
    assert len(style_nodes) == 2
    assert not any(warning.code == "odt-lists-flattened" for warning in result.warnings)

    imported = run_import(result.bytes).doc
    imported_paragraphs = [
        block for block in imported.blocks if isinstance(block, Paragraph)
    ]
    assert [text_of_runs(paragraph.runs) for paragraph in imported_paragraphs] == [
        "Bullet one",
        "Bullet two",
        "Number one",
        "Number two",
    ]
    refs = [paragraph.style.list for paragraph in imported_paragraphs]
    assert refs[0] == refs[1]
    assert refs[2] == refs[3]
    assert refs[0] is not None and refs[2] is not None
    assert refs[0].list_id != refs[2].list_id
    assert imported.lists is not None
    assert imported.lists[refs[0].list_id].levels[0].bullet_char == "◦"
    assert imported.lists[refs[2].list_id].levels[0].text == "%1)"


def test_odt_export_warns_when_flattening_unsupported_list_levels() -> None:
    paragraph = Paragraph(
        id="nested-list-item",
        revision=0,
        runs=(Run("Nested item", CHAR),),
        style=replace(PARA, list=ParaListRef(list_id="bullets", level=1)),
    )
    document = replace(
        doc_of(""),
        blocks=(paragraph,),
        lists={"bullets": bullet_list_definition("bullets", "•")},
    )

    result = run_export(document, "odt")

    assert any(
        warning.code == "odt-lists-flattened" for warning in result.warnings
    )
    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    assert content.find(f".//{_q(_TEXT, 'list')}") is None
    imported = run_import(result.bytes).doc
    paragraph = imported.blocks[0]
    assert isinstance(paragraph, Paragraph)
    assert text_of_runs(paragraph.runs) == "Nested item"


def test_odt_export_reports_equation_loss() -> None:
    """An unsupported inline equation is disclosed and remains readable."""
    equation = MathEquation(
        root=MathRow(children=(MathIdent(text="x"),)),
        display=False,
    )
    paragraph = Paragraph(
        id="inline-equation",
        revision=0,
        runs=(Run("\uFFFC", replace(CHAR, equation=equation)),),
        style=PARA,
    )
    result = run_export(replace(doc_of(""), blocks=(paragraph,)), "odt")

    assert any(warning.code == "odt-equation-skipped" for warning in result.warnings)
    imported = run_import(result.bytes).doc
    assert text_of_runs(imported.blocks[0].runs) == "[Equation]"


def test_odt_export_embeds_and_roundtrips_image_bytes() -> None:
    media_id = hashlib.sha256(PNG_1PX).hexdigest()
    image = ImageBlock(
        id="image",
        revision=0,
        src=f"sw-image:{media_id}",
        width_px=24.0,
        height_px=12.0,
        align="center",
        media_id=media_id,
    )
    document = replace(doc_of(""), blocks=(image,))

    result = run_export(
        document,
        "odt",
        images={f"sw-image:{media_id}": PNG_1PX},
    )

    with ZipFile(BytesIO(result.bytes)) as archive:
        pictures = [name for name in archive.namelist() if name.startswith("Pictures/")]
        assert len(pictures) == 1
        assert archive.read(pictures[0]) == PNG_1PX
        content = ET.fromstring(archive.read("content.xml"))
        manifest = ET.fromstring(archive.read("META-INF/manifest.xml"))
        draw_ns = "urn:oasis:names:tc:opendocument:xmlns:drawing:1.0"
        image_node = content.find(f".//{_q(draw_ns, 'image')}")
        assert image_node is not None
        assert image_node.get("{http://www.w3.org/1999/xlink}href") == pictures[0]
        manifest_entries = manifest.findall(_q(_MANIFEST, "file-entry"))
        assert any(
            entry.get(_q(_MANIFEST, "full-path")) == pictures[0]
            for entry in manifest_entries
        )
        assert any(
            entry.get(_q(_MANIFEST, "media-type")) == "image/png"
            for entry in manifest_entries
        )

    imported = run_import(result.bytes).doc
    assert len(imported.blocks) == 1
    imported_image = imported.blocks[0]
    assert isinstance(imported_image, Paragraph)
    assert text_of_runs(imported_image.runs) == "\uFFFC"
    assert len(imported_image.runs) == 1
    inline_image = imported_image.runs[0].style.inline_image
    assert inline_image is not None
    assert inline_image.width_px == 24.0
    assert inline_image.height_px == 12.0
    assert imported_image.style.align == "center"
    assert inline_image.src.startswith("data:image/png;base64,")


def test_odt_export_roundtrips_page_positioned_image_anchor() -> None:
    media_id = hashlib.sha256(PNG_1PX).hexdigest()
    anchor = ImageAnchor(
        behind=True,
        offset_x_px=120.0,
        offset_y_px=240.0,
        rel_from_h="page",
        rel_from_v="page",
        z=7,
    )
    image = ImageBlock(
        id="page-image",
        revision=0,
        src=f"sw-image:{media_id}",
        width_px=192.0,
        height_px=96.0,
        align="left",
        media_id=media_id,
        anchor=anchor,
    )
    result = run_export(
        replace(doc_of(""), blocks=(image,)),
        "odt",
        images={f"sw-image:{media_id}": PNG_1PX},
    )

    assert result.warnings == ()
    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    frame = content.find(f".//{_q(_DRAW, 'frame')}")
    assert frame is not None
    assert frame.get(_q(_TEXT, "anchor-type")) == "page"
    assert frame.get(_q(_SVG, "x")) == "90.00000000pt"
    assert frame.get(_q(_SVG, "y")) == "180.00000000pt"
    assert frame.get(_q(_DRAW, "z-index")) == "7"
    style_name = frame.get(_q(_DRAW, "style-name"))
    assert style_name is not None
    graphic_style = content.find(
        f".//{_q(_STYLE, 'style')}[@{{{_STYLE}}}name='{style_name}']"
    )
    assert graphic_style is not None
    graphic = graphic_style.find(_q(_STYLE, "graphic-properties"))
    assert graphic is not None
    assert graphic.get(_q(_STYLE, "run-through")) == "background"

    imported = run_import(result.bytes)
    imported_image = imported.doc.blocks[0]
    assert isinstance(imported_image, ImageBlock)
    assert imported_image.anchor == anchor
    assert imported.warnings == ()


def test_odt_export_roundtrips_character_anchored_image() -> None:
    media_id = hashlib.sha256(PNG_1PX).hexdigest()
    anchor = ImageAnchor(
        behind=True,
        offset_x_px=24.0,
        offset_y_px=48.0,
        rel_from_h="character",
        rel_from_v="paragraph",
        z=4,
    )
    paragraph = Paragraph(
        id="image-anchor-paragraph",
        revision=0,
        runs=(Run("Image anchor", CHAR),),
        style=PARA,
    )
    image = ImageBlock(
        id="character-image",
        revision=0,
        src=f"sw-image:{media_id}",
        width_px=192.0,
        height_px=96.0,
        align="left",
        media_id=media_id,
        anchor=anchor,
    )
    result = run_export(
        replace(doc_of(""), blocks=(paragraph, image)),
        "odt",
        images={f"sw-image:{media_id}": PNG_1PX},
    )

    assert result.warnings == ()
    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    office_text = content.find(f"./{_q(_OFFICE, 'body')}/{_q(_OFFICE, 'text')}")
    assert office_text is not None
    flow_paragraphs = office_text.findall(_q(_TEXT, "p"))
    assert len(flow_paragraphs) == 1
    frame = flow_paragraphs[0].find(_q(_DRAW, "frame"))
    assert frame is not None
    assert frame.get(_q(_TEXT, "anchor-type")) == "char"
    assert frame.get(_q(_SVG, "x")) == "18.00000000pt"
    assert frame.get(_q(_SVG, "y")) == "36.00000000pt"
    assert frame.get(_q(_DRAW, "z-index")) == "4"
    style_name = frame.get(_q(_DRAW, "style-name"))
    assert style_name is not None
    graphic_style = next(
        style
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "name")) == style_name
    )
    graphic = graphic_style.find(_q(_STYLE, "graphic-properties"))
    assert graphic is not None
    assert graphic.get(_q(_STYLE, "horizontal-rel")) == "paragraph"
    assert graphic.get(_q(_STYLE, "vertical-rel")) == "paragraph"
    assert graphic.get(_q(_STYLE, "run-through")) == "background"

    imported = run_import(result.bytes)
    imported_paragraph, imported_image = imported.doc.blocks
    assert isinstance(imported_paragraph, Paragraph)
    assert isinstance(imported_image, ImageBlock)
    assert imported_image.anchor == anchor
    assert [warning.code for warning in imported.warnings] == [
        "odt-text-frame-order-flattened"
    ]


def test_odt_export_roundtrips_character_page_anchored_image() -> None:
    media_id = hashlib.sha256(PNG_1PX).hexdigest()
    anchor = ImageAnchor(
        behind=True,
        offset_x_px=24.0,
        offset_y_px=48.0,
        rel_from_h="character",
        rel_from_v="page",
    )
    paragraph = Paragraph(
        id="page-image-anchor-paragraph",
        revision=0,
        runs=(Run("Page-relative image anchor", CHAR),),
        style=PARA,
    )
    image = ImageBlock(
        id="character-page-image",
        revision=0,
        src=f"sw-image:{media_id}",
        width_px=192.0,
        height_px=96.0,
        align="left",
        media_id=media_id,
        anchor=anchor,
    )
    result = run_export(
        replace(doc_of(""), blocks=(paragraph, image)),
        "odt",
        images={f"sw-image:{media_id}": PNG_1PX},
    )

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    frame = content.find(f".//{_q(_DRAW, 'frame')}")
    assert frame is not None
    style_name = frame.get(_q(_DRAW, "style-name"))
    assert style_name is not None
    graphic = next(
        style.find(_q(_STYLE, "graphic-properties"))
        for style in content.findall(f".//{_q(_STYLE, 'style')}")
        if style.get(_q(_STYLE, "name")) == style_name
    )
    assert graphic is not None
    assert graphic.get(_q(_STYLE, "vertical-rel")) == "page"

    imported = run_import(result.bytes)
    imported_image = imported.doc.blocks[1]
    assert isinstance(imported_image, ImageBlock)
    assert imported_image.anchor == anchor
    assert [warning.code for warning in imported.warnings] == [
        "odt-text-frame-order-flattened"
    ]


def test_odt_export_roundtrips_mixed_inline_image_order() -> None:
    media_id = hashlib.sha256(PNG_1PX).hexdigest()
    inline_image = InlineImage(
        src=f"sw-image:{media_id}",
        width_px=57.6,
        height_px=57.6,
        media_id=media_id,
    )
    paragraph = Paragraph(
        id="mixed-inline-image",
        revision=0,
        runs=(
            Run("before", CHAR),
            Run("\uFFFC", replace(CHAR, inline_image=inline_image)),
            Run("after", CHAR),
        ),
        style=PARA,
    )
    result = run_export(
        replace(doc_of(""), blocks=(paragraph,)),
        "odt",
        images={inline_image.src: PNG_1PX},
    )

    assert result.warnings == ()
    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
        office_text = content.find(f"./{_q(_OFFICE, 'body')}/{_q(_OFFICE, 'text')}")
        assert office_text is not None
        flow_paragraphs = office_text.findall(_q(_TEXT, "p"))
        assert len(flow_paragraphs) == 1
        flow = flow_paragraphs[0]
        assert [child.tag for child in flow] == [
            _q(_TEXT, "span"),
            _q(_DRAW, "frame"),
            _q(_TEXT, "span"),
        ]
        assert "".join(flow[0].itertext()) == "before"
        frame = flow[1]
        assert frame.get(_q(_TEXT, "anchor-type")) == "as-char"
        image_node = frame.find(_q(_DRAW, "image"))
        assert image_node is not None
        image_path = image_node.get("{http://www.w3.org/1999/xlink}href")
        assert image_path is not None
        assert image_path in archive.namelist()
        assert "".join(flow[2].itertext()) == "after"

    imported = run_import(result.bytes)
    assert len(imported.doc.blocks) == 1
    imported_paragraph = imported.doc.blocks[0]
    assert isinstance(imported_paragraph, Paragraph)
    assert [run.text for run in imported_paragraph.runs] == [
        "before",
        "\uFFFC",
        "after",
    ]
    imported_image = imported_paragraph.runs[1].style.inline_image
    assert imported_image is not None
    assert imported_image.media_id == media_id
    assert imported_image.width_px == pytest.approx(57.6)
    assert imported_image.height_px == pytest.approx(57.6)
    assert imported.warnings == ()


def test_odt_export_roundtrips_paragraph_shading_and_borders() -> None:
    decorated = Paragraph(
        id="decorated",
        revision=0,
        runs=(Run("decorated", CHAR),),
        style=replace(
            PARA,
            shading="#ffeecc",
            borders=ParaBorders(
                top=CellBorder("#123456", 1.0, "single"),
                bottom=CellBorder("#abcdef", 2.0, "dashed"),
            ),
        ),
    )
    cleared = Paragraph(
        id="cleared",
        revision=0,
        runs=(Run("cleared", CHAR),),
        style=replace(PARA, shading_cleared=True, borders_cleared=True),
    )
    document = replace(doc_of(""), blocks=(decorated, cleared))

    result = run_export(document, "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    paragraphs = content.findall(f".//{_q(_TEXT, 'p')}")
    assert len(paragraphs) == 2
    styles = {
        node.get(_q(_STYLE, "name")): node
        for node in content.findall(f".//{_q(_STYLE, 'style')}")
    }
    decorated_style_name = paragraphs[0].get(_q(_TEXT, "style-name"))
    cleared_style_name = paragraphs[1].get(_q(_TEXT, "style-name"))
    assert decorated_style_name is not None and cleared_style_name is not None
    decorated_props = styles[decorated_style_name].find(
        _q(_STYLE, "paragraph-properties")
    )
    cleared_props = styles[cleared_style_name].find(_q(_STYLE, "paragraph-properties"))
    assert decorated_props is not None and cleared_props is not None
    assert decorated_props.get(_q(_FO, "background-color")) == "#ffeecc"
    assert decorated_props.get(_q(_FO, "border-top")) == "0.75000000pt solid #123456"
    assert decorated_props.get(_q(_FO, "border-right")) == "none"
    assert decorated_props.get(_q(_FO, "border-bottom")) == "1.50000000pt dashed #abcdef"
    assert decorated_props.get(_q(_FO, "border-left")) == "none"
    assert cleared_props.get(_q(_FO, "background-color")) == "transparent"
    assert cleared_props.get(_q(_FO, "border")) == "none"

    imported = run_import(result.bytes)
    imported_decorated, imported_cleared = imported.doc.blocks
    assert isinstance(imported_decorated, Paragraph)
    assert imported_decorated.style.shading == "#ffeecc"
    assert imported_decorated.style.borders == decorated.style.borders
    assert isinstance(imported_cleared, Paragraph)
    assert imported_cleared.style.shading_cleared is True
    assert imported_cleared.style.borders_cleared is True
    assert not any(
        warning.code == "odt-paragraph-format-flattened"
        for warning in result.warnings
    )


def test_odt_export_leading_table_carries_default_master_page() -> None:
    table = TableBlock(
        id="leading-tbl",
        revision=0,
        col_fractions=(0.5, 0.5),
        rows=(
            TableRow(
                cells=(
                    TableCell(
                        id="c0",
                        blocks=(
                            Paragraph(
                                id="tp0",
                                revision=0,
                                runs=(Run("A", CHAR),),
                                style=PARA,
                            ),
                        ),
                    ),
                    TableCell(
                        id="c1",
                        blocks=(
                            Paragraph(
                                id="tp1",
                                revision=0,
                                runs=(Run("B", CHAR),),
                                style=PARA,
                            ),
                        ),
                    ),
                ),
            ),
        ),
    )
    after = Paragraph(
        id="after-tbl",
        revision=0,
        runs=(Run("After table", CHAR),),
        style=PARA,
    )
    document = replace(doc_of(""), blocks=(table, after))

    result = run_export(document, "odt")

    with ZipFile(BytesIO(result.bytes)) as archive:
        content = ET.fromstring(archive.read("content.xml"))
    styles = {
        (node.get(_q(_STYLE, "family")), node.get(_q(_STYLE, "name"))): node
        for node in content.findall(f".//{_q(_STYLE, 'style')}")
    }
    table_node = content.find(f".//{_q(_TABLE, 'table')}")
    assert table_node is not None
    table_style_name = table_node.get(_q(_TABLE, "style-name"))
    assert table_style_name is not None
    assert (
        styles[("table", table_style_name)].get(_q(_STYLE, "master-page-name"))
        == "Default"
    )

    body = content.find(f".//{_q(_OFFICE, 'text')}")
    assert body is not None
    top_paragraphs = body.findall(_q(_TEXT, "p"))
    assert len(top_paragraphs) == 1
    after_style_name = top_paragraphs[0].get(_q(_TEXT, "style-name"))
    assert after_style_name is not None
    assert (
        styles[("paragraph", after_style_name)].get(_q(_STYLE, "master-page-name"))
        is None
    )


def test_odt_export_embeds_display_equation_as_mathml_object_and_roundtrips() -> None:
    from unified_libs.math.mathml.parse import parse_mathml

    from solidwriting.model.document import EquationBlock

    equation = parse_mathml(
        '<math xmlns="http://www.w3.org/1998/Math/MathML" display="block">'
        "<mfrac><mrow><mi>a</mi><mo>+</mo><mi>b</mi></mrow><mi>c</mi></mfrac>"
        "</math>"
    )
    document = replace(
        doc_of(""),
        blocks=(
            Paragraph(id="p1", revision=0, runs=(Run("Before", CHAR),), style=PARA),
            EquationBlock(id="eq1", revision=0, equation=equation),
            Paragraph(id="p2", revision=0, runs=(Run("After", CHAR),), style=PARA),
        ),
    )

    result = run_export(document, "odt")

    assert result.warnings == ()
    with ZipFile(BytesIO(result.bytes)) as archive:
        names = set(archive.namelist())
        assert "Object 1/content.xml" in names
        math_xml = archive.read("Object 1/content.xml").decode("utf-8")
        assert "<mfrac>" in math_xml
        manifest = ET.fromstring(archive.read("META-INF/manifest.xml"))
    entries = {
        entry.get(_q(_MANIFEST, "full-path")): entry.get(_q(_MANIFEST, "media-type"))
        for entry in manifest.findall(_q(_MANIFEST, "file-entry"))
    }
    assert entries["Object 1/"] == "application/vnd.oasis.opendocument.formula"
    assert entries["Object 1/content.xml"] == "text/xml"

    reimported = run_import(result.bytes)
    assert reimported.warnings == ()
    assert len(reimported.doc.blocks) == 3
    assert isinstance(reimported.doc.blocks[1], EquationBlock)


def test_odt_export_and_import_roundtrips_first_and_even_page_bands() -> None:
    def para(pid: str, text: str) -> Paragraph:
        return Paragraph(id=pid, revision=0, runs=(Run(text, CHAR),), style=PARA)

    base = doc_of("Body")
    document = replace(
        base,
        section=replace(
            base.section,
            header=(para("ho", "ODD HEADER"),),
            header_first=(para("hf", "FIRST HEADER"),),
            header_even=(para("he", "EVEN HEADER"),),
            footer=(para("fo", "ODD FOOTER"),),
            footer_first=(para("ff", "FIRST FOOTER"),),
            footer_even=(para("fe", "EVEN FOOTER"),),
        ),
    )

    result = run_export(document, "odt")
    assert result.warnings == ()

    reimported = run_import(result.bytes)
    assert reimported.warnings == ()
    sec = reimported.doc.section
    assert sec.header is not None and text_of_runs(sec.header[0].runs) == "ODD HEADER"
    assert (
        sec.header_first is not None
        and text_of_runs(sec.header_first[0].runs) == "FIRST HEADER"
    )
    assert (
        sec.header_even is not None
        and text_of_runs(sec.header_even[0].runs) == "EVEN HEADER"
    )
    assert sec.footer is not None and text_of_runs(sec.footer[0].runs) == "ODD FOOTER"
    assert (
        sec.footer_first is not None
        and text_of_runs(sec.footer_first[0].runs) == "FIRST FOOTER"
    )
    assert (
        sec.footer_even is not None
        and text_of_runs(sec.footer_even[0].runs) == "EVEN FOOTER"
    )


def test_odt_export_roundtrips_in_flow_custom_shape_and_paragraph_image() -> None:
    media_id = hashlib.sha256(PNG_1PX).hexdigest()
    shape = ShapeBlock(
        id="cs1",
        revision=0,
        geometry=ShapeGeometry("rect"),
        width_px=192.0,
        height_px=96.0,
        align="left",
        fill=ShapeFillSolid("#d9ead3"),
        stroke=ShapeStrokeSolid("#38761d", 1.5),
        text=ShapeTextBody(
            blocks=(
                Paragraph(
                    id="csp1",
                    revision=0,
                    runs=(Run("Custom shape body", CHAR),),
                    style=PARA,
                ),
            ),
            vertical_anchor="t",
            insets_px=(14.4, 9.6, 14.4, 9.6),
            wrap_none=True,
        ),
        space_before_px=4.0,
        space_after_px=12.0,
    )
    floating_img = ImageBlock(
        id="pimg1",
        revision=0,
        src=f"sw-image:{media_id}",
        width_px=96.0,
        height_px=64.0,
        align="left",
        media_id=media_id,
        wrap="square",
        anchor=ImageAnchor(
            behind=False,
            offset_x_px=36.0,
            offset_y_px=18.0,
            rel_from_h="column",
            rel_from_v="paragraph",
        ),
    )
    document = replace(doc_of(""), blocks=(shape, floating_img))

    result = run_export(
        document, "odt", images={f"sw-image:{media_id}": PNG_1PX}
    )
    assert result.warnings == ()

    reimported = run_import(result.bytes)
    assert reimported.warnings == ()
    shapes = [b for b in reimported.doc.blocks if isinstance(b, ShapeBlock)]
    images = [b for b in reimported.doc.blocks if isinstance(b, ImageBlock)]
    assert len(shapes) == 1
    assert shapes[0].text is not None
    assert shapes[0].text.vertical_anchor == "t"
    assert shapes[0].text.wrap_none is True
    assert shapes[0].text.insets_px == pytest.approx((14.4, 9.6, 14.4, 9.6))
    assert shapes[0].space_before_px == pytest.approx(4.0)
    assert shapes[0].space_after_px == pytest.approx(12.0)
    assert len(images) == 1
    assert images[0].wrap == "square"
    assert images[0].anchor == ImageAnchor(
        behind=False,
        offset_x_px=36.0,
        offset_y_px=18.0,
        rel_from_h="column",
        rel_from_v="paragraph",
    )




