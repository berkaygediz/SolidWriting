# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic legacy DOC rectangular table merge behavior."""

import io
import struct
import zipfile
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
from test_doc_merge_modifiers import _definition, _prls
from test_doc_row_terminator import _synthetic_doc

from solidwriting.formats.doc.fkp import PapxRun
from solidwriting.formats.doc.importer import _assemble, _FcLookup, _Mint, _PieceLookup, _walk_marks
from solidwriting.formats.doc.piece import Piece
from solidwriting.formats.doc.sprm import SPRM_PFTTP, SPRM_TDEFTABLE, SPRM_TVERTMERGE, Prl
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import WarningSink
from solidwriting.formats.export_pipeline import run_export
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Document, PageMargins, Paragraph, SectionProps, TableBlock
from solidwriting.model.table_grid import build_table_grid

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _document(
    rows: list[tuple[tuple[str, ...], tuple[Prl, ...]]],
    overrides: dict[tuple[int, int], tuple[Prl, ...]] | None = None,
) -> tuple[Document, WarningSink]:
    text = ""
    props: dict[int, tuple[Prl, ...]] = {}
    for ri, (cells, prls) in enumerate(rows):
        for ci, content in enumerate(cells):
            text += content
            if overrides and (ri, ci) in overrides:
                props[len(text)] = overrides[ri, ci]
            text += "\x07"
        props[len(text)] = (Prl(SPRM_PFTTP, b"\x01"),) + prls
        text += "\x07"
    text += "after\r"
    pieces = _PieceLookup((Piece(0, len(text), 0, True),))
    papx = _FcLookup(tuple(PapxRun(cp, cp + 1, 0, p) for cp, p in sorted(props.items())))
    hidden = bytearray(len(text))
    marks = _walk_marks(text, pieces, papx, SimpleNamespace(ccp_text=len(text)), hidden)
    sink = WarningSink()
    blocks = _assemble(
        text, pieces, marks, _FcLookup(()), papx, (), _Mint(), hidden, {}, (), (), None,
        warn=sink.add,
    )
    return Document(SectionProps(816, 1056, PageMargins(96, 96, 96, 96)), tuple(blocks)), sink


def _props(flags: tuple[int, ...]) -> tuple[Prl, ...]:
    return (Prl(SPRM_TDEFTABLE, _definition(flags)),)


def _table(doc: Document) -> TableBlock:
    table = doc.blocks[0]
    assert isinstance(table, TableBlock)
    return table


def _xml(doc: Document) -> ElementTree.Element:
    with zipfile.ZipFile(io.BytesIO(run_export(doc, "docx").bytes)) as archive:
        return ElementTree.fromstring(archive.read("word/document.xml"))


@pytest.mark.parametrize("modifier", [False, True])
def test_doc_rectangular_merge_vertical_layout_export(modifier: bool) -> None:
    if modifier:
        first = _prls((SPRM_TVERTMERGE, b"\x02\x00\x03"), flags=(0, 0))
        continuation = _prls((SPRM_TVERTMERGE, b"\x02\x00\x01"), flags=(0, 0))
    else:
        first, continuation = _props((0x60, 0)), _props((0x20, 0))
    doc, sink = _document([
        (("A", "X"), first),
        (("", "Y"), continuation),
        (("", "Z"), continuation),
    ])
    assert not sink.list
    table = _table(doc)
    assert [len(row.cells) for row in table.rows] == [2, 1, 1]
    assert table.rows[0].cells[0].row_span == 3
    grid = build_table_grid(table)
    assert grid.slots[0][0] == grid.slots[1][0] == grid.slots[2][0]
    tree = create_layout_engine().layout(doc)
    assert tree == create_layout_engine().layout(doc)
    placed = next(b.table for p in tree.pages for b in p.blocks if b.table is not None)
    assert placed.rows[0].cells[0].height == pytest.approx(sum(row.height for row in placed.rows))
    root = _xml(doc)
    vmerge = root.findall(f".//{_W}vMerge")
    assert [node.get(f"{_W}val") for node in vmerge] == ["restart", "continue", "continue"]
    assert "".join(node.text or "" for node in root.iter(f"{_W}t")) == "AXYZafter"


def test_doc_rectangular_merge_combined_layout_export() -> None:
    doc, sink = _document([
        (("A", "", "X"), _props((0x62, 0x61, 0))),
        (("", "", "Y"), _props((0x22, 0x21, 0))),
    ])
    assert not sink.list
    table = _table(doc)
    anchor = table.rows[0].cells[0]
    assert (anchor.col_span, anchor.row_span) == (2, 2)
    assert [len(row.cells) for row in table.rows] == [2, 1]
    grid = build_table_grid(table)
    assert grid.slots[0][0] == grid.slots[0][1] == grid.slots[1][0] == grid.slots[1][1]
    tree = create_layout_engine().layout(doc)
    placed = next(b.table for p in tree.pages for b in p.blocks if b.table is not None)
    assert placed.rows[0].cells[0].width == pytest.approx(sum(placed.col_widths[:2]))
    assert placed.rows[0].cells[0].height == pytest.approx(sum(row.height for row in placed.rows))
    root = _xml(doc)
    assert len(root.findall(f".//{_W}gridSpan")) == 2
    assert len(root.findall(f".//{_W}vMerge")) == 2
    assert "".join(node.text or "" for node in root.iter(f"{_W}t")) == "AXYafter"


