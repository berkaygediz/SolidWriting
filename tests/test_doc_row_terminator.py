# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic Word binary row terminators and cell assembly."""

import struct
from types import SimpleNamespace

import pytest

from solidwriting.formats.doc.fkp import PapxRun
from solidwriting.formats.doc.importer import _assemble, _FcLookup, _Mint, _PieceLookup, _walk_marks
from solidwriting.formats.doc.piece import Piece
from solidwriting.formats.doc.sprm import (
    SPRM_PFINTABLE,
    SPRM_PFTTP,
    SPRM_TDEFTABLE,
    Prl,
    parse_grpprl,
)
from solidwriting.formats.doc.tap import parse_tdef_table
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.model.document import Paragraph, TableBlock


def _definition(flags: tuple[int, ...] = (0, 0)) -> bytes:
    count = len(flags)
    body = bytes([count]) + struct.pack(f"<{count + 1}h", *(1000 * i for i in range(count + 1)))
    body += b"".join(struct.pack("<HH", flag, 1000) + bytes(16) for flag in flags)
    return struct.pack("<H", len(body) + 1) + body


def _row_prls(operand: bytes | None) -> tuple[Prl, ...]:
    raw = struct.pack("<HB", SPRM_PFTTP, 1)
    if operand is not None:
        raw += struct.pack("<H", SPRM_TDEFTABLE) + operand
    return parse_grpprl(raw)


def _blocks(text: str, props: dict[int, tuple[Prl, ...]]) -> list:
    pieces = _PieceLookup((Piece(0, len(text), 0, True),))
    papx = _FcLookup(tuple(PapxRun(cp, cp + 1, 0, prls) for cp, prls in sorted(props.items())))
    hidden = bytearray(len(text))
    marks = _walk_marks(text, pieces, papx, SimpleNamespace(ccp_text=len(text)), hidden)
    return _assemble(
        text, pieces, marks, _FcLookup(()), papx, (), _Mint(), hidden, {}, (), (), None
    )


def _text(block: Paragraph) -> str:
    return "".join(run.text for run in block.runs)


@pytest.mark.parametrize(
    "operand", [_definition(), _definition((0,)), None, b"\x03\x00\x02\x00"]
)
def test_doc_row_terminator_preserves_cells_and_boundaries(operand: bytes | None) -> None:
    text = "before\rA\x07\x07\x07B\x07C\x07\x07after\r"
    row_ends = [10, 15]
    blocks = _blocks(text, {cp: _row_prls(operand) for cp in row_ends})
    assert len(blocks) == 3
    assert isinstance(blocks[0], Paragraph) and _text(blocks[0]) == "before"
    assert isinstance(blocks[1], TableBlock)
    rows = blocks[1].rows
    assert [len(row.cells) for row in rows] == [2, 2]
    assert [[_text(cell.blocks[0]) for cell in row.cells] for row in rows] == [
        ["A", ""],
        ["B", "C"],
    ]
    assert isinstance(blocks[2], Paragraph) and _text(blocks[2]) == "after"


@pytest.mark.parametrize("row_mark", ["\x07", "\r"])
def test_doc_row_terminator_preserves_unclosed_content(row_mark: str) -> None:
    text = f"first\rsecond{row_mark}after\r"
    in_table = (Prl(SPRM_PFINTABLE, b"\x01"),)
    blocks = _blocks(text, {5: in_table, 12: _row_prls(None)})
    assert isinstance(blocks[0], TableBlock)
    assert len(blocks[0].rows[0].cells) == 1
    assert [_text(block) for block in blocks[0].rows[0].cells[0].blocks] == ["first", "second"]
    assert isinstance(blocks[1], Paragraph) and _text(blocks[1]) == "after"


def test_doc_row_terminator_paragraph_alternate_keeps_boundary() -> None:
    text = "A\x07B\x07\rafter\r"
    blocks = _blocks(text, {4: _row_prls(_definition())})
    assert isinstance(blocks[0], TableBlock)
    assert [_text(cell.blocks[0]) for cell in blocks[0].rows[0].cells] == ["A", "B"]
    assert isinstance(blocks[1], Paragraph) and _text(blocks[1]) == "after"


def test_doc_row_terminator_separates_tables() -> None:
    text = "A\x07\x07middle\rB\x07\x07end\r"
    blocks = _blocks(text, {2: _row_prls(None), 12: _row_prls(None)})
    assert [type(block) for block in blocks] == [TableBlock, Paragraph, TableBlock, Paragraph]
    assert _text(blocks[1]) == "middle"
    assert _text(blocks[3]) == "end"
    assert [_text(blocks[i].rows[0].cells[0].blocks[0]) for i in (0, 2)] == ["A", "B"]


