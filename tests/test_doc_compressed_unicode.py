# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Synthetic Word 97 compressed piece decoding."""

import struct

import pytest

from solidwriting.formats.doc.fib import PAIR_CLX, Fib
from solidwriting.formats.doc.piece import extract_range, extract_text


@pytest.mark.parametrize("lid", [0x0409, 0x041F])
def test_doc_compressed_fixed_unicode_mapping(lid: int) -> None:
    # One piece spans the main and header stories. These bytes distinguish
    # FcCompressed's mapping from both Windows-1252 and Windows-1254.
    word = bytes([0xD0, 0xDD, 0x80, 0x81, 0x82, 0x8E, 0x9F])
    plc = struct.pack("<IIHIH", 0, len(word), 0, 0x40000000, 0)
    clx = b"\x02" + struct.pack("<I", len(plc)) + plc
    fib_data = bytearray((PAIR_CLX + 1) * 8)
    struct.pack_into("<II", fib_data, PAIR_CLX * 8, 0, len(clx))
    fib = Fib(
        nFib=0xC1, lid=lid, f_encrypted=False, f_complex=False,
        table_stream="0Table", ccp_text=4, ccp_ftn=0, ccp_hdd=3,
        reserved3=0, ccp_atn=0, ccp_edn=0, ccp_txbx=0, ccp_hdr_txbx=0,
        _data=bytes(fib_data), _blob_off=0, _pairs=PAIR_CLX + 1,
    )
    assert extract_text(word, clx, fib) == "\u00d0\u00dd\u0080\u0081"
    assert extract_range(word, clx, fib, 4, 7) == "\u201a\u008e\u0178"
