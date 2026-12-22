# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""SttbfFfn (font name table) reader for Word 97+ documents."""

from __future__ import annotations

import struct

from solidwriting.formats.doc.errors import DocError
from solidwriting.formats.doc.fib import PAIR_STTB_FFN, Fib

__all__ = ["read_font_names"]

#: Byte offset of the null-terminated UTF-16LE font name inside an FFN
#: entry (probe-verified across corpus files).
_FFN_NAME_OFFSET = 40


def read_font_names(table_stream: bytes, fib: Fib) -> tuple[str, ...]:
    """Font typeface names in table-index order (``sprmCRgFtc0`` index).

    Missing / truncated table returns an empty tuple (v1 degrades to the
    model's default font family rather than failing the import).
    """
    pair = fib.pair(PAIR_STTB_FFN)
    if pair is None:
        return ()
    fc, lcb = pair
    if fc + lcb > len(table_stream):
        raise DocError("The font table (SttbfFfn) runs past the Table stream.")
    blob = table_stream[fc : fc + lcb]
    if len(blob) < 4:
        return ()
    (count,) = struct.unpack_from("<I", blob, 0)
    names: list[str] = []
    pos = 4
    for _ in range(count):
        if pos >= len(blob):
            break
        cb_frpi = blob[pos]
        name_off = pos + _FFN_NAME_OFFSET
        name = ""
        if name_off < len(blob):
            end = name_off
            while end + 1 < len(blob):
                (ch,) = struct.unpack_from("<H", blob, end)
                if ch == 0:
                    break
                end += 2
            name = blob[name_off:end].decode("utf-16-le", errors="replace")
        names.append(name)
        pos += cb_frpi + 1
    return tuple(names)
