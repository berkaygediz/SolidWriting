# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Warnings for inline objects the binary DOC picture importer cannot decode."""

import struct

import pytest

from solidwriting.formats.doc.fkp import ChpxRun
from solidwriting.formats.doc.importer import _collect_pictures, _FcLookup, _PieceLookup
from solidwriting.formats.doc.piece import Piece
from solidwriting.formats.doc.sprm import SPRM_CPICLOCATION, Prl


def test_doc_unsupported_inline_picture_warns() -> None:
    records = (Prl(SPRM_CPICLOCATION, struct.pack("<i", 0)),)
    chpx = _FcLookup((ChpxRun(0, 1, records),))
    pieces = _PieceLookup((Piece(0, 1, 0, True),))
    warnings: list[tuple[str, str]] = []
    pictures = _collect_pictures(
        "\x01", bytearray(1), chpx, pieces, b"\x08\x00\x00\x00abcd",
        lambda code, message: warnings.append((code, message)),
    )
    assert pictures == {}
    assert [code for code, _ in warnings] == ["doc-inline-object-skipped"]


def test_doc_inline_picture_truncated_offset_warns_without_crashing() -> None:
    records = (Prl(SPRM_CPICLOCATION, struct.pack("<i", 1)),)
    chpx = _FcLookup((ChpxRun(0, 1, records),))
    pieces = _PieceLookup((Piece(0, 1, 0, True),))
    warnings: list[tuple[str, str]] = []
    pictures = _collect_pictures(
        "\x01", bytearray(1), chpx, pieces, b"abc",
        lambda code, message: warnings.append((code, message)),
    )
    assert pictures == {}
    assert [code for code, _ in warnings] == ["doc-inline-object-skipped"]


def test_doc_inline_picture_missing_data_stream_warns() -> None:
    records = (Prl(SPRM_CPICLOCATION, struct.pack("<i", 0)),)
    chpx = _FcLookup((ChpxRun(0, 1, records),))
    pieces = _PieceLookup((Piece(0, 1, 0, True),))
    warnings: list[tuple[str, str]] = []
    pictures = _collect_pictures(
        "\x01", bytearray(1), chpx, pieces, None,
        lambda code, message: warnings.append((code, message)),
    )
    assert pictures == {}
    assert [code for code, _ in warnings] == ["doc-inline-object-skipped"]


def test_doc_inline_picture_missing_location_warns() -> None:
    records = (Prl(SPRM_CPICLOCATION, b"\x00"),)
    chpx = _FcLookup((ChpxRun(0, 1, records),))
    pieces = _PieceLookup((Piece(0, 1, 0, True),))
    warnings: list[tuple[str, str]] = []
    pictures = _collect_pictures(
        "\x01", bytearray(1), chpx, pieces, b"data",
        lambda code, message: warnings.append((code, message)),
    )
    assert pictures == {}
    assert [code for code, _ in warnings] == ["doc-inline-object-skipped"]


@pytest.mark.parametrize("length", (0, 4, 9999))
def test_doc_inline_picture_invalid_record_length_is_not_decoded(length: int) -> None:
    records = (Prl(SPRM_CPICLOCATION, struct.pack("<i", 0)),)
    chpx = _FcLookup((ChpxRun(0, 1, records),))
    pieces = _PieceLookup((Piece(0, 1, 0, True),))
    # A plausible PNG in a later record must not be attached to this object.
    png_header = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + struct.pack(">II", 3, 4)
    warnings: list[tuple[str, str]] = []
    pictures = _collect_pictures(
        "\x01",
        bytearray(1),
        chpx,
        pieces,
        struct.pack("<I", length) + b"junk" + png_header,
        lambda code, message: warnings.append((code, message)),
    )
    assert pictures == {}
    assert [code for code, _ in warnings] == ["doc-inline-object-skipped"]