def test_doc_rectangular_merge_row_fully_covered_by_multiple_spans() -> None:
    doc, sink = _document([
        (("A", "B"), _props((0x60, 0x60))),
        (("", ""), _props((0x20, 0x20))),
    ])
    assert not sink.list
    table = _table(doc)
    assert [len(row.cells) for row in table.rows] == [2, 0]
    assert [cell.row_span for cell in table.rows[0].cells] == [2, 2]
    grid = build_table_grid(table)
    assert grid.slots[0][0] == grid.slots[1][0]
    assert grid.slots[0][1] == grid.slots[1][1]
    tree = create_layout_engine().layout(doc)
    assert tree == create_layout_engine().layout(doc)
    root = _xml(doc)
    assert len(root.findall(f".//{_W}vMerge")) == 4
    assert "".join(node.text or "" for node in root.iter(f"{_W}t")) == "ABafter"


@pytest.mark.parametrize("case", ["content", "properties", "grid", "orphan", "mismatch", "border"])
def test_doc_rectangular_merge_unsafe_cases_preserve_table(case: str) -> None:
    first = _props((0x62, 0x61, 0))
    second = _props((0x22, 0x21, 0))
    lower = ("", "", "Y")
    overrides = None
    if case == "content":
        lower = ("kept", "", "Y")
    elif case == "properties":
        overrides = {(1, 0): (Prl(0x2411, b"\x01"),)}
    elif case == "grid":
        operand = bytearray(_definition((0x22, 0x21, 0)))
        struct.pack_into("<h", operand, 5, 1100)
        second = (Prl(SPRM_TDEFTABLE, bytes(operand)),)
    elif case == "orphan":
        first = _props((2, 1, 0))
    elif case == "mismatch":
        second = _props((0x22, 1, 0))
    else:
        operand = bytearray(_definition((0x22, 0x21, 0)))
        operand[2 + 1 + 8 + 20 + 4] = 1
        second = (Prl(SPRM_TDEFTABLE, bytes(operand)),)
    doc, sink = _document([(("A", "", "X"), first), (lower, second)], overrides)
    table = _table(doc)
    assert [len(row.cells) for row in table.rows] == [3, 3]
    assert all(c.col_span is None and c.row_span is None for row in table.rows for c in row.cells)
    assert [item.code for item in sink.list] == ["doc-table-merge-unsupported"]
    if case == "content":
        block = table.rows[1].cells[0].blocks[0]
        assert isinstance(block, Paragraph)
        assert "".join(run.text for run in block.runs) == "kept"
        placed = next(
            b.table
            for page in create_layout_engine().layout(doc).pages
            for b in page.blocks
            if b.table is not None
        )
        assert [len(row.cells) for row in placed.rows] == [3, 3]
        assert "kept" in "".join(node.text or "" for node in _xml(doc).iter(f"{_W}t"))


def test_doc_rectangular_merge_complete_synthetic_container() -> None:
    data = bytearray(_synthetic_doc())
    word = 512 * 3
    table = word + 4096
    text = b"A\x07X\x07\x07\x07Y\x07\x07after\r"
    data[word + 1024 : word + 1024 + len(text)] = text
    struct.pack_into("<i", data, word + 0x24 + 3 * 4, len(text))
    struct.pack_into("<I", data, table + 9, len(text))
    struct.pack_into("<I", data, table + 25, 1024 + len(text))
    struct.pack_into("<I", data, table + 37, 1024 + len(text))
    page = word + 1536
    struct.pack_into("<6I", data, page, 1024, 1028, 1029, 1032, 1033, 1024 + len(text))
    data[page + 24 : page + 24 + 65] = bytes(65)
    data[page + 24 + 13] = 100
    data[page + 24 + 39] = 150
    for offset, flags in ((200, (0x60, 0)), (300, (0x20, 0))):
        group = struct.pack("<HHB", 0, SPRM_PFTTP, 1)
        group += struct.pack("<H", SPRM_TDEFTABLE) + _definition(flags)
        assert len(group) % 2 == 0
        data[page + offset : page + offset + 2] = bytes((0, len(group) // 2))
        data[page + offset + 2 : page + offset + 2 + len(group)] = group
    data[page + 511] = 5
    result = run_import(bytes(data))
    assert not result.warnings
    table_block = _table(result.doc)
    assert table_block.rows[0].cells[0].row_span == 2
    assert [len(row.cells) for row in table_block.rows] == [2, 1]
