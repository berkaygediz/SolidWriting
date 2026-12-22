# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic legacy table merge warnings."""

import struct
from pathlib import Path
from types import SimpleNamespace

import pytest

from solidwriting.formats.doc.fkp import PapxRun
from solidwriting.formats.doc.importer import _assemble, _FcLookup, _Mint, _PieceLookup, _walk_marks
from solidwriting.formats.doc.piece import Piece
from solidwriting.formats.doc.sprm import SPRM_PFTTP, SPRM_TDEFTABLE, Prl
from solidwriting.formats.docx import pipeline
from solidwriting.formats.docx.types import WarningSink
from solidwriting.model.document import Document, PageMargins, SectionProps, TableBlock
from solidwriting.ui.main_window import EditorApp


def _operand(flags: int) -> bytes:
    body = b"\x02" + struct.pack("<3h", 0, 1000, 2000)
    body += struct.pack("<HH", flags, 1000) + bytes(16)
    body += struct.pack("<HH", 0, 1000) + bytes(16)
    return struct.pack("<H", len(body)) + body


def _assemble_binary(operand: bytes, warn: object) -> list:
    text = "A\x07B\x07\r"
    piece = _PieceLookup((Piece(0, len(text), 0, True),))
    papx = _FcLookup((
        PapxRun(3, 4, 0, (Prl(SPRM_PFTTP, b"\x01"), Prl(SPRM_TDEFTABLE, operand))),
    ))
    chpx = _FcLookup(())
    hidden = bytearray(len(text))
    marks = _walk_marks(text, piece, papx, SimpleNamespace(ccp_text=len(text)), hidden)
    return _assemble(text, piece, marks, chpx, papx, (), _Mint(), hidden, {}, (), (), None,
                     warn=warn)


@pytest.mark.parametrize("flags", [1, 2, 0x20, 0x40, 0x63])
def test_doc_merge_binary_warning(flags: int) -> None:
    sink = WarningSink()
    blocks = _assemble_binary(_operand(flags), sink.add)
    table = next(block for block in blocks if isinstance(block, TableBlock))
    assert len(table.rows[0].cells) == 2
    assert all(cell.col_span is None and cell.row_span is None for cell in table.rows[0].cells)
    assert [warning.code for warning in sink.list] == ["doc-table-merge-unsupported"]
    assert "not preserved" in sink.list[0].message


@pytest.mark.parametrize("operand", [_operand(0), _operand(4), _operand(1)[:-1], b"\x00\x00"])
def test_doc_merge_binary_no_detectable_flags(operand: bytes) -> None:
    sink = WarningSink()
    _assemble_binary(operand, sink.add)
    assert not sink.list


def test_doc_merge_result_warning(monkeypatch: pytest.MonkeyPatch) -> None:
    def load(data: bytes, add_media: object = None, warn: object = None) -> Document:
        blocks = _assemble_binary(data, warn)
        _assemble_binary(data, warn)
        return Document(SectionProps(816, 1056, PageMargins(96, 96, 96, 96)), tuple(blocks))

    monkeypatch.setattr(pipeline, "load_document", load)
    result = pipeline._run_doc_import(_operand(1), lambda *_: None, WarningSink(), None, [])
    assert [warning.code for warning in result.warnings] == ["doc-table-merge-unsupported"]


def test_doc_merge_warning_status() -> None:
    class Shell:
        _save_path = None
        status = ""

        def replace_document(self, doc: object) -> None:
            pass

        def set_doc_title(self, name: str) -> None:
            pass

        def flash_status(self, message: str, *, ms: int = 4000) -> None:
            self.status = message
            assert ms == 12000

    shell = Shell()
    warning = SimpleNamespace(code="doc-table-merge-unsupported", message="Merge not preserved.")
    result = SimpleNamespace(media=(), doc=SimpleNamespace(blocks=()), warnings=(warning,))
    EditorApp._install_import_result(shell, result, Path("synthetic.doc"))
    assert shell.status.startswith("Merge not preserved.")