@pytest.mark.parametrize("value", range(4))
def test_doc_tcgrf_flags_keep_raw_horizontal_bits(value: int) -> None:
    cell = parse_tdef_table(_definition((value,))).tc80s[0]
    assert cell.f_first_merged == bool(value & 1)
    assert cell.f_merged == bool(value & 2)


def _synthetic_doc() -> bytes:
    """Build a small CFB with FIB, piece table, CHPX and PAPX streams."""
    text = b"A\x07B\x07\x07after\r"
    word = bytearray(4096)
    struct.pack_into("<HH", word, 0, 0xA5EC, 0xC1)
    struct.pack_into("<H", word, 0x20, 0)
    struct.pack_into("<H", word, 0x22, 11)
    struct.pack_into("<i", word, 0x24 + 3 * 4, len(text))
    struct.pack_into("<H", word, 0x50, 34)
    word[1024 : 1024 + len(text)] = text

    # One compressed text piece plus one FKP index each for CHPX and PAPX.
    plc = struct.pack("<IIHIH", 0, len(text), 0, 0x40000000 | 2048, 0)
    clx = b"\x02" + struct.pack("<I", len(plc)) + plc
    chpx_bte = struct.pack("<III", 1024, 1024 + len(text), 1)
    papx_bte = struct.pack("<III", 1024, 1024 + len(text), 3)
    table = (clx + chpx_bte + papx_bte).ljust(4096, b"\x00")
    for index, offset, size in (
        (33, 0, len(clx)),
        (12, len(clx), len(chpx_bte)),
        (13, len(clx) + len(chpx_bte), len(papx_bte)),
    ):
        struct.pack_into("<II", word, 0x52 + index * 8, offset, size)

    # Three PAPX ranges isolate the row terminator at byte 1028.
    page = memoryview(word)[1536:2048]
    struct.pack_into("<4I", page, 0, 1024, 1028, 1029, 1024 + len(text))
    page[16 + 13] = 100
    grp = struct.pack("<H", 0) + struct.pack("<HB", SPRM_PFTTP, 1)
    grp += struct.pack("<H", SPRM_TDEFTABLE) + _definition()
    assert len(grp) % 2 == 0
    page[200:202] = bytes((0, len(grp) // 2))
    page[202 : 202 + len(grp)] = grp
    page[511] = 3

    free, end, fat_sector = 0xFFFFFFFF, 0xFFFFFFFE, 0xFFFFFFFD
    header = bytearray(512)
    header[:8] = bytes.fromhex("d0cf11e0a1b11ae1")
    struct.pack_into("<HH", header, 0x1E, 9, 6)
    struct.pack_into("<I", header, 0x2C, 1)
    struct.pack_into("<I", header, 0x30, 1)
    struct.pack_into("<I", header, 0x38, 4096)
    struct.pack_into("<II", header, 0x3C, end, 0)
    struct.pack_into("<II", header, 0x44, end, 0)
    struct.pack_into("<109I", header, 0x4C, 0, *([free] * 108))
    entries = [fat_sector, end, *range(3, 10), end, *range(11, 18), end]
    fat = struct.pack("<128I", *(entries + [free] * (128 - len(entries))))
    directory = bytearray(512)
    for i, (name, kind, start, size) in enumerate(
        (("Root Entry", 5, end, 0), ("WordDocument", 2, 2, 4096), ("0Table", 2, 10, 4096))
    ):
        off = i * 128
        name_bytes = (name + "\0").encode("utf-16le")
        directory[off : off + len(name_bytes)] = name_bytes
        struct.pack_into("<H", directory, off + 0x40, len(name_bytes))
        directory[off + 0x42] = kind
        struct.pack_into("<IQ", directory, off + 0x74, start, size)
    return bytes(header) + fat + bytes(directory) + bytes(word) + table


def test_doc_row_terminator_complete_synthetic_container() -> None:
    result = run_import(_synthetic_doc())
    assert len(result.doc.blocks) == 2
    table, after = result.doc.blocks
    assert isinstance(table, TableBlock)
    assert [_text(cell.blocks[0]) for cell in table.rows[0].cells] == ["A", "B"]
    assert isinstance(after, Paragraph) and _text(after) == "after"
