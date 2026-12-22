# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Annotation (comment) story extraction for Word 97+ (.doc) documents."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from solidwriting.formats.doc.errors import DocError
from solidwriting.formats.doc.fib import (
    PAIR_ATRD_EXTRA,
    PAIR_GRP_XST_ATN_OWNERS,
    PAIR_PLCFAND_REF,
    PAIR_PLCFAND_TXT,
    Fib,
)
from solidwriting.formats.doc.footnotes import footnote_bodies

__all__ = [
    "CommentRef",
    "comment_bodies",
    "dttm_to_iso",
    "read_atrd_extra",
    "read_author_names",
    "read_plcfand_ref",
    "read_plcfand_txt",
]


@dataclass(frozen=True)
class CommentRef:
    """One PlcfandRef entry: where the marker sits and who wrote it."""

    cp: int  # main-story CP of the 0x0005 reference
    initials: str | None
    ibst: int  # index into GrpXstAtnOwners (author names)


def _lpx_string(buf: bytes, off: int) -> str | None:
    """LPXCharBuffer9: u16 cch (<=9) + 9 x UTF-16LE slots (20B)."""
    cch = struct.unpack_from("<H", buf, off)[0]
    if cch > 9:
        return None
    return buf[off + 2 : off + 2 + 2 * cch].decode("utf-16-le", errors="replace") or None


def read_plcfand_ref(table_stream: bytes, fib: Fib) -> tuple[CommentRef, ...]:
    """Comment references (main-story marker CPs + ATRDPre10 metadata).

    Empty when the file has no comment story or no comments at all
    (``n = 0`` gives ``lcb = 4``, just the sentinel CP).
    """
    pair = fib.pair(PAIR_PLCFAND_REF)
    if pair is None or fib.ccp_atn <= 0:
        return ()
    fc, lcb = pair
    if lcb < 4 or (lcb - 4) % 34:
        raise DocError("PlcfandRef is not an aCP + ATRDPre10 PLC.")
    if fc + lcb > len(table_stream):
        raise DocError("PlcfandRef runs past the table stream.")
    n = (lcb - 4) // 34
    cps = struct.unpack_from(f"<{n + 1}I", table_stream, fc)
    refs: list[CommentRef] = []
    base = fc + 4 * (n + 1)
    for i in range(n):
        off = base + 30 * i
        refs.append(
            CommentRef(
                cp=cps[i],
                initials=_lpx_string(table_stream, off),
                ibst=struct.unpack_from("<H", table_stream, off + 20)[0],
            )
        )
    return tuple(refs)


def comment_bodies(cps: tuple[int, ...]) -> tuple[tuple[int, int], ...]:
    """Body intervals of a PlcfandTxt CP list (story-local CPs).

    Same rule as footnotes: the last two CPs (final body end + separator
    tail) drop, everything before is one comment body.
    """
    return footnote_bodies(cps)


def read_plcfand_txt(table_stream: bytes, fib: Fib) -> tuple[int, ...]:
    """The raw PlcfandTxt CP array (pair 5); ``()`` without a comment story."""
    pair = fib.pair(PAIR_PLCFAND_TXT)
    if pair is None or fib.ccp_atn <= 0:
        return ()
    fc, lcb = pair
    if lcb < 8 or lcb % 4:
        raise DocError("PlcfandTxt length is not a CP array.")
    if fc + lcb > len(table_stream):
        raise DocError("PlcfandTxt runs past the table stream.")
    count = lcb // 4
    return struct.unpack_from(f"<{count}I", table_stream, fc)


def read_author_names(table_stream: bytes, fib: Fib) -> tuple[str, ...]:
    """Comment author names (GrpXstAtnOwners XST array, pair 36)."""
    pair = fib.pair(PAIR_GRP_XST_ATN_OWNERS)
    if pair is None:
        return ()
    fc, lcb = pair
    if lcb == 0:
        return ()
    if fc + lcb > len(table_stream):
        raise DocError("GrpXstAtnOwners runs past the table stream.")
    names: list[str] = []
    off = fc
    end = fc + lcb
    while off + 2 <= end:
        cch = struct.unpack_from("<H", table_stream, off)[0]
        off += 2
        if off + 2 * cch > end:
            raise DocError("Truncated XST in GrpXstAtnOwners.")
        names.append(table_stream[off : off + 2 * cch].decode("utf-16-le", errors="replace"))
        off += 2 * cch
    return tuple(names)


def read_atrd_extra(table_stream: bytes, fib: Fib) -> tuple[int, ...]:
    """Raw ATRDPost10 ``dttm`` stamps, one per comment (AtrdExtra, pair 112).

    ``()`` when the pair is absent (93-pair Word97 natives) or empty -
    those files simply import without dates.
    """
    pair = fib.pair(PAIR_ATRD_EXTRA)
    if pair is None:
        return ()
    fc, lcb = pair
    if lcb < 18:
        return ()
    if lcb % 18:
        raise DocError("AtrdExtra length is not a multiple of ATRDPost10.")
    if fc + lcb > len(table_stream):
        raise DocError("AtrdExtra runs past the table stream.")
    n = lcb // 18
    return tuple(struct.unpack_from("<I", table_stream, fc + 18 * i)[0] for i in range(n))


def dttm_to_iso(raw: int) -> str | None:
    """MS-DOC DTTM (2.9.65) -> W3CDTF stamp, or ``None`` when absent.

    Out-of-range fields (the marker-shaped 0x0001FFFF of an unrelated
    18-byte slot decodes to 31:63) reject like dom/mon == 0 does.
    """
    mint = raw & 0x3F
    hr = (raw >> 6) & 0x1F
    dom = (raw >> 11) & 0x1F
    mon = (raw >> 16) & 0x0F
    yr = ((raw >> 20) & 0x1FF) + 1900
    if dom == 0 or mon == 0 or dom > 31 or mon > 12 or hr > 23 or mint > 59:
        return None
    return f"{yr:04d}-{mon:02d}-{dom:02d}T{hr:02d}:{mint:02d}:00Z"
