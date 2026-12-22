# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic legacy table merge property modifiers."""

import struct
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_doc_row_terminator import _synthetic_doc

from solidwriting.formats.doc.fkp import PapxRun
from solidwriting.formats.doc.importer import _assemble, _FcLookup, _Mint, _PieceLookup, _walk_marks
from solidwriting.formats.doc.piece import Piece
from solidwriting.formats.doc.sprm import (
    SPRM_PFTTP,
    SPRM_TDEFTABLE,
    SPRM_TMERGE,
    SPRM_TSPLIT,
    SPRM_TVERTMERGE,
    Prl,
    parse_grpprl,
)
from solidwriting.formats.doc.tap import effective_table_definition
from solidwriting.formats.docx.pipeline import run_import
from solidwriting.formats.docx.types import WarningSink
from solidwriting.model.document import Paragraph, TableBlock
from solidwriting.ui.main_window import EditorApp


def _definition(flags: tuple[int, ...] = (0, 0, 0)) -> bytes:
    count = len(flags)
    body = bytes([count]) + struct.pack(f"<{count + 1}h", *(i * 1000 for i in range(count + 1)))
    body += b"".join(struct.pack("<HH", value, 1000) + bytes(16) for value in flags)
    return struct.pack("<H", len(body) + 1) + body


def _prls(*modifiers: tuple[int, bytes], flags: tuple[int, ...] = (0, 0, 0)) -> tuple[Prl, ...]:
    data = struct.pack("<H", SPRM_TDEFTABLE) + _definition(flags)
    data += b"".join(struct.pack("<H", code) + operand for code, operand in modifiers)
    return parse_grpprl(data)


def _values(prls: tuple[Prl, ...]) -> tuple[list[int], list[int], bool]:
    tap, uncertain = effective_table_definition(prls)
    assert tap is not None
    horizontal = [int(c.f_first_merged) + 2 * int(c.f_merged) for c in tap.tc80s]
    vertical = [int(c.f_vert_merge) + 2 * int(c.f_vert_restart) for c in tap.tc80s]
    return horizontal, vertical, uncertain


def test_doc_merge_modifiers_horizontal_order_and_partial_split() -> None:
    merge = (SPRM_TMERGE, b"\x00\x03")
    split = (SPRM_TSPLIT, b"\x01\x02")
    assert _values(_prls(merge, split)) == ([2, 0, 1], [0, 0, 0], True)
    assert _values(_prls(split, merge)) == ([2, 1, 1], [0, 0, 0], False)
    assert _values(_prls(merge, (SPRM_TSPLIT, b"\x00\x03"))) == ([0, 0, 0], [0, 0, 0], False)
    assert _values(_prls((SPRM_TMERGE, b"\x01\x01"))) == ([0, 0, 0], [0, 0, 0], False)


@pytest.mark.parametrize("value", [0, 1, 3])
def test_doc_merge_modifiers_vertical_values_and_order(value: int) -> None:
    prls = _prls(
        (SPRM_TVERTMERGE, bytes([2, 1, 3])),
        (SPRM_TVERTMERGE, bytes([2, 1, value])),
        flags=(2, 0x20, 0x60),
    )
    assert _values(prls) == ([2, 0, 0], [0, value, 3], False)


@pytest.mark.parametrize(
    "modifier",
    [
        (SPRM_TMERGE, b"\x03\x03"),
        (SPRM_TMERGE, b"\x02\x01"),
        (SPRM_TSPLIT, b"\x00\x04"),
        (SPRM_TVERTMERGE, b"\x02\x03\x01"),
        (SPRM_TVERTMERGE, b"\x02\x00\x02"),
        (SPRM_TVERTMERGE, b"\x01\x00"),
    ],
)
def test_doc_merge_modifiers_invalid_bounds_are_uncertain(modifier: tuple[int, bytes]) -> None:
    assert _values(_prls(modifier, flags=(2, 1, 0))) == ([2, 1, 0], [0, 0, 0], True)


