# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic conservative binary DOC merge spans."""

import io
import struct
import zipfile
from types import SimpleNamespace
from xml.etree import ElementTree

import pytest
from test_doc_merge_modifiers import _definition, _prls
from test_doc_row_terminator import _synthetic_doc
from unified_libs.cfb.cfb import CfbFile

from solidwriting.formats.doc.fib import parse_fib
from solidwriting.formats.doc.fkp import PapxRun
from solidwriting.formats.doc.importer import _assemble, _FcLookup, _Mint, _PieceLookup, _walk_marks
from solidwriting.formats.doc.piece import Piece, read_pieces
from solidwriting.formats.doc.sprm import SPRM_PFTTP, SPRM_TDEFTABLE, SPRM_TMERGE, Prl
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import WarningSink
from solidwriting.formats.export_pipeline import run_export
from solidwriting.layout.engine import create_layout_engine
from solidwriting.model.document import Document, PageMargins, Paragraph, SectionProps, TableBlock
from solidwriting.model.table_grid import build_table_grid


def _import_row(
    text: str,
    prls: tuple[Prl, ...],
    *,
    extra_props: dict[int, tuple[Prl, ...]] | None = None,
    prm: int = 0,
) -> tuple[Document, WarningSink]:
    row_end = text.rindex("\x07")
    props = dict(extra_props or {})
    props[row_end] = (Prl(SPRM_PFTTP, b"\x01"),) + prls
    papx = _FcLookup(tuple(PapxRun(cp, cp + 1, 0, p) for cp, p in sorted(props.items())))
    pieces = _PieceLookup((Piece(0, len(text), 0, True, prm),))
    hidden = bytearray(len(text))
    marks = _walk_marks(text, pieces, papx, SimpleNamespace(ccp_text=len(text)), hidden)
    sink = WarningSink()
    blocks = _assemble(
        text, pieces, marks, _FcLookup(()), papx, (), _Mint(), hidden, {}, (), (), None,
        warn=sink.add,
    )
    section = SectionProps(816, 1056, PageMargins(96, 96, 96, 96))
    return Document(section, tuple(blocks)), sink


@pytest.mark.parametrize(
    "prls",
    [
        (Prl(SPRM_TDEFTABLE, _definition((2, 1))),),
        _prls((SPRM_TMERGE, b"\x00\x02"), flags=(0, 0)),
    ],
)
def test_doc_safe_merge_horizontal_layout_export(prls: tuple[Prl, ...]) -> None:
    doc, sink = _import_row("A\x07\x07\x07after\r", prls)
    assert not sink.list
    table = doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert len(table.rows[0].cells) == 1
    cell = table.rows[0].cells[0]
    assert cell.col_span == 2 and cell.row_span is None
    grid = build_table_grid(table)
    assert grid.cols == 2 and grid.slots[0][0] == grid.slots[0][1]
    tree = create_layout_engine().layout(doc)
    placed = next(b.table for page in tree.pages for b in page.blocks if b.table is not None)
    assert len(placed.rows[0].cells) == 1
    assert placed.rows[0].cells[0].width == pytest.approx(sum(placed.col_widths))
    assert create_layout_engine().layout(doc) == tree
    result = run_export(doc, "docx")
    with zipfile.ZipFile(io.BytesIO(result.bytes)) as archive:
        xml = archive.read("word/document.xml").decode()
    assert 'w:gridSpan w:val="2"' in xml
    root = ElementTree.fromstring(xml)
    texts = root.findall(".//{http://schemas.openxmlformats.org/wordprocessingml/2006/main}t")
    assert "".join(node.text or "" for node in texts) == "Aafter"


@pytest.mark.parametrize(
    ("text", "flags", "extra_props", "prm"),
    [
        ("A\x07B\x07\x07after\r", (2, 1), None, 0),
        ("A\x07\x07\x07after\r", (2, 0x81), None, 0),
        ("A\x07\x07\x07after\r", (2, 1), {2: (Prl(0x2411, b"\x01"),)}, 0),
        ("A\x07\x07\x07after\r", (2, 1), None, 2),
        ("A\x07\x07\x07after\r", (0x62, 0x21), None, 0),
    ],
)
def test_doc_safe_merge_rejects_content_and_metadata(
    text: str, flags: tuple[int, ...], extra_props: dict[int, tuple[Prl, ...]] | None, prm: int
) -> None:
    doc, sink = _import_row(
        text, (Prl(SPRM_TDEFTABLE, _definition(flags)),), extra_props=extra_props, prm=prm
    )
    table = doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert len(table.rows[0].cells) == 2
    assert all(cell.col_span is None for cell in table.rows[0].cells)
    if "B" in text:
        block = table.rows[0].cells[1].blocks[0]
        assert isinstance(block, Paragraph) and "".join(run.text for run in block.runs) == "B"
    assert [item.code for item in sink.list] == ["doc-table-merge-unsupported"]


def test_doc_safe_merge_multirow_horizontal() -> None:
    prls = (Prl(SPRM_TDEFTABLE, _definition((2, 1))),)
    doc, sink = _import_row(
        "A\x07\x07\x07B\x07\x07\x07after\r",
        prls,
        extra_props={3: (Prl(SPRM_PFTTP, b"\x01"),) + prls},
    )
    table = doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert [len(row.cells) for row in table.rows] == [1, 1]
    assert [row.cells[0].col_span for row in table.rows] == [2, 2]
    assert not sink.list


def test_doc_safe_merge_piece_modifier_is_retained_from_binary() -> None:
    data = bytearray(_synthetic_doc())
    # The synthetic CFB has its table stream after the 4096-byte WordDocument.
    table_offset = 512 * 3 + 4096
    data[table_offset + 19 : table_offset + 21] = b"\x02\x00"
    cfb = CfbFile(bytes(data))
    word, table = cfb.read("WordDocument"), cfb.read("0Table")
    assert word is not None and table is not None
    assert read_pieces(table, parse_fib(word))[0].prm == 2


def test_doc_safe_merge_complete_synthetic_container() -> None:
    data = bytearray(_synthetic_doc())
    word = 512 * 3
    table = word + 4096
    text = b"A\x07\x07\x07after\r"
    data[word + 1024 : word + 1024 + len(text)] = text
    struct.pack_into("<i", data, word + 0x24 + 3 * 4, len(text))
    struct.pack_into("<I", data, table + 9, len(text))
    struct.pack_into("<I", data, table + 21 + 4, 1024 + len(text))
    struct.pack_into("<I", data, table + 33 + 4, 1024 + len(text))
    papx = word + 1536
    struct.pack_into("<4I", data, papx, 1024, 1027, 1028, 1024 + len(text))
    struct.pack_into("<H", data, papx + 218, 2)
    struct.pack_into("<H", data, papx + 238, 1)
    result = run_import(bytes(data))
    assert not result.warnings
    block = result.doc.blocks[0]
    assert isinstance(block, TableBlock)
    assert len(block.rows[0].cells) == 1 and block.rows[0].cells[0].col_span == 2
