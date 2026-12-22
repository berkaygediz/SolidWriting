# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic ODT coverage for a multirow table header."""

from io import BytesIO
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from test_odt_import import _content, _odt_package

from solidwriting.formats.export_pipeline import run_export
from solidwriting.formats.odt import run_odt_import
from solidwriting.layout import metrics
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Paragraph, TableBlock

_TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"


def test_odt_two_header_rows_keep_order_through_export() -> None:
    content = _content(
        "<table:table><table:table-header-rows>"
        "<table:table-row><table:table-cell><text:p>First header</text:p>"
        "</table:table-cell></table:table-row>"
        "<table:table-row><table:table-cell><text:p>Second header</text:p>"
        "</table:table-cell></table:table-row></table:table-header-rows>"
        "<table:table-row><table:table-cell><text:p>Body</text:p>"
        "</table:table-cell></table:table-row></table:table>"
    )

    def check(document: object) -> None:
        assert isinstance(document, TableBlock)
        assert [
            row.props.repeat_header if row.props else None for row in document.rows
        ] == [True, True, None]
        texts = []
        for row in document.rows:
            assert len(row.cells) == 1
            paragraph = row.cells[0].blocks[0]
            assert isinstance(paragraph, Paragraph)
            texts.append("".join(run.text for run in paragraph.runs))
        assert texts == ["First header", "Second header", "Body"]

    imported = run_odt_import(_odt_package(content))
    assert imported.warnings == ()
    check(imported.doc.blocks[0])
    exported = run_export(imported.doc, "odt")
    assert exported.warnings == ()
    with ZipFile(BytesIO(exported.bytes)) as archive:
        root = ET.fromstring(archive.read("content.xml"))
    table = root.find(f".//{_TABLE}table")
    assert table is not None
    groups = table.findall(f"{_TABLE}table-header-rows")
    assert len(groups) == 1
    assert len(groups[0].findall(f"{_TABLE}table-row")) == 2
    assert len(table.findall(f"{_TABLE}table-row")) == 1
    reimported = run_odt_import(exported.bytes)
    assert reimported.warnings == ()
    check(reimported.doc.blocks[0])


def test_odt_multirow_header_repeats_on_following_page() -> None:
    header = "".join(
        f"<table:table-row><table:table-cell><text:p>Header {i}</text:p>"
        "</table:table-cell></table:table-row>"
        for i in range(2)
    )
    body = "".join(
        f"<table:table-row><table:table-cell><text:p>Body {i}</text:p>"
        "</table:table-cell></table:table-row>"
        for i in range(100)
    )
    imported = run_odt_import(
        _odt_package(_content(
            f"<table:table><table:table-header-rows>{header}</table:table-header-rows>"
            f"{body}</table:table>"
        ))
    )
    assert imported.warnings == ()
    table = imported.doc.blocks[0]
    assert isinstance(table, TableBlock)
    previous = metrics._injected_ctx
    metrics.set_measure_context(None)
    try:
        tree = create_layout_engine().layout(imported.doc)
    finally:
        metrics.set_measure_context(previous)
    assert len(tree.pages) > 1
    for page in tree.pages[1:]:
        chunks = [
            block.table for block in page.blocks
            if block.block_id == table.id and block.table is not None
        ]
        assert chunks
        origins = [row.cells[0].origin_row for chunk in chunks for row in chunk.rows]
        assert origins[:2] == [0, 1]
        assert any(origin >= 2 for origin in origins[2:])