def test_doc_merge_modifiers_missing_definition_and_redefinition() -> None:
    merge = Prl(SPRM_TMERGE, b"\x00\x02")
    assert effective_table_definition((merge,)) == (None, True)
    malformed = Prl(SPRM_TDEFTABLE, b"\x03\x00\x02\x00")
    assert effective_table_definition((malformed, merge)) == (None, True)
    prls = _prls((SPRM_TMERGE, b"\x00\x03")) + (Prl(SPRM_TDEFTABLE, _definition()),)
    assert _values(prls) == ([0, 0, 0], [0, 0, 0], False)
    assert effective_table_definition(_prls(flags=(2, 1, 0)) + (malformed,)) == (None, True)


def test_doc_merge_modifiers_unhandled_structure_is_uncertain() -> None:
    insert = Prl(0x7621, b"\x00\x01\x00")
    merge = Prl(SPRM_TMERGE, b"\x00\x02")
    assert _values((Prl(SPRM_TDEFTABLE, _definition()), insert, merge))[2]


@pytest.mark.parametrize(
    ("modifiers", "warning"),
    [
        (((SPRM_TMERGE, b"\x00\x03"),), "doc-table-merge-unsupported"),
        (((SPRM_TVERTMERGE, b"\x02\x01\x03"),), "doc-table-merge-unsupported"),
        (((SPRM_TMERGE, b"\x00\x03"), (SPRM_TSPLIT, b"\x00\x03")), None),
        (((SPRM_TMERGE, b"\x00\x04"),), "doc-table-merge-uncertain"),
    ],
)
def test_doc_merge_modifiers_warning_preserves_cells(
    modifiers: tuple[tuple[int, bytes], ...], warning: str | None
) -> None:
    text = "A\x07B\x07C\x07\x07after\r"
    row_end = 6
    row_prls = (Prl(SPRM_PFTTP, b"\x01"),) + _prls(*modifiers)
    pieces = _PieceLookup((Piece(0, len(text), 0, True),))
    papx = _FcLookup((PapxRun(row_end, row_end + 1, 0, row_prls),))
    hidden = bytearray(len(text))
    marks = _walk_marks(text, pieces, papx, SimpleNamespace(ccp_text=len(text)), hidden)
    sink = WarningSink()
    blocks = _assemble(
        text, pieces, marks, _FcLookup(()), papx, (), _Mint(), hidden, {}, (), (), None,
        warn=sink.add,
    )
    assert isinstance(blocks[0], TableBlock)
    cells = blocks[0].rows[0].cells
    assert len(cells) == 3
    assert all(cell.col_span is None and cell.row_span is None for cell in cells)
    assert [
        "".join(
            run.text
            for block in cell.blocks
            if isinstance(block, Paragraph)
            for run in block.runs
        )
        for cell in cells
    ] == ["A", "B", "C"]
    assert [item.code for item in sink.list] == ([warning] if warning else [])


def test_doc_merge_modifiers_uncertain_warning_in_open_status() -> None:
    class Shell:
        _save_path = None
        status = ""

        def replace_document(self, doc: object) -> None:
            pass

        def set_doc_title(self, name: str) -> None:
            pass

        def flash_status(self, message: str, *, ms: int = 4000) -> None:
            assert ms == 12000
            self.status = message

    warning = SimpleNamespace(code="doc-table-merge-uncertain", message="Could not interpret.")
    result = SimpleNamespace(media=(), doc=SimpleNamespace(blocks=()), warnings=(warning,))
    shell = Shell()
    EditorApp._install_import_result(shell, result, Path("synthetic.doc"))
    assert shell.status.startswith("Could not interpret.")


def test_doc_merge_modifiers_complete_synthetic_container() -> None:
    data = bytearray(_synthetic_doc())
    record = 512 * 6 + 200
    length = data[record + 1] * 2
    group = bytes(data[record + 2 : record + 2 + length])
    group += struct.pack("<H", SPRM_TMERGE) + b"\x00\x02"
    data[record + 1] = len(group) // 2
    data[record + 2 : record + 2 + len(group)] = group
    result = run_import(bytes(data))
    assert [warning.code for warning in result.warnings] == ["doc-table-merge-unsupported"]
    table = result.doc.blocks[0]
    assert isinstance(table, TableBlock)
    assert len(table.rows[0].cells) == 2
    assert [
        "".join(
            run.text
            for block in cell.blocks
            if isinstance(block, Paragraph)
            for run in block.runs
        )
        for cell in table.rows[0].cells
    ] == ["A", "B"]
