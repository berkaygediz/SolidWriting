# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Berkay Gediz and SolidWriting contributors
"""Text box stories and shape anchors for Word 97+ (.doc) documents."""

from __future__ import annotations

import struct
from dataclasses import dataclass

from solidwriting.formats.doc.errors import DocError
from solidwriting.formats.doc.fib import Fib

__all__ = [
    "SpaAnchor",
    "TxbxBox",
    "pair_boxes",
    "read_spa",
    "read_txbx_boxes",
]

#: PlcfSpa entry: 4 bytes of CP plus a 26-byte SPA -> (lcb - 4) / 30.
_SPA_UNIT = 30
#: PlcftxbxTxt entry: 4 bytes of CP plus a 22-byte FTXBXS -> (lcb - 4) / 26.
_TXBX_UNIT = 26
#: Wrap codes that keep text flowing around the box (MS-DOC wr field).
_TEXT_WRAPS = frozenset({0, 2, 4, 5})


@dataclass(frozen=True, slots=True)
class SpaAnchor:
    """One PlcfSpa shape anchor: story-local CP, shape id, rect, wrap."""

    cp: int  # story-local anchor position (the 0x08 character)
    lid: int  # OfficeArtFSP.spid - joins this anchor to its text box
    left: int  # Rca in twips
    top: int
    right: int
    bottom: int
    wrap_square: bool  # True when text wraps (wr in {0,2,4,5})
    rel_from_h: str = "column"  # bx: 0=margin, 1=page, 2=column, 3=character
    rel_from_v: str = "paragraph"  # by: 0=margin, 1=page, 2=paragraph, 3=line
    below_text: bool = False  # fBelowText


@dataclass(frozen=True, slots=True)
class TxbxBox:
    """One text box content range (story-local CPs, absolute from base)."""

    cp_a: int  # absolute CP of the range start
    cp_b: int  # absolute CP of the range end (exclusive)
    lid: int  # FTXBXS.lid - joins this box to its anchor


def read_spa(table_stream: bytes, fib: Fib, pair_index: int) -> tuple[SpaAnchor, ...]:
    """The shape anchors of PlcfSpa pair ``pair_index`` (40 main / 41 header).

    Returns ``()`` when the pair is absent; raises :class:`DocError` on a
    malformed array. The trailing sentinel CP carries no anchor.
    """
    pair = fib.pair(pair_index)
    if pair is None:
        return ()
    fc, lcb = pair
    if lcb < 1 + _SPA_UNIT or (lcb - 4) % _SPA_UNIT:
        raise DocError("PlcfSpa length is not a (CP, SPA) array.")
    n = (lcb - 4) // _SPA_UNIT
    if fc + lcb > len(table_stream):
        raise DocError("PlcfSpa runs past the table stream.")
    cps = struct.unpack_from(f"<{n + 1}I", table_stream, fc)
    spa_off = fc + (n + 1) * 4
    out: list[SpaAnchor] = []
    for i in range(n):
        sp = table_stream[spa_off + i * 26 : spa_off + (i + 1) * 26]
        lid, left, top, right, bottom = struct.unpack_from("<iiiii", sp, 0)
        bx = (sp[20] >> 1) & 0x03
        by = (sp[20] >> 3) & 0x03
        wr = ((sp[20] >> 5) & 0x07) | ((sp[21] & 0x01) << 3)
        below_text = bool((sp[21] >> 5) & 0x01)
        rel_h = ("margin", "page", "column", "character")[bx]
        rel_v = ("margin", "page", "paragraph", "line")[by]
        out.append(
            SpaAnchor(
                cp=cps[i],
                lid=lid,
                left=left,
                top=top,
                right=right,
                bottom=bottom,
                wrap_square=wr in _TEXT_WRAPS,
                rel_from_h=rel_h,
                rel_from_v=rel_v,
                below_text=below_text,
            )
        )
    return tuple(out)


def read_txbx_boxes(
    table_stream: bytes,
    fib: Fib,
    pair_index: int,
    story_base: int,
) -> tuple[TxbxBox, ...]:
    """The text box content ranges of pair ``pair_index``, as absolute CPs.

    ``story_base`` is the story's first CP (main boxes start after the
    mcr/atn/edn stories; header boxes after ``ccpTxbx``). The last range
    is Word's ignored range - dropped (MS-DOC Textboxes).
    """
    pair = fib.pair(pair_index)
    if pair is None:
        return ()
    fc, lcb = pair
    if lcb < 4 + _TXBX_UNIT or (lcb - 4) % _TXBX_UNIT:
        raise DocError("PlcftxbxTxt length is not a (CP, FTXBXS) array.")
    n = (lcb - 4) // _TXBX_UNIT
    if fc + lcb > len(table_stream):
        raise DocError("PlcftxbxTxt runs past the table stream.")
    cps = struct.unpack_from(f"<{n + 1}I", table_stream, fc)
    box_off = fc + (n + 1) * 4
    out: list[TxbxBox] = []
    for i in range(n - 1):  # the last range's text is ignored by Word
        box = table_stream[box_off + i * 22 : box_off + (i + 1) * 22]
        lid = struct.unpack_from("<i", box, 14)[0]
        out.append(
            TxbxBox(
                cp_a=story_base + cps[i],
                cp_b=story_base + cps[i + 1],
                lid=lid,
            )
        )
    return tuple(out)


def pair_boxes(
    boxes: tuple[TxbxBox, ...],
    spas: tuple[SpaAnchor, ...],
) -> tuple[tuple[TxbxBox, SpaAnchor], ...]:
    """Bind every box to an anchor (see module docstring for the policy).

    Order: exact ``lid`` matches, then leftover boxes in document order
    take leftover anchors in order, then any box still unbound reuses the
    most recently assigned anchor. With no anchors at all the boxes are
    dropped (nothing can place them).
    """
    if not boxes or not spas:
        return ()
    free = list(spas)
    bound: list[SpaAnchor | None] = [None] * len(boxes)
    for i, box in enumerate(boxes):
        for j, candidate in enumerate(free):
            if candidate.lid == box.lid:
                bound[i] = free.pop(j)
                break
    for i in range(len(boxes)):
        if bound[i] is None and free:
            bound[i] = free.pop(0)
    out: list[tuple[TxbxBox, SpaAnchor]] = []
    last: SpaAnchor | None = None
    for box, spa in zip(boxes, bound, strict=True):
        if spa is not None:
            last = spa
            out.append((box, spa))
        elif last is not None:
            out.append((box, last))
    return tuple(out)
