# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Footnote and endnote story extraction for Word 97+ (.doc) documents."""

from __future__ import annotations

import struct

from solidwriting.formats.doc.errors import DocError
from solidwriting.formats.doc.fib import (
    PAIR_PLCF_FND_TXT,
    PAIR_PLCFEND_REF,
    PAIR_PLCFEND_TXT,
    Fib,
)

__all__ = [
    "footnote_bodies",
    "read_plcfend_ref",
    "read_plcfend_txt",
    "read_plcffnd_txt",
]


def read_plcffnd_txt(table_stream: bytes, fib: Fib) -> tuple[int, ...]:
    """The PlcffndTxt CP array (footnote-story-local CPs), in file order.

    Empty (``()``) when the pair is absent or the document has no footnote
    story. The array keeps every CP - separator slots included - so
    :func:`footnote_bodies` can index the body intervals against it.
    """
    pair = fib.pair(PAIR_PLCF_FND_TXT)
    if pair is None or fib.ccp_ftn <= 0:
        return ()
    fc, lcb = pair
    if lcb < 8 or lcb % 4:
        raise DocError("PlcffndTxt length is not a CP array.")
    count = lcb // 4
    if fc + lcb > len(table_stream):
        raise DocError("PlcffndTxt runs past the table stream.")
    return struct.unpack_from(f"<{count}I", table_stream, fc)


def footnote_bodies(cps: tuple[int, ...]) -> tuple[tuple[int, int], ...]:
    """The footnote-body intervals (the trailing separator interval dropped).

    ``cps`` is the raw PlcffndTxt CP array; ``n + 2`` CPs yield ``n + 1``
    intervals and the last one is the separator paragraph (MS-DOC 2.5.7;
    probe-verified). Returns ``()`` for a degenerate array.
    """
    if len(cps) < 2:
        return ()
    return tuple((cps[i], cps[i + 1]) for i in range(len(cps) - 2))


def read_plcfend_txt(table_stream: bytes, fib: Fib) -> tuple[int, ...]:
    """The PlcfendTxt CP array (endnote-story-local CPs), in file order.

    Same PLC shape as :func:`read_plcffnd_txt` - ``n + 2`` CPs covering
    ``n`` bodies plus the trailing separator (MS-DOC 2.5.x gives the
    endnote tables the same layout as their footnote twins). Empty when
    the pair is absent or the document has no endnote story.
    """
    pair = fib.pair(PAIR_PLCFEND_TXT)
    if pair is None or fib.ccp_edn <= 0:
        return ()
    fc, lcb = pair
    if lcb < 8 or lcb % 4:
        raise DocError("PlcfendTxt length is not a CP array.")
    count = lcb // 4
    if fc + lcb > len(table_stream):
        raise DocError("PlcfendTxt runs past the table stream.")
    return struct.unpack_from(f"<{count}I", table_stream, fc)


def read_plcfend_ref(table_stream: bytes, fib: Fib) -> tuple[int, ...]:
    """The PlcfendRef main-story reference CPs, in document order.

    Layout mirrors PlcffndRef (MS-DOC): ``(n + 1)`` CPs followed by ``n``
    ``aEndIdx`` uint16s (``lcb = 6n + 4``); the first ``n`` CPs - each a
    ``\\\\x02`` endnote reference below ``ccpText`` - are returned, the
    trailing sentinel CP is dropped. An endnote and a footnote reference
    share the ``\\\\x02`` mark, so the importer partitions the two kinds by
    these CPs (absent pair -> everything stays a footnote, corpus parity).
    Empty when the pair is absent or the document has no endnote story.
    """
    pair = fib.pair(PAIR_PLCFEND_REF)
    if pair is None or fib.ccp_edn <= 0:
        return ()
    fc, lcb = pair
    if lcb < 4 or (lcb - 4) % 6:
        raise DocError("PlcfendRef is not an aCP + aEndIdx PLC.")
    n = (lcb - 4) // 6
    if fc + lcb > len(table_stream):
        raise DocError("PlcfendRef runs past the table stream.")
    cps = struct.unpack_from(f"<{n + 1}I", table_stream, fc)
    return cps[:n]
